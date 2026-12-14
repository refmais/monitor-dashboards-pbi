# Monitor de atualização dos dashboards · Documentação técnica

> Documento principal do projeto. Explica por que a automação existe, como ela funciona, como foi
> implantada (com todos os links), como incluir clientes e como resolver problemas.
> Última revisão: 09/12/2026 (checagem da data dos dados).

## Sumário

1. [Por que esta automação existe](#1-por-que-esta-automação-existe)
2. [O que se ganha com ela](#2-o-que-se-ganha-com-ela)
3. [Como funciona](#3-como-funciona)
4. [Como ler o card no Google Chat](#4-como-ler-o-card-no-google-chat)
5. [Onde fica cada coisa (links)](#5-onde-fica-cada-coisa-links)
6. [Passo a passo da implantação](#6-passo-a-passo-da-implantação)
7. [Como incluir ou remover clientes e dashboards](#7-como-incluir-ou-remover-clientes-e-dashboards)
8. [Operação do dia a dia](#8-operação-do-dia-a-dia)
9. [Manutenção programada](#9-manutenção-programada)
10. [Solução de problemas](#10-solução-de-problemas)
11. [Segurança](#11-segurança)
12. [Perguntas frequentes](#12-perguntas-frequentes)
13. [Situação na conclusão (07/12/2026)](#13-situação-na-conclusão-07122026)
14. [Limitações e próximos passos](#14-limitações-e-próximos-passos)

---

## 1. Por que esta automação existe

Os dashboards de Power BI dos clientes (ZEISS, TETRAPAK, TECBAN, GIGA+ e GOMES DA COSTA) dependem de
atualizações agendadas que puxam dados de várias fontes (plataformas de mídia, BigQuery, planilhas etc.).
Quando uma atualização falha, **nada avisa o time**:

- o Power BI só manda e-mail para o **dono do modelo semântico**, que nem sempre é quem acompanha o cliente,
  e esse e-mail se perde fácil;
- quando a atualização **nem chega a rodar** (dono sem licença, agendamento desligado), não há e-mail nenhum;
- o problema costuma ser descoberto **pelo cliente**, ao ver números velhos numa reunião ou num report;
- conferir à mão 11 relatórios em 5 workspaces todos os dias toma tempo e é fácil esquecer.

A automação faz essa conferência todo dia às **09:30**, antes do horário em que os clientes normalmente
abrem os dashboards, e avisa no espaço **Status Dashboards** do Google Chat. Se houver pendências, ela
**volta a checar a cada hora** (10:30 a 18:30) e avisa o que continua pendente e o que já foi resolvido.
Quando tudo fica em dia, manda um último aviso e para até o dia seguinte.

## 2. O que se ganha com ela

| Antes | Com o monitor |
|---|---|
| Falha descoberta pelo cliente ou dias depois | Aviso no mesmo dia, às 09:30 |
| Conferência manual, relatório por relatório | Zero trabalho manual; um card com tudo |
| "Não atualizou" e começa a investigação do zero | **Causa provável** e **o que fazer** já no aviso |
| Só o dono do modelo recebia e-mail de falha | O time todo vê no mesmo espaço |
| Agendamento desligado passava despercebido por semanas | Aparece como ⛔ no dia seguinte |
| Depois de corrigir, alguém tinha que conferir de novo | Checagem automática a cada hora até ficar tudo em dia |
| Incluir um cliente novo na rotina dependia de alguém lembrar | Uma linha no arquivo de configuração |

Outros pontos:
- **Custo praticamente zero.** Roda cerca de 1 minuto por dia no Google Cloud, no mesmo projeto do motor de reports.
- **Sem senhas no código.** Tudo que é sigiloso fica no Secret Manager.
- **Nunca fica em silêncio.** Se o próprio monitor falhar, ele manda um aviso 🚨. Não receber nada às 09:30 já é sinal de problema.

## 3. Como funciona

```mermaid
flowchart LR
    A[Cloud Scheduler<br/>todo dia 09:30] --> B[Job Cloud Run<br/>monitor-dashboards<br/>card completo]
    A2[Cloud Scheduler<br/>10:30 a 18:30, de hora em hora] --> B2[Job Cloud Run<br/>monitor-dashboards-acompanhamento<br/>só pendências]
    S[(Secret Manager<br/>4 segredos)] --> B
    S --> B2
    M[(Cloud Storage<br/>memória: pendências do dia)] <--> B
    M <--> B2
    B2 -->|app monitor-dashboards-pbi| C
    B -->|app monitor-dashboards-pbi| C[API do Power BI]
    C --> D[para cada relatório:<br/>modelo, agendamento<br/>e histórico]
    D --> E[regras de diagnóstico]
    E --> F[card no Google Chat<br/>Status Dashboards]
```

Para cada relatório listado em `config/dashboards.yaml`:

1. Descobre qual **modelo semântico** alimenta o relatório. Relatórios que usam o mesmo modelo
   (comum na TECBAN) são consultados uma vez só.
2. Lê o **agendamento** do modelo e calcula o último horário em que ele deveria ter rodado. Respeita os
   dias da semana: se o agendamento é só em dias úteis, na segunda-feira ele espera o horário de sexta.
3. Lê o **histórico de atualizações** e verifica se houve sucesso depois desse horário.
4. Se não houve, identifica o caso (falhou, não rodou, está rodando, desligado…) e, quando falhou,
   compara a mensagem de erro com um catálogo de causas conhecidas (ver [DIAGNOSTICOS.md](DIAGNOSTICOS.md)).
5. Se o dashboard tem o bloco `dados` no YAML e a atualização está em dia, consulta no modelo a
   **data do dado mais recente** (uma consulta DAX só de leitura: `MAX` da coluna configurada). Se ela for
   mais antiga que o esperado (ex.: no Lens Wipes, ontem), o dashboard vira 📅: a atualização rodou, mas a
   origem parou. Hoje está ligado só no Dashboard Lens Wipes.
6. Monta um card único com todos os clientes e envia ao Google Chat.
7. Guarda na memória (Cloud Storage) quais dashboards ficaram pendentes.

**Acompanhamento de hora em hora** (job `monitor-dashboards-acompanhamento`, 10:30 a 18:30):

```
09:30  card completo ─┬─ tudo em dia ──────────────► dia encerrado; acompanhamento fica em silêncio
                      └─ há pendências ──► 10:30 checa de novo
                                             ├─ ainda há pendências ─► manda só as pendências
                                             │                         + "resolvidos desde a última checagem"
                                             │                         e checa de novo na hora seguinte
                                             └─ tudo em dia ─────────► manda "✅ Pendências resolvidas"
                                                                       e encerra o dia (silêncio)
18:30  última checagem do dia; o que restar volta no card completo do dia seguinte
```

🔄 (atualizando) e ⏳ (na fila) contam como pendência. Por isso o acompanhamento também avisa quando
uma atualização que estava em andamento termina.

**Peças do sistema**

| Peça | O que é | Onde |
|---|---|---|
| App `monitor-dashboards-pbi` | "Usuário robô" que o monitor usa para ler o Power BI | Microsoft Entra ID da R.E.F. |
| Grupo `sg-powerbi-api` | Grupo que contém o app; é ele que o Power BI libera para usar a API | Microsoft Entra ID |
| Configuração de locatário | "Service principals can call Fabric public APIs", liberada só para o grupo | Portal de administração do Power BI |
| Consulta aos modelos | "Dataset Execute Queries REST API" (ligada por padrão). Só é usada pela checagem da data dos dados | Portal de administração do Power BI → Configurações de integração |
| Acesso aos workspaces | App como **Colaborador** em cada workspace monitorado | Power BI → Gerenciar acesso |
| Webhook | Endereço que permite postar no espaço do Chat | Google Chat → Status Dashboards |
| Código | Python, este repositório | GitHub `refmais/monitor-dashboards-pbi` |
| Segredos | 4 valores (IDs, segredo do app, webhook) | Secret Manager, projeto `gdc-zeiss-tecban` |
| Jobs | Executam o código: `monitor-dashboards` (completo) e `monitor-dashboards-acompanhamento` (só pendências) | Cloud Run Jobs, região `southamerica-east1` |
| Agendamentos | `monitor-dashboards` às 09:30; `monitor-dashboards-acompanhamento` de hora em hora, 10:30 a 18:30 (America/Sao_Paulo) | Cloud Scheduler |
| Memória | Arquivo `estado.json` com as pendências do dia | Cloud Storage, bucket `gdc-zeiss-tecban-monitor-dashboards` |

## 4. Como ler o card no Google Chat

O card tem um resumo no topo (ex.: "9/11 em dia") e uma seção por cliente. Clientes com problema aparecem
primeiro. Cada linha abre o relatório no Power BI.

| Ícone | Significa | Precisa agir? |
|---|---|---|
| ✅ | Atualizado depois do último horário agendado | Não |
| 🔗 | Conexão direta (DirectQuery/Live): dados sempre atuais | Não |
| ⏳ | Horário agendado há menos de 30 min; está na fila | Não, só acompanhar |
| 🔄 | Atualizando agora. Se passar de 2 h, aparece como "possivelmente travada" | Só se travada |
| ❌ | A última atualização **falhou**. O card mostra a causa provável, o que fazer e quantas falhas seguidas | **Sim** |
| ⚠️ | O horário passou e **nada rodou** | **Sim** |
| 📅 | A atualização rodou, mas os **dados pararam**: a data mais recente no modelo é anterior à esperada. Só nos dashboards com o bloco `dados` | **Sim**: conferir a origem (BigQuery, consultas programadas, planilhas) |
| ⛔ | **Agendamento desligado** (o Power BI desliga sozinho após 4 falhas seguidas) | **Sim** |
| 🔒 | O monitor **não tem acesso** ao relatório | **Sim**: ver [seção 10](#10-solução-de-problemas) |
| 🚨 | O **próprio monitor** não conseguiu rodar | **Sim**: ver [seção 10](#10-solução-de-problemas) |

Nos dashboards com checagem da data dos dados, a linha ✅ traz também a data mais recente, por exemplo
"Atualizado hoje 07:12 · dados até 08/12". Se a consulta da data falhar, a linha continua ✅ e diz
"data dos dados não verificada (motivo)"; ver [seção 10](#10-solução-de-problemas).

**Os três tipos de mensagem**

| Mensagem | Quando chega | O que mostra |
|---|---|---|
| **Status de atualização dos dashboards** | 09:30 e envios manuais | Todos os dashboards. Se houver pendências, avisa que haverá acompanhamento de hora em hora |
| **Acompanhamento das pendências** | De hora em hora (10:30 a 18:30), só se ainda houver pendências | O que foi **resolvido** desde a última checagem e o que **continua pendente** |
| **Pendências resolvidas** | Na primeira checagem em que tudo fica em dia | Lista do que foi resolvido. Depois disso, silêncio até as 09:30 do dia seguinte |

### 4.1 Enviar o status no Chat agora (sob demanda)

Além do envio automático das 09:30, dá para mandar o card **a qualquer momento**, por exemplo depois de
corrigir um dashboard ou antes de uma reunião.

**Opção A: Cloud Shell** (https://shell.cloud.google.com/?project=gdc-zeiss-tecban, conta ferramentas@)

```bash
bash ~/monitor-dashboards-pbi/scripts/enviar_agora.sh
```

Leva cerca de 1 minuto e o card chega no espaço **Status Dashboards**.

**Opção B: sem terminal.** Abra o
[job no Cloud Run](https://console.cloud.google.com/run/jobs/details/southamerica-east1/monitor-dashboards/executions?project=gdc-zeiss-tecban)
→ botão **EXECUTAR** no topo → confirme. O card chega em cerca de 1 minuto.

> O envio sob demanda **não** altera o envio automático do dia seguinte. Ele atualiza a memória de
> pendências: o acompanhamento seguinte compara com esse envio.

## 5. Onde fica cada coisa (links)

**Microsoft (conta R.E.F. COMUNICAÇÃO LTDA)**

| O quê | Link |
|---|---|
| Registros de aplicativo (app `monitor-dashboards-pbi`) | https://entra.microsoft.com/#view/Microsoft_AAD_RegisteredApps/ApplicationsListBlade (aba **Todos os aplicativos**) |
| Grupos (grupo `sg-powerbi-api`) | https://entra.microsoft.com/#view/Microsoft_AAD_IAM/GroupsManagementMenuBlade/~/AllGroups |
| Funções e administradores (quem é Administrador do Fabric) | https://entra.microsoft.com/#view/Microsoft_AAD_IAM/RolesManagementMenuBlade/~/AllRoles |
| Configurações do locatário do Power BI (só admin) | https://app.powerbi.com/admin-portal/tenantSettings |

**Power BI: workspaces monitorados**

| Cliente | Workspace |
|---|---|
| ZEISS | https://app.powerbi.com/groups/89efe498-9f56-4354-b0b4-032f3a88d8f4/list |
| TETRAPAK | https://app.powerbi.com/groups/81840253-0f1e-4a8c-b4f4-f9670685a3e0/list |
| TECBAN | https://app.powerbi.com/groups/881bb279-dd28-4925-98d5-109b5c9c5279/list |
| GIGA+ | https://app.powerbi.com/groups/233d13b7-a2c8-4037-931b-75edacde5613/list |
| GOMES DA COSTA | https://app.powerbi.com/groups/317e5c42-dd82-44a8-a3bb-b3441cb980b9/list |

**Google**

| O quê | Link |
|---|---|
| Google Chat (espaço **Status Dashboards**) | https://chat.google.com |
| Cloud Shell da conta ferramentas@ | https://shell.cloud.google.com/?project=gdc-zeiss-tecban |
| Secret Manager (lista dos segredos) | https://console.cloud.google.com/security/secret-manager?project=gdc-zeiss-tecban |
| Segredo `pbi-tenant-id` | https://console.cloud.google.com/security/secret-manager/secret/pbi-tenant-id/versions?project=gdc-zeiss-tecban |
| Segredo `pbi-client-id` | https://console.cloud.google.com/security/secret-manager/secret/pbi-client-id/versions?project=gdc-zeiss-tecban |
| Segredo `pbi-client-secret` | https://console.cloud.google.com/security/secret-manager/secret/pbi-client-secret/versions?project=gdc-zeiss-tecban |
| Segredo `gchat-webhook-monitor` | https://console.cloud.google.com/security/secret-manager/secret/gchat-webhook-monitor/versions?project=gdc-zeiss-tecban |
| Job no Cloud Run, card completo (execuções e logs) | https://console.cloud.google.com/run/jobs/details/southamerica-east1/monitor-dashboards/executions?project=gdc-zeiss-tecban |
| Job no Cloud Run, acompanhamento | https://console.cloud.google.com/run/jobs/details/southamerica-east1/monitor-dashboards-acompanhamento/executions?project=gdc-zeiss-tecban |
| Memória de pendências (Cloud Storage) | https://console.cloud.google.com/storage/browser/gdc-zeiss-tecban-monitor-dashboards?project=gdc-zeiss-tecban |
| Agendamento (Cloud Scheduler) | https://console.cloud.google.com/cloudscheduler?project=gdc-zeiss-tecban |

**GitHub**

| O quê | Link |
|---|---|
| Repositório | https://github.com/refmais/monitor-dashboards-pbi |

**Pessoas**

| Papel | Quem |
|---|---|
| Administrador do Fabric/Power BI (configurações de locatário) | Murilo Moreno, `suporte@refmais.com.br` |
| Conta usada no Google Cloud e no envio ao GitHub | `ferramentas@` |

## 6. Passo a passo da implantação

Passo a passo completo de como o monitor foi inserido na rotina, na ordem em que foi feito. Também
serve para refazer do zero, se preciso. As datas reais estão em [6.1](#61-histórico-da-implantação).

### Passo 1: criar o app no Microsoft Entra ID

1. Abrir https://entra.microsoft.com/#view/Microsoft_AAD_RegisteredApps/ApplicationsListBlade.
   Atenção: é **Registros de aplicativo**, não *Aplicativos empresariais*.
2. **+ Novo registro** → Nome `monitor-dashboards-pbi` → **Contas somente neste diretório organizacional**
   → URI de redirecionamento em branco → **Registrar**.
3. Na **Visão geral**, quadro **Essenciais**, ficam os dois IDs:
   - **ID do aplicativo (cliente)** → vai para o segredo `pbi-client-id`
   - **ID do diretório (locatário)** → vai para o segredo `pbi-tenant-id`
4. Menu **Certificados e segredos** → **+ Novo segredo do cliente** → validade **24 meses** → **Adicionar**.
   Copiar a coluna **Valor** na hora (não a coluna *ID do segredo*). Ela só aparece uma vez e vai para o
   segredo `pbi-client-secret`.

> Não é preciso adicionar "Permissões de API" no app. O acesso vem do grupo (passo 2) e dos workspaces (passo 3).

### Passo 2: liberar o app no Power BI

**2a. Grupo de segurança**
1. Abrir https://entra.microsoft.com/#view/Microsoft_AAD_IAM/GroupsManagementMenuBlade/~/AllGroups
2. **+ Novo grupo** → Tipo **Segurança** → Nome `sg-powerbi-api` → Membros: adicionar `monitor-dashboards-pbi` → **Criar**.

**2b. Configuração de locatário (só o Administrador do Fabric)**
1. Abrir https://app.powerbi.com/admin-portal/tenantSettings. Quem não é admin só vê
   *Configurações de capacidade* e *Ajuda + suporte*.
2. Usar a caixa **Pesquisar da própria página** (não a busca geral do Power BI no topo) e digitar
   `service principals`.
3. Abrir **Service principals can call Fabric public APIs** (nome antigo: *Service principals can use Fabric APIs*)
   → **Habilitado** → **Grupos de segurança específicos** → `sg-powerbi-api` → **Aplicar**.
4. Pode levar até 15 min para valer.

**Como saber se o 2b já foi feito** (quem não é admin não vê a configuração). No Cloud Shell:

```bash
bash ~/monitor-dashboards-pbi/scripts/verificar_acesso.sh
```

| Resposta | Significa |
|---|---|
| `✅ Opção de locatário do Power BI: LIGADA` | 2b feito (mesmo que liste 0 workspaces) |
| `⏳ ... AINDA BLOQUEADA (HTTP 401/403)` | Ainda não ligada, ou ligada há menos de 15 min |
| `❌ O app não conseguiu fazer login` | Problema no ID ou no segredo do app (passo 6), não no admin |

> Para ver quem é o Administrador do Fabric: https://entra.microsoft.com/#view/Microsoft_AAD_IAM/RolesManagementMenuBlade/~/AllRoles
> → buscar "Fabric" → **clicar no nome** "Administrador do Fabric". Hoje é o Murilo Moreno.

### Passo 3: dar acesso aos workspaces

Em cada workspace da [seção 5](#5-onde-fica-cada-coisa-links): **Gerenciar acesso** → **+ Adicionar pessoas
ou grupos** → buscar `monitor-dashboards-pbi` → papel **Colaborador** → **Adicionar**.

**Conferir:** `bash ~/monitor-dashboards-pbi/scripts/verificar_acesso.sh` tem que listar os workspaces monitorados
(GDC, ZEISS, GIGA+, Tecban, TetraPak). O da SHEIN também aparece: o app continua lá, mas a SHEIN saiu do monitor em 07/12.

> Esse script confirma que o app **está** no workspace, mas não mostra o **papel**. Se o card trouxer 🔒
> com "Monitor vê o relatório, mas não o histórico do modelo", o app entrou como Visualizador: trocar
> para Colaborador em **Gerenciar acesso**.

> Visualizador **não basta**: ler o histórico e o agendamento de atualização exige Colaborador ou acima.
> Se um relatório usar um modelo semântico de **outro** workspace, o app precisa de acesso a esse workspace também.

> **Checagem da data dos dados** (bloco `dados`, seção 7): usa a API *executeQueries*, que exige a opção de
> locatário **Dataset Execute Queries REST API** (Portal de administração → Configurações de integração).
> Ela vem ligada por padrão. Com o papel Colaborador o app já tem a permissão de *Build* que a API pede.
> A API não funciona com app em modelos com **RLS** ou **SSO**: nesses, não ligar a checagem.

### Passo 4: webhook do Google Chat

1. Em https://chat.google.com, abrir o espaço **Status Dashboards**.
2. Clicar no **nome do espaço** → **Apps e integrações** → **Adicionar webhooks**.
3. Nome `Monitor de dashboards` → **Salvar** → copiar o link (`https://chat.googleapis.com/v1/spaces/...`).
   Ele vai para o segredo `gchat-webhook-monitor`.

### Passo 5: código no GitHub (pelo Cloud Shell)

1. Criar o repositório vazio e **privado** `monitor-dashboards-pbi` na organização `refmais`
   (https://github.com/new), sem README.
2. No Cloud Shell (https://shell.cloud.google.com/?project=gdc-zeiss-tecban), fazer upload do zip
   (menu ⋮ → Fazer upload) e rodar:

```bash
cd ~ && unzip -q -o monitor-dashboards-pbi.zip && cd monitor-dashboards-pbi
ORIGEM=$(git -C ~/refmais-reports remote get-url origin)
git remote add origin "$(echo "$ORIGEM" | sed -E 's#[^/:]+(\.git)?$#monitor-dashboards-pbi.git#')"
git push -u origin main
```

(O endereço é montado a partir do repositório do motor de reports, para usar o mesmo login.)

### Passo 6: guardar os 4 valores no Secret Manager

| Segredo | Valor | É sigiloso? |
|---|---|---|
| `pbi-tenant-id` | ID do diretório (locatário) | Não |
| `pbi-client-id` | ID do aplicativo (cliente) | Não |
| `pbi-client-secret` | Valor do segredo do cliente | **Sim** |
| `gchat-webhook-monitor` | Link do webhook | **Sim** |

**Forma recomendada (pelo navegador), que vale para os 4:**
1. Abrir o link do segredo na [seção 5](#5-onde-fica-cada-coisa-links).
2. **+ NOVA VERSÃO** → colar o valor em **Valor do secret** → marcar **Desativar todas as versões anteriores**
   → **ADICIONAR NOVA VERSÃO**.

Na primeira vez, os segredos foram criados pelo Cloud Shell (`gcloud secrets create`). Depois de criados,
é só adicionar versões.

> **Lição aprendida (04/12/2026).** Colar valores no campo escondido do terminal (`read -rsp`) falhou várias
> vezes no Cloud Shell: o campo pegava o texto do próprio comando. Numa das tentativas, o segredo do app foi
> digitado na linha de comando e teve de ser descartado e recriado. Por isso, **valores sigilosos vão pela
> tela do Secret Manager**, nunca pela linha de comando nem pelo chat.

**Conferência sem mostrar os valores** (no Cloud Shell):

```bash
chk(){ v=$(gcloud secrets versions access latest --secret="$1" 2>/dev/null); [[ "$v" =~ $2 ]] && r="OK" || r="PROBLEMA"; echo "$1: $r (${#v} caracteres)"; unset v; }
chk pbi-tenant-id '^[0-9a-fA-F-]{36}$'
chk pbi-client-id '^[0-9a-fA-F-]{36}$'
chk pbi-client-secret '^[A-Za-z0-9~._-]{30,}$'
chk gchat-webhook-monitor '^https://chat\.googleapis\.com/v1/spaces/'
```

O esperado é 4× **OK**: 36, 36, cerca de 40 e cerca de 150 caracteres.

### Passo 7: criar o job e o agendamento

```bash
cd ~/monitor-dashboards-pbi && bash scripts/implantar_gcp.sh
```

O script ([scripts/implantar_gcp.sh](../scripts/implantar_gcp.sh)):
- ativa as APIs (Cloud Run, Scheduler, Secret Manager, Cloud Build, Artifact Registry);
- cria a conta de serviço `monitor-dashboards@gdc-zeiss-tecban.iam.gserviceaccount.com` e dá a ela leitura dos 4 segredos;
- gera a imagem a partir do `Dockerfile` e cria/atualiza o job `monitor-dashboards` (até 15 min, 1 nova tentativa);
- cria o bucket `gdc-zeiss-tecban-monitor-dashboards` (memória de pendências) com acesso para a conta de serviço;
- cria/atualiza o job `monitor-dashboards-acompanhamento` (mesma imagem, modo acompanhamento);
- cria/atualiza os agendamentos: `monitor-dashboards` às 09:30 e `monitor-dashboards-acompanhamento`
  de hora em hora das 10:30 às 18:30, fuso `America/Sao_Paulo`.

Pode ser rodado de novo sem problema: ele só atualiza o que já existe.

Se der certo, aparecem estas linhas (entre outras):

```
Job [monitor-dashboards] has successfully been deployed.
Job [monitor-dashboards-acompanhamento] has successfully been deployed.
.../jobs/monitor-dashboards                  30 9 * * *       ENABLED
.../jobs/monitor-dashboards-acompanhamento   30 10-18 * * *   ENABLED
Pronto.
  Card completo:   todo dia 09:30 ...
  Acompanhamento:  de hora em hora 10:30-18:30, só se houver pendências ...
```

### Passo 8: testar

```bash
gcloud run jobs execute monitor-dashboards --region southamerica-east1 --wait
```

Em cerca de 1 minuto, o card chega no **Status Dashboards**. A saída esperada no terminal é:
`Execution [monitor-dashboards-xxxxx] has successfully completed.`

**Comando único para implantar e testar** (o mesmo para publicar qualquer mudança de código):

```bash
cd ~/monitor-dashboards-pbi && bash scripts/implantar_gcp.sh && bash scripts/enviar_agora.sh
```

### 6.1 Histórico da implantação

| Data | Passo | O que aconteceu |
|---|---|---|
| 03/12/2026 | — | Projeto criado; código e documentação iniciais |
| 04/12/2026 | 1 | App `monitor-dashboards-pbi` criado no Entra |
| 04/12/2026 | 2a | Grupo `sg-powerbi-api` criado; 2b pedido ao Murilo (único Administrador do Fabric) |
| 04/12/2026 | 4 | Webhook criado no espaço **Status Dashboards** |
| 04/12/2026 | 5 | Repositório `refmais/monitor-dashboards-pbi` criado e código enviado |
| 04/12/2026 | 6 | 4 segredos gravados. O segredo do app foi refeito (o primeiro vazou; ver lição no passo 6) |
| 04/12/2026 | 7 | Job e agendamento criados |
| 07/12/2026 | 2b | Liberação do Murilo confirmada com `verificar_acesso.sh` |
| 07/12/2026 | 3 | App adicionado aos 5 workspaces |
| 07/12/2026 | 7 (seção 7) | SHEIN incluída (1 relatório); app adicionado como Colaborador no workspace |
| 07/12/2026 | — | Card com 12 dashboards e nenhum 🔒 (o 403 era o papel do app). 6/12 em dia: ZEISS INSTITUCIONAL, TetraPak e SHEIN com falha; GIGA+ com agendamento desligado; TECBAN Mini B2C e GDC atualizando |
| 07/12/2026 | — | Acompanhamento de hora em hora (10:30–18:30) até as pendências serem resolvidas |
| 07/12/2026 | — | SHEIN (Black Friday) retirada do monitor a pedido; o app continua como Colaborador no workspace, caso volte |
| 14/12/2026 | — | GDC: relatório "GDC AON 2026- Big Query" recriado na organização do workspace (novo ID 85567b9a…, antes c16dcb92…); `config/dashboards.yaml` atualizado |
| 07/12/2026 | — | Implantação concluída; documentação final e compilado entregues |
| 09/12/2026 | — | Checagem da data dos dados (bloco `dados`), ligada no Dashboard Lens Wipes: o modelo tem que ter dado de ontem em `'Fato'[DATA]` |
| 07/12/2026 | 8 | Primeiro card real: 1/11 em dia. Achou ZEISS INSTITUCIONAL (nível de privacidade) e TetraPak (credenciais) parados desde 03/12 e 01/12, com agendamento desligado; TECBAN, GIGA+ e GDC com 🔒 ao ler o modelo |

## 7. Como incluir ou remover clientes e dashboards

**1) Pegar os IDs na URL do relatório**

```
https://app.powerbi.com/groups/<workspace_id>/reports/<report_id>/<página>?experience=power-bi
```

Exemplo: em `.../groups/89efe498-...-032f3a88d8f4/reports/ddc9b1cd-...-c42a481cef9f/4ee9a1...`,
o `workspace_id` é o primeiro código e o `report_id` é o segundo. O pedaço depois (a página) não importa.

**2) Editar `config/dashboards.yaml`**

Para um cliente novo, acrescentar um bloco no fim de `clientes:`:

```yaml
  - nome: NOVO CLIENTE
    dashboards:
      - workspace_id: xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx
        report_id: yyyyyyyy-yyyy-yyyy-yyyy-yyyyyyyyyyyy
        nome: Painel de Mídia      # opcional; sem isso usa o nome do relatório no Power BI
```

Para mais um dashboard de um cliente que já existe, acrescentar só o item (`- workspace_id: ...`) na lista
`dashboards` dele. Para **remover**, apagar o item. Cuidado com a indentação: são espaços, nunca Tab.

**3) Dar acesso ao app no workspace novo**

Se o workspace ainda não está na lista da seção 5, fazer o **passo 3** nele (app como **Colaborador**).
Sem isso, o dashboard aparece com 🔒.

**4) Publicar a mudança** (Cloud Shell)

```bash
cd ~/monitor-dashboards-pbi
nano config/dashboards.yaml                      # ou editar pelo editor do Cloud Shell
python3 -c "import yaml; yaml.safe_load(open('config/dashboards.yaml')); print('YAML ok')"
git add config/dashboards.yaml && git commit -m "Inclui <cliente>" && git push
bash scripts/implantar_gcp.sh                    # gera a imagem nova com a lista atualizada
gcloud run jobs execute monitor-dashboards --region southamerica-east1 --wait   # testar
```

> A lista de dashboards vai **dentro da imagem**. Mudar o arquivo no GitHub sem rodar o
> `implantar_gcp.sh` não muda nada no envio do dia seguinte.

**Opções por dashboard (opcionais)**

| Campo | Para quê | Padrão |
|---|---|---|
| `nome` | Nome exibido no card | nome do relatório no Power BI |
| `max_age_hours` | Idade máxima aceita para modelos **sem agendamento** (atualizados por API ou à mão) | 24 |
| `pending_minutes` | Tolerância para "na fila" depois do horário agendado | 30 |
| `stuck_minutes` | A partir de quanto tempo rodando a atualização é considerada travada | 120 |
| `dados.coluna` | Liga a checagem da data dos dados. Coluna de data do modelo, escrita como em DAX | sem checagem |
| `dados.atraso_max_dias` | Quantos dias de atraso são aceitos. `1` = tem que ter dado de ontem | 1 |

**Ligar a checagem da data dos dados num dashboard**

```yaml
      - workspace_id: 89efe498-9f56-4354-b0b4-032f3a88d8f4   # Dashboard Lens Wipes
        report_id: ddc9b1cd-b8fa-4bfd-a5b9-c42a481cef9f
        dados:
          coluna: "'Fato'[DATA]"      # tabela e coluna de data como aparecem no Power BI
          atraso_max_dias: 1          # tem que ter dado de ontem
```

Escolha a coluna de data da **tabela de fatos** (a que recebe os dados novos), nunca a do calendário ou do
plano, que vão até o futuro. Se a fonte não roda em fim de semana, use `atraso_max_dias: 3`. Depois de mudar,
publicar como em **4)** acima.

> A checagem olha a maior data do modelo inteiro. Se uma fonte parar e outra continuar trazendo dados,
> a data máxima não acusa.

## 8. Operação do dia a dia

Todos os comandos abaixo são para o Cloud Shell da ferramentas@.

| Quero… | Comando ou caminho |
|---|---|
| **Enviar o status no Chat agora** | `bash ~/monitor-dashboards-pbi/scripts/enviar_agora.sh` (ou botão EXECUTAR no job; ver 4.1) |
| Conferir login, liberação e workspaces do app | `bash ~/monitor-dashboards-pbi/scripts/verificar_acesso.sh` |
| Ver as últimas execuções | `gcloud run jobs executions list --job monitor-dashboards --region southamerica-east1 --limit 5` |
| Ver o log de uma execução | Console: [Job no Cloud Run](https://console.cloud.google.com/run/jobs/details/southamerica-east1/monitor-dashboards/executions?project=gdc-zeiss-tecban) → clicar na execução → **Registros** |
| Pausar o envio das 09:30 | `gcloud scheduler jobs pause monitor-dashboards --location southamerica-east1` |
| Pausar o acompanhamento de hora em hora | `gcloud scheduler jobs pause monitor-dashboards-acompanhamento --location southamerica-east1` |
| Retomar | o mesmo comando, trocando `pause` por `resume` |
| Mudar o horário do card completo (ex.: 09:00 só em dias úteis) | `gcloud scheduler jobs update http monitor-dashboards --location southamerica-east1 --schedule "0 9 * * 1-5"` |
| Mudar a janela do acompanhamento (ex.: 10:30 a 17:30) | Em `scripts/implantar_gcp.sh`, `HORARIO_ACOMP="30 10-17 * * *"`; em `config/dashboards.yaml`, `acompanhamento.ultimo_horario: "17:30"`; depois `bash scripts/implantar_gcp.sh` |
| Rodar o acompanhamento agora | `gcloud run jobs execute monitor-dashboards-acompanhamento --region southamerica-east1 --wait` (fica em silêncio se o dia já estiver encerrado) |
| Ver o card sem enviar (teste local) | `PYTHONPATH=src python3 -m monitor.main --dry-run` (precisa das variáveis do `.env.example`) |

**Rotina sugerida quando o card trouxer problemas:**
1. ❌ → seguir o "O que fazer" do card. Depois de corrigir, atualizar o modelo à mão no Power BI.
2. ⛔ → corrigir a causa (quase sempre credenciais) e **reativar** o agendamento em Configurações do modelo semântico → Atualização agendada.
3. ⚠️ → disparar atualização manual. Se não iniciar, verificar o dono do modelo (Configurações → **Assumir** / *Take over*) e refazer as credenciais.
4. 📅 → a atualização rodou, mas a origem parou. Conferir as cargas no BigQuery, as consultas programadas
   e as abas das planilhas que alimentam o dashboard. Depois de corrigir, atualizar o modelo no Power BI.
5. Para conferir que resolveu, rodar o monitor na hora (comando acima).

## 9. Manutenção programada

| Quando | O quê | Como |
|---|---|---|
| **Antes de 12/2028** (24 meses após 04/12/2026) | Renovar o segredo do app | No Entra: app → **Certificados e segredos** → **+ Novo segredo do cliente** → copiar o **Valor** → Secret Manager → `pbi-client-secret` → **+ Nova versão** (desativar anteriores) → rodar o teste → excluir o segredo antigo no Entra. Se esquecer, o monitor manda 🚨 com `HTTP 401 em token` no dia em que vencer. |
| Ao trocar o espaço do Chat | Novo webhook | Passo 4 no espaço novo → nova versão de `gchat-webhook-monitor`. Não precisa reimplantar: o job lê sempre a versão mais recente. |
| Ao incluir cliente | Ver [seção 7](#7-como-incluir-ou-remover-clientes-e-dashboards) | — |
| Ao mudar o código | Publicar | `git push` e depois `bash scripts/implantar_gcp.sh` |
| Se o Administrador do Fabric mudar | Atualizar a seção 5 | — |

## 10. Solução de problemas

> **Relatório recriado = ID novo.** Se um relatório for excluído e publicado de novo (ou republicado com
> outro nome), ele ganha outro `report_id` na URL e o monitor passa a acusar o antigo. Troque o ID em
> `config/dashboards.yaml` e rode `bash scripts/implantar_gcp.sh`. Renomear no próprio Power BI mantém o ID.

| Sintoma | Causa provável | Como resolver |
|---|---|---|
| Nada chegou às 09:30 | Agendamento pausado, job falhou antes de enviar ou webhook inválido | Ver o [Cloud Scheduler](https://console.cloud.google.com/cloudscheduler?project=gdc-zeiss-tecban) (está *Ativado*?) e os logs do job |
| 🚨 com `HTTP 400` ou `401 em token` | Tenant ID, client ID ou segredo do app errados ou **vencidos** | Conferir com o `chk` (passo 6); se preciso, criar segredo novo (seção 9) |
| 🚨 com `KeyError: 'PBI_...'` | Segredo não chegou ao job | Rodar `bash scripts/implantar_gcp.sh` de novo |
| 🔒 em **todos** os dashboards | Configuração de locatário (passo 2b) desligada, ainda propagando, ou app fora do grupo `sg-powerbi-api` | Pedir ao Administrador do Fabric para conferir; esperar 15 min |
| 🔒 "Monitor sem acesso ao relatório" | App não está no workspace, ou relatório excluído/movido | Passo 3 no workspace; conferir a URL |
| 🔒 "Monitor vê o relatório, mas não o histórico do modelo" | App entrou como **Visualizador** | Gerenciar acesso → trocar para **Colaborador** |
| 🔒 "Monitor sem acesso ao modelo semântico" | O modelo fica em **outro workspace** (o card mostra o id e o link) | Passo 3 nesse outro workspace |
| ❌ "Nível de privacidade das fontes não definido" | O Power Query combina fontes sem nível de privacidade definido | Ver o "O que fazer" do card (Credenciais da fonte → Nível de privacidade → Organizacional) |
| ❌ "Falha não classificada" | Erro fora do catálogo | Ler a mensagem no histórico do modelo; incluir o padrão em `src/monitor/diagnose.py` (ver [DIAGNOSTICOS.md](DIAGNOSTICOS.md)) |
| Erro `PERMISSION_DENIED` no `implantar_gcp.sh` | A conta ferramentas@ sem permissão para criar conta de serviço ou papéis no projeto | Pedir a um *Owner* do projeto `gdc-zeiss-tecban` |
| `implantar_gcp.sh` para com "Falta o segredo" | Algum dos 4 segredos não existe | Passo 6 |
| 📅 "Dados só até dd/mm, esperado dd/mm" | A atualização rodou, mas a origem não trouxe dados novos | Conferir a origem (seção 8, rotina 4) |
| ✅ "…data dos dados não verificada (sem permissão para consultar o modelo)" | Opção "Dataset Execute Queries REST API" desligada, ou modelo com RLS/SSO | Pedir ao Administrador do Fabric para conferir a opção (passo 3, nota); em modelo com RLS/SSO, tirar o bloco `dados` |
| ✅ "…data dos dados não verificada (consulta recusada; conferir dados.coluna)" | A coluna do bloco `dados` não existe no modelo publicado (nome errado, ou versão nova do relatório ainda não publicada) | Conferir o nome no Power BI Desktop (`'Tabela'[Coluna]`) e republicar o monitor |

## 11. Segurança

- **O que é sigiloso:** o *Valor* do segredo do app e o link do webhook. Quem tem o segredo lê o histórico
  de atualização dos workspaces liberados; quem tem o webhook posta no espaço do Chat.
- **Onde ficam:** só no Secret Manager do projeto `gdc-zeiss-tecban`. Nunca no código, no GitHub, em
  planilhas, no chat (nem com o Claude) ou digitados na linha de comando.
- **Se vazar:** segredo do app → excluir no Entra e criar outro (seção 9). Webhook → excluir o webhook no
  espaço do Chat e criar outro (passo 4).
- **O que o app consegue fazer:** a liberação de API vale só para o grupo `sg-powerbi-api` e só nos
  workspaces onde ele foi adicionado. O papel Colaborador permitiria editar conteúdo, mas o código
  **só faz leituras** (relatório, modelo, agendamento e histórico e, nos dashboards com o bloco `dados`,
  uma consulta DAX que lê só a maior data de uma coluna).
- **Repositório privado** na organização `refmais`.

**Cuidado no Cloud Shell:** selecionar um texto no terminal já copia, e o botão direito cola. Em 07/12, a
saída de um comando foi colada de volta no terminal e virou comandos (`command not found`, um
`gcloud run jobs deploy` parado pedindo região). Nada mudou, mas foi preciso Ctrl+C. Para mandar uma saída a
alguém, selecione e cole no chat, nunca no terminal.

## 12. Perguntas frequentes

**O acompanhamento vai mandar mensagem a cada hora o dia todo?** Só enquanto houver pendência. Quando
tudo fica em dia, ele manda "✅ Pendências resolvidas" uma vez e fica em silêncio até o dia seguinte. Se
às 09:30 já estiver tudo em dia, ele nem fala.

**E se algo quebrar de novo à tarde, depois de o dia ser encerrado?** O acompanhamento não volta a falar
naquele dia; a falha aparece no card das 09:30 seguinte. Para ver na hora, use o envio manual (4.1): ele
reabre o acompanhamento se houver pendência.

**Por que 09:30?** Para dar tempo de os agendamentos da madrugada e do começo da manhã terminarem, e
avisar antes de os clientes abrirem os dashboards. Dá para mudar (seção 8).

**O monitor atualiza o dashboard quando encontra falha?** Não. Ele só avisa e sugere o que fazer. Disparar
atualizações automaticamente pode piorar casos de credencial ou capacidade.

**Um dashboard atualizado às 06:00 de ontem aparece como ✅ hoje?** Só se o agendamento dele não previa
nenhum horário entre ontem 06:00 e agora (por exemplo, fim de semana num agendamento de dias úteis).
O monitor compara com o **último horário agendado**, não com "hoje".

**E os modelos que não têm agendamento?** São aceitos se tiveram sucesso nas últimas 24 h
(ajustável com `max_age_hours`).

**Qual a diferença entre ✅ e 📅 se os dois atualizaram?** O ✅ diz que o Power BI atualizou e, nos
dashboards com checagem de dados, que o dado mais recente é da data esperada. O 📅 diz que o Power BI
atualizou, mas os dados pararam numa data antiga: o problema está antes do Power BI (carga, consulta
programada ou planilha).

**Por que alguns relatórios da TECBAN sempre têm o mesmo status?** Porque usam o mesmo modelo semântico.
O monitor consulta o modelo uma vez e repete o resultado.

**Por que o código está no GitHub mas roda no Google Cloud?** O GitHub guarda o código e a documentação.
A execução no Google Cloud dá horário exato (o agendador do GitHub atrasa) e mantém os segredos no
Secret Manager, no mesmo padrão do motor de reports.

**Quanto custa?** Praticamente nada: um job de cerca de 1 minuto por dia, um agendamento e 4 segredos,
todos dentro ou perto das cotas gratuitas do Google Cloud.

## 13. Situação na conclusão (07/12/2026)

Monitor no ar com 11 dashboards, dois agendamentos ativos e nenhum 🔒. Pendências que eram dos próprios
dashboards no último card completo antes da conclusão (11:12):

| Dashboard | Situação | Parado desde | Correção |
|---|---|---|---|
| TetraPak | ❌ credencial da fonte; agendamento desligado | 01/12 | Credenciais da fonte de dados → entrar de novo; reativar a atualização agendada |
| ZEISS - INSTITUCIONAL | ❌ nível de privacidade; agendamento desligado | 03/12 | Credenciais da fonte → Nível de privacidade = Organizacional; reativar |
| GIGA+ 2026 | ⛔ agendamento desligado | 04/12 | Reativar a atualização agendada |

Questões em aberto:
- [ ] Confirmar no Entra a data de vencimento do segredo do app (prevista para 12/2028).
- [ ] Conferir a memória de pendências: `gcloud storage cat gs://gdc-zeiss-tecban-monitor-dashboards/estado.json`.
- [ ] Conferir que a imagem do job está certa (seção 8, ou o comando abaixo) depois da colagem acidental no terminal:
  `gcloud run jobs describe monitor-dashboards --region southamerica-east1 --format='value(spec.template.spec.template.spec.containers[0].image)'`

## 14. Limitações e próximos passos

- **Dataflows não são checados.** Se um dataflow anterior falhar e o modelo "atualizar com sucesso" sobre
  dados velhos, o dashboard aparece ✅. Próximo passo: checar também os dataflows de cada workspace.
- **A data dos dados só é checada nos dashboards com o bloco `dados`** (desde 09/12/2026, só o Dashboard
  Lens Wipes). Nos outros, um modelo pode atualizar certinho com a fonte parada. Próximo passo: ligar nos
  demais, o que exige saber a coluna de data da tabela de fatos de cada modelo (seção 7).
- **A checagem olha a maior data do modelo inteiro.** Se uma fonte parar e outra continuar, não acusa.
- **Consultas programadas do BigQuery não são checadas.** Uma cópia de planilha pode falhar por semanas
  sem aviso (aconteceu com o ZEISS Institucional e o B24MAX em nov–dez/2026). Próximo passo combinado:
  listar no card as consultas programadas com erro nas últimas 24 h.
- **Workspaces de clientes em outro tenant** exigiriam um app naquele tenant.
- **Detalhe dos erros de OAuth** aparece como trecho de JSON cortado no card (causa e correção vêm certas).
- **Só um espaço de Chat.** Se cada cliente precisar de um espaço próprio, dá para incluir um webhook por cliente.

---

Outros documentos: [README](../README.md) · [Catálogo de diagnósticos](DIAGNOSTICOS.md)
