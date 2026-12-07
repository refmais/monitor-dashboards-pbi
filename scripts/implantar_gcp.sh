#!/usr/bin/env bash
# Implanta (ou atualiza) o monitor no Google Cloud:
#   - job monitor-dashboards               → card completo (agendado 09:30 e usado no envio manual)
#   - job monitor-dashboards-acompanhamento → só pendências, de hora em hora (10:30 a 18:30);
#                                             fica em silêncio quando tudo já está em dia
#   - bucket com a memória entre execuções (quais pendências havia)
# Rodar no Cloud Shell, na pasta do repositório:  bash scripts/implantar_gcp.sh
set -euo pipefail

PROJETO="${PROJETO:-gdc-zeiss-tecban}"
REGIAO="${REGIAO:-southamerica-east1}"
JOB="monitor-dashboards"
JOB_ACOMP="monitor-dashboards-acompanhamento"
SA_NOME="monitor-dashboards"
SA="${SA_NOME}@${PROJETO}.iam.gserviceaccount.com"
BUCKET="${PROJETO}-monitor-dashboards"
FUSO="America/Sao_Paulo"
HORARIO_COMPLETO="30 9 * * *"        # todo dia 09:30
HORARIO_ACOMP="30 10-18 * * *"       # de hora em hora, 10:30 a 18:30

gcloud config set project "$PROJETO" >/dev/null
gcloud services enable run.googleapis.com cloudscheduler.googleapis.com \
  secretmanager.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com \
  storage.googleapis.com

# Conta de serviço do job (lê os segredos e é usada pelo agendador para disparar os jobs)
gcloud iam service-accounts describe "$SA" >/dev/null 2>&1 || \
  gcloud iam service-accounts create "$SA_NOME" --display-name "Monitor de dashboards Power BI"

for s in pbi-tenant-id pbi-client-id pbi-client-secret gchat-webhook-monitor; do
  gcloud secrets describe "$s" >/dev/null 2>&1 || { echo "Falta o segredo $s (ver docs/DOCUMENTACAO_TECNICA.md, passo 6)"; exit 1; }
  gcloud secrets add-iam-policy-binding "$s" --member "serviceAccount:$SA" \
    --role roles/secretmanager.secretAccessor >/dev/null
done

# Memória entre execuções
gcloud storage buckets describe "gs://$BUCKET" >/dev/null 2>&1 || \
  gcloud storage buckets create "gs://$BUCKET" --location "$REGIAO" --uniform-bucket-level-access
gcloud storage buckets add-iam-policy-binding "gs://$BUCKET" --member "serviceAccount:$SA" \
  --role roles/storage.objectAdmin >/dev/null

SEGREDOS="PBI_TENANT_ID=pbi-tenant-id:latest,PBI_CLIENT_ID=pbi-client-id:latest,PBI_CLIENT_SECRET=pbi-client-secret:latest,GCHAT_WEBHOOK_URL=gchat-webhook-monitor:latest"

# Job principal: build da imagem a partir do código
gcloud run jobs deploy "$JOB" --source . --region "$REGIAO" \
  --service-account "$SA" --max-retries 1 --task-timeout 15m \
  --set-env-vars "STATE_BUCKET=$BUCKET,MONITOR_MODO=completo" \
  --set-secrets "$SEGREDOS"

# Job de acompanhamento: mesma imagem, outro modo
IMAGEM=$(gcloud run jobs describe "$JOB" --region "$REGIAO" \
  --format='value(spec.template.spec.template.spec.containers[0].image)')
gcloud run jobs deploy "$JOB_ACOMP" --image "$IMAGEM" --region "$REGIAO" \
  --service-account "$SA" --max-retries 1 --task-timeout 15m \
  --set-env-vars "STATE_BUCKET=$BUCKET,MONITOR_MODO=acompanhamento" \
  --set-secrets "$SEGREDOS"

agendar () {   # agendar <nome-do-job> <cron>
  local job="$1" cron="$2"
  gcloud run jobs add-iam-policy-binding "$job" --region "$REGIAO" \
    --member "serviceAccount:$SA" --role roles/run.invoker >/dev/null
  local uri="https://run.googleapis.com/v2/projects/${PROJETO}/locations/${REGIAO}/jobs/${job}:run"
  local acao=create
  gcloud scheduler jobs describe "$job" --location "$REGIAO" >/dev/null 2>&1 && acao=update
  gcloud scheduler jobs "$acao" http "$job" --location "$REGIAO" --schedule "$cron" \
    --time-zone "$FUSO" --uri "$uri" --http-method POST --oauth-service-account-email "$SA" \
    --format='value(name,schedule,state)'
}
agendar "$JOB" "$HORARIO_COMPLETO"
agendar "$JOB_ACOMP" "$HORARIO_ACOMP"

echo
echo "Pronto."
echo "  Card completo:   todo dia 09:30          (job $JOB)"
echo "  Acompanhamento:  de hora em hora 10:30-18:30, só se houver pendências (job $JOB_ACOMP)"
echo "Para enviar o card completo agora:  bash scripts/enviar_agora.sh"
