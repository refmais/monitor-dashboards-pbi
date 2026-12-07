#!/usr/bin/env bash
# Roda o monitor agora e envia o card ao espaço "Status Dashboards" do Google Chat.
# Uso (Cloud Shell da ferramentas@):  bash ~/monitor-dashboards-pbi/scripts/enviar_agora.sh
set -euo pipefail
gcloud config set project gdc-zeiss-tecban >/dev/null 2>&1
echo "Rodando o monitor... (cerca de 1 minuto)"
gcloud run jobs execute monitor-dashboards --region southamerica-east1 --wait
echo "Pronto: confira o card no espaço Status Dashboards do Google Chat."
