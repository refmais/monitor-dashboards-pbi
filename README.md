# Monitor de atualização dos dashboards (Power BI → Google Chat)

Todo dia às **09:30 (Brasília)** este projeto confere se os dashboards Power BI dos clientes
foram atualizados e envia um card num espaço do Google Chat. Quando um dashboard não está em
dia, o card traz a **causa provável** e **o que fazer**. Enquanto houver pendências, ele checa de
novo **a cada hora (10:30 a 18:30)** e avisa o que foi resolvido e o que continua pendente. Quando
tudo fica em dia, manda um último aviso e para até o dia seguinte.

📘 **Documentação completa:** [docs/DOCUMENTACAO_TECNICA.md](docs/DOCUMENTACAO_TECNICA.md). Ela explica
por que a automação existe, o passo a passo com todos os links, como incluir clientes, a operação e a
solução de problemas.

Clientes monitorados hoje: **ZEISS (3)**, **TETRAPAK (1)**, **TECBAN (5)**, **GIGA+ (1)** e
**GOMES DA COSTA (1)**, num total de 11 relatórios. A lista fica em [`config/dashboards.yaml`](config/dashboards.yaml).

## Como funciona

```mermaid
flowchart LR
    A[Cloud Scheduler<br/>09:30 BRT] --> B[job Cloud Run<br/>monitor-dashboards]
    B --> C[API REST Power BI<br/>service principal]
    C --> D{para cada relatório}
    D --> E[relatório → modelo semântico]
    E --> F[histórico de atualização<br/>+ agendamento]
    F --> G[regras de diagnóstico]
    G --> H[card no Google Chat]
```

1. Para cada relatório, descobre o modelo semântico (dataset) por trás dele. Se vários
   relatórios usam o mesmo modelo (comum na TECBAN), o modelo é consultado uma vez só.
2. Lê o **agendamento** do modelo e calcula o último horário em que ele deveria ter rodado
   (respeitando os dias da semana e o fuso do agendamento).
3. Lê o **histórico de atualizações** e compara: houve sucesso depois desse horário?
4. Nos dashboards com o bloco `dados` no YAML (hoje, o Dashboard Lens Wipes), confere também a
   **data do dado mais recente** no modelo. Se a atualização rodou mas os dados pararam, o status é 📅.
5. Se não houve sucesso, classifica o motivo:

| Ícone | Situação | Exemplo de causa provável |
|---|---|---|
| ✅ | Atualizado | — |
| 🔄 | Atualizando agora (ou travado há mais de 2 h) | atualização lenta ou presa |
| ⏳ | Agendado há menos de 30 min e ainda na fila | fila da capacidade |
| ❌ | Última atualização falhou | credencial expirada, gateway offline, timeout, memória, coluna renomeada na fonte… |
| ⚠️ | Horário passou e nada rodou | dono do modelo sem licença ou desligado, capacidade pausada |
| 📅 | Atualizou, mas os dados pararam numa data antiga (só nos dashboards com o bloco `dados`) | carga do BigQuery parada, consulta programada com erro, planilha sem preencher |
| ⛔ | Agendamento desativado | Power BI desligou após 4 falhas seguidas, ou 2 meses sem acesso |
| 🔒 | Monitor sem acesso | app não é membro do workspace, ou relatório excluído |
| 🔗 | DirectQuery/Live | sempre atual, nada a checar |

O catálogo completo de erros e ações está em [`docs/DIAGNOSTICOS.md`](docs/DIAGNOSTICOS.md).

Se o próprio monitor quebrar (segredo vencido, API fora), ele manda uma mensagem 🚨 avisando.
A falta de alerta nunca significa que está tudo bem sem que a checagem tenha rodado.

### Exemplo de mensagem

> **Status de atualização dos dashboards** · 03/12/2026 09:30 · 9/11 em dia
>
> **TECBAN · 4/5 em dia**
> ❌ **Funil TecBan** — Falhou hoje 07:01 (2ª falha seguida)
> **Causa provável:** Credenciais da fonte de dados expiradas ou inválidas
> **O que fazer:** Reautenticar em Configurações do modelo semântico → Credenciais da fonte de dados…
> ✅ Mídia TecBan — Atualizado hoje 07:12
> …
>
> **ZEISS · 3/3 em dia**
> ✅ …

Cada linha é clicável e abre o relatório.

## Estrutura

```
config/dashboards.yaml          lista de clientes e relatórios (editar aqui)
src/monitor/powerbi.py          cliente da API REST do Power BI
src/monitor/diagnose.py         regras de status + catálogo de causas prováveis
src/monitor/gchat.py            monta e envia o card do Google Chat
src/monitor/main.py             orquestra tudo (CLI)
.github/workflows/testes.yml   roda os testes a cada push
Dockerfile, scripts/implantar_gcp.sh   imagem e implantação no Google Cloud
scripts/enviar_agora.sh         envia o card agora
scripts/verificar_acesso.sh     confere login do app, liberação do Power BI e workspaces
tests/                          testes offline (pytest)
docs/DOCUMENTACAO_TECNICA.md    documentação principal (implantação, operação, problemas)
docs/DIAGNOSTICOS.md            catálogo de erros
```

## Configuração

O passo a passo completo está em [`docs/DOCUMENTACAO_TECNICA.md`](docs/DOCUMENTACAO_TECNICA.md#6-passo-a-passo-da-implantação). Em resumo:

1. **App no Microsoft Entra ID** (service principal) com um client secret.
2. **Admin do Power BI** libera "Service principals can use Fabric APIs" para um grupo de segurança que contenha o app.
3. **Adicionar o app como Colaborador** nos 5 workspaces.
4. **Webhook** no espaço do Google Chat.
5. **Código no GitHub**, enviado pelo Cloud Shell.
6. **4 segredos no Secret Manager** (projeto `gdc-zeiss-tecban`): `pbi-tenant-id`, `pbi-client-id`,
   `pbi-client-secret`, `gchat-webhook-monitor`. Nenhum segredo fica no GitHub.
7. **`bash scripts/implantar_gcp.sh`** cria o job do Cloud Run e o agendamento das 09:30.

## Adicionar ou remover um dashboard

Edite `config/dashboards.yaml`. Os IDs vêm da URL do relatório:

```
https://app.powerbi.com/groups/<workspace_id>/reports/<report_id>/...
```

```yaml
  - nome: NOVO CLIENTE
    dashboards:
      - workspace_id: xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx
        report_id: yyyyyyyy-yyyy-yyyy-yyyy-yyyyyyyyyyyy
        nome: Painel de Mídia        # opcional; senão usa o nome do Power BI
        max_age_hours: 48            # opcional; só p/ modelos sem agendamento
        dados:                       # opcional; confere a data do dado mais recente
          coluna: "'Fato'[DATA]"     # coluna de data da tabela de fatos, como em DAX
          atraso_max_dias: 1         # 1 = tem que ter dado de ontem
```

Lembre de adicionar o app do monitor como Colaborador no workspace novo e de rodar
`bash scripts/implantar_gcp.sh` para a mudança valer (detalhes na [seção 7](docs/DOCUMENTACAO_TECNICA.md#7-como-incluir-ou-remover-clientes-e-dashboards)).

## Enviar o status no Chat agora

No Cloud Shell da ferramentas@:

```bash
bash ~/monitor-dashboards-pbi/scripts/enviar_agora.sh
```

Também dá para usar o botão **EXECUTAR** do job no Cloud Run (ver a
[seção 4.1](docs/DOCUMENTACAO_TECNICA.md#41-enviar-o-status-no-chat-agora-sob-demanda) da documentação).

## Rodar localmente

```bash
pip install -r requirements.txt
cp .env.example .env    # preencher
set -a; source .env; set +a
PYTHONPATH=src python -m monitor.main --dry-run      # imprime o card sem enviar
PYTHONPATH=src python -m monitor.main                # envia
PYTHONPATH=src pytest -q                             # testes
```

Para disparar na hora, no Cloud Shell:
`gcloud run jobs execute monitor-dashboards --region southamerica-east1 --wait`.
Os logs de cada execução ficam no Cloud Run → Jobs → monitor-dashboards.

## Limitações conhecidas

- **Atualizar o código:** depois de mudar algo (ex.: `config/dashboards.yaml`), faça o push e rode
  `bash scripts/implantar_gcp.sh` de novo no Cloud Shell para a nova versão valer.
- **Dataflows:** o monitor checa o modelo semântico. Se um dataflow anterior falhar e o modelo
  atualizar "com sucesso" sobre dados velhos, ele aparece como ✅. A checagem de dataflows é
  uma evolução prevista.
- **Data dos dados:** só é checada nos dashboards com o bloco `dados` e olha a maior data do modelo
  inteiro; se uma fonte parar e outra continuar, não acusa. Precisa da opção de locatário
  "Dataset Execute Queries REST API" (ligada por padrão) e não vale para modelos com RLS ou SSO.
- **Workspaces em outro tenant:** se algum cliente hospeda o workspace no tenant dele, o app
  precisa existir e ter acesso naquele tenant.
