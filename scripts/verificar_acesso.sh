#!/usr/bin/env bash
# Confere, sem mostrar nenhum segredo:
#  1) se o app consegue fazer login;
#  2) se a opção de locatário do Power BI está ligada (passo 2b, feita pelo Administrador do Fabric);
#  3) em quais workspaces o app já está (passo 3).
# Uso (Cloud Shell da ferramentas@):  bash ~/monitor-dashboards-pbi/scripts/verificar_acesso.sh
set -euo pipefail
gcloud config set project gdc-zeiss-tecban >/dev/null 2>&1
python3 - <<'PY'
import subprocess, json, urllib.request, urllib.parse, urllib.error
s = lambda n: subprocess.run(["gcloud","secrets","versions","access","latest","--secret="+n],
                             capture_output=True, text=True).stdout.strip()
dados = urllib.parse.urlencode({"grant_type": "client_credentials", "client_id": s("pbi-client-id"),
        "client_secret": s("pbi-client-secret"),
        "scope": "https://analysis.windows.net/powerbi/api/.default"}).encode()
try:
    tok = json.load(urllib.request.urlopen(
        f"https://login.microsoftonline.com/{s('pbi-tenant-id')}/oauth2/v2.0/token", dados))["access_token"]
    print("✅ Login do app: OK")
except urllib.error.HTTPError as e:
    print("❌ O app não conseguiu fazer login:", json.load(e).get("error_description", "")[:160])
    raise SystemExit(1)
try:
    ws = json.load(urllib.request.urlopen(urllib.request.Request(
        "https://api.powerbi.com/v1.0/myorg/groups", headers={"Authorization": "Bearer " + tok})))["value"]
    print("✅ Opção de locatário do Power BI: LIGADA")
    print(f"   Workspaces em que o app está: {len(ws)}")
    for w in ws:
        print(f"   - {w['name']}  ({w['id']})")
except urllib.error.HTTPError as e:
    print(f"⏳ Opção de locatário do Power BI: AINDA BLOQUEADA (HTTP {e.code})")
PY
