#!/usr/bin/env bash
# Implanta (ou atualiza) o monitor no Google Cloud: job do Cloud Run + Cloud Scheduler 09:30.
# Rodar no Cloud Shell, na pasta do repositório:  bash scripts/implantar_gcp.sh
set -euo pipefail

PROJETO="${PROJETO:-gdc-zeiss-tecban}"
REGIAO="${REGIAO:-southamerica-east1}"
JOB="monitor-dashboards"
SA_NOME="monitor-dashboards"
SA="${SA_NOME}@${PROJETO}.iam.gserviceaccount.com"
HORARIO="30 9 * * *"   # todo dia 09:30
FUSO="America/Sao_Paulo"

gcloud config set project "$PROJETO" >/dev/null
gcloud services enable run.googleapis.com cloudscheduler.googleapis.com \
  secretmanager.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com

# Conta de serviço do job (lê os segredos e é usada pelo agendador para disparar o job)
gcloud iam service-accounts describe "$SA" >/dev/null 2>&1 || \
  gcloud iam service-accounts create "$SA_NOME" --display-name "Monitor de dashboards Power BI"

for s in pbi-tenant-id pbi-client-id pbi-client-secret gchat-webhook-monitor; do
  gcloud secrets describe "$s" >/dev/null 2>&1 || { echo "Falta o segredo $s (ver docs/DOCUMENTACAO_TECNICA.md, passo 6)"; exit 1; }
  gcloud secrets add-iam-policy-binding "$s" --member "serviceAccount:$SA" \
    --role roles/secretmanager.secretAccessor >/dev/null
done

# Build da imagem e criação/atualização do job
gcloud run jobs deploy "$JOB" --source . --region "$REGIAO" \
  --service-account "$SA" --max-retries 1 --task-timeout 15m \
  --set-secrets "PBI_TENANT_ID=pbi-tenant-id:latest,PBI_CLIENT_ID=pbi-client-id:latest,PBI_CLIENT_SECRET=pbi-client-secret:latest,GCHAT_WEBHOOK_URL=gchat-webhook-monitor:latest"

gcloud run jobs add-iam-policy-binding "$JOB" --region "$REGIAO" \
  --member "serviceAccount:$SA" --role roles/run.invoker >/dev/null

# Agendamento diário
URI="https://run.googleapis.com/v2/projects/${PROJETO}/locations/${REGIAO}/jobs/${JOB}:run"
if gcloud scheduler jobs describe "$JOB" --location "$REGIAO" >/dev/null 2>&1; then
  gcloud scheduler jobs update http "$JOB" --location "$REGIAO" --schedule "$HORARIO" \
    --time-zone "$FUSO" --uri "$URI" --http-method POST --oauth-service-account-email "$SA"
else
  gcloud scheduler jobs create http "$JOB" --location "$REGIAO" --schedule "$HORARIO" \
    --time-zone "$FUSO" --uri "$URI" --http-method POST --oauth-service-account-email "$SA"
fi

echo "Pronto. Para testar agora:  gcloud run jobs execute $JOB --region $REGIAO --wait"
