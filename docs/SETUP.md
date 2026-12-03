# Configuração passo a passo

Tempo estimado: 20–30 min. Os passos 1 e 2 precisam de quem administra o Azure/Entra ID
e o Power BI da empresa.

## 1. Criar o app (service principal) no Microsoft Entra ID

1. Abra o [portal do Azure](https://portal.azure.com) → **Microsoft Entra ID** → **Registros de aplicativo** → **Novo registro**.
2. Nome: `monitor-dashboards-pbi`. Tipo de conta: *somente este diretório*. Sem URI de redirecionamento.
3. Na página do app, anote:
   - **ID do aplicativo (cliente)** → `PBI_CLIENT_ID`
   - **ID do diretório (locatário)** → `PBI_TENANT_ID`
4. **Certificados e segredos** → **Novo segredo do cliente** (validade sugerida: 24 meses).
   Copie o **Valor** na hora → `PBI_CLIENT_SECRET`.
   Anote na agenda a data de vencimento: quando o segredo vencer, o monitor avisa com 🚨.
5. **Não** é preciso adicionar permissões de API (Power BI Service) no app. Com service
   principal, o acesso vem do passo 3 (membro do workspace).

## 2. Liberar service principals no Power BI (admin do tenant)

1. No Entra ID, crie um **grupo de segurança** (ex.: `sg-powerbi-api`) e adicione o app como membro.
2. No Power BI: **Configurações → Portal de administração → Configurações do locatário**.
3. Em *Configurações do desenvolvedor*, habilite **"Service principals can use Fabric APIs"**
   (nome antigo: *Allow service principals to use Power BI APIs*) e restrinja ao grupo criado.
4. A alteração pode levar até 15 min para valer.

## 3. Dar acesso aos workspaces

Em cada workspace abaixo: **Gerenciar acesso → Adicionar pessoas ou grupos** → procure
`monitor-dashboards-pbi` → papel **Colaborador** (Contributor).

| Cliente | Workspace ID |
|---|---|
| ZEISS | `89efe498-9f56-4354-b0b4-032f3a88d8f4` |
| TETRAPAK | `81840253-0f1e-4a8c-b4f4-f9670685a3e0` |
| TECBAN | `881bb279-dd28-4925-98d5-109b5c9c5279` |
| GIGA+ | `233d13b7-a2c8-4037-931b-75edacde5613` |
| GOMES DA COSTA | `317e5c42-dd82-44a8-a3bb-b3441cb980b9` |

> O papel Visualizador não basta: o histórico e o agendamento de atualização exigem Colaborador ou acima.
> Se algum relatório usa um modelo semântico de **outro** workspace, o app precisa de acesso a esse workspace também.
> Nesse caso, o card mostra 🔒 para esse relatório.

## 4. Webhook do Google Chat

1. No Google Chat, abra o espaço que vai receber os alertas.
2. Nome do espaço → **Apps e integrações** → **Webhooks** → **Adicionar webhook**.
3. Nome: `Monitor de dashboards`. Avatar opcional.
4. Copie a URL → `GCHAT_WEBHOOK_URL`.

Se a opção não aparecer, o admin do Google Workspace precisa permitir webhooks de entrada.

## 5. Subir o código no GitHub (pelo Cloud Shell)

Mesmo caminho do motor de reports: Cloud Shell da conta ferramentas@
(https://shell.cloud.google.com/?project=gdc-zeiss-tecban).

1. Crie o repositório vazio `monitor-dashboards-pbi` (privado) na organização do GitHub.
2. No Cloud Shell, envie o `monitor-dashboards-pbi.zip` (menu ⋮ → Fazer upload) e rode:

```bash
cd ~ && unzip -q monitor-dashboards-pbi.zip && cd monitor-dashboards-pbi
git remote add origin git@github.com:<org>/monitor-dashboards-pbi.git
git push -u origin main
```

## 6. Guardar os segredos no Secret Manager

No Cloud Shell. O `read -rsp` não mostra o valor na tela nem deixa no histórico:

```bash
gcloud config set project gdc-zeiss-tecban
for s in pbi-tenant-id pbi-client-id pbi-client-secret gchat-webhook-monitor; do
  read -rsp "Valor de $s: " V; echo
  printf '%s' "$V" | gcloud secrets create "$s" --data-file=- 2>/dev/null \
    || printf '%s' "$V" | gcloud secrets versions add "$s" --data-file=-
  unset V
done
```

## 7. Implantar e agendar

```bash
cd ~/monitor-dashboards-pbi
bash scripts/implantar_gcp.sh
```

O script cria a conta de serviço `monitor-dashboards`, dá acesso aos 4 segredos, gera a imagem,
cria o job `monitor-dashboards` no Cloud Run (região southamerica-east1) e o agendamento diário
às 09:30 (America/Sao_Paulo) no Cloud Scheduler.

## 8. Testar

```bash
gcloud run jobs execute monitor-dashboards --region southamerica-east1 --wait
```

Em ~1 min o card chega no espaço do Chat. Depois disso, a execução diária roda sozinha.

## Problemas comuns na configuração

| Sintoma | Causa |
|---|---|
| 🚨 com `HTTP 400/401 em token` | tenant, client ID ou secret errados, ou secret vencido |
| 🔒 em todos os relatórios | passo 2 não aplicado (ou ainda propagando) |
| 🔒 em um cliente só | app não foi adicionado àquele workspace |
| Nada chega no Chat | URL do webhook errada; ver os logs do job no Cloud Run |
| Script para com "Falta o segredo" | passo 6 não feito para aquele segredo |
