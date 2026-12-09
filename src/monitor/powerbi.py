"""Cliente mínimo da API REST do Power BI (autenticação por service principal)."""
from __future__ import annotations

import json
import time

import requests

API = "https://api.powerbi.com/v1.0/myorg"
SCOPE = "https://analysis.windows.net/powerbi/api/.default"


class PowerBIError(Exception):
    def __init__(self, status: int, message: str, path: str):
        super().__init__(f"HTTP {status} em {path}: {message}")
        self.status = status
        self.message = message
        self.path = path


class PowerBIClient:
    def __init__(self, tenant_id: str, client_id: str, client_secret: str,
                 session: requests.Session | None = None, timeout: int = 30):
        self.tenant_id = tenant_id
        self.client_id = client_id
        self.client_secret = client_secret
        self.http = session or requests.Session()
        self.timeout = timeout
        self._token: str | None = None
        self._token_exp = 0.0

    # --- autenticação -----------------------------------------------------
    def _access_token(self) -> str:
        if self._token and time.time() < self._token_exp - 60:
            return self._token
        url = f"https://login.microsoftonline.com/{self.tenant_id}/oauth2/v2.0/token"
        r = self.http.post(url, data={
            "grant_type": "client_credentials",
            "client_id": self.client_id,
            "client_secret": self.client_secret,
            "scope": SCOPE,
        }, timeout=self.timeout)
        if r.status_code != 200:
            raise PowerBIError(r.status_code, _short(r.text), "token")
        body = r.json()
        self._token = body["access_token"]
        self._token_exp = time.time() + int(body.get("expires_in", 3600))
        return self._token

    # --- HTTP -------------------------------------------------------------
    def _request(self, method: str, path: str, params: dict | None = None,
                 body: dict | None = None) -> dict:
        for attempt in range(4):
            r = self.http.request(method, f"{API}{path}", params=params, json=body, timeout=self.timeout,
                                  headers={"Authorization": f"Bearer {self._access_token()}"})
            if r.status_code == 429 or r.status_code >= 500:
                wait = int(r.headers.get("Retry-After", 2 ** attempt * 5))
                time.sleep(min(wait, 60))
                continue
            if r.status_code != 200:
                raise PowerBIError(r.status_code, _short(r.text), path)
            return r.json()
        raise PowerBIError(r.status_code, _short(r.text), path)

    def _get(self, path: str, params: dict | None = None) -> dict:
        return self._request("GET", path, params=params)

    # --- endpoints usados -------------------------------------------------
    def get_report(self, group_id: str, report_id: str) -> dict:
        return self._get(f"/groups/{group_id}/reports/{report_id}")

    def get_dataset(self, group_id: str, dataset_id: str) -> dict:
        return self._get(f"/groups/{group_id}/datasets/{dataset_id}")

    def get_refresh_history(self, group_id: str, dataset_id: str, top: int = 10) -> list[dict]:
        return self._get(f"/groups/{group_id}/datasets/{dataset_id}/refreshes",
                         params={"$top": top}).get("value", [])

    def get_refresh_schedule(self, group_id: str, dataset_id: str) -> dict | None:
        try:
            return self._get(f"/groups/{group_id}/datasets/{dataset_id}/refreshSchedule")
        except PowerBIError as e:
            if e.status in (400, 404):  # modelos sem agendamento possível
                return None
            raise

    def execute_dax(self, group_id: str, dataset_id: str, query: str) -> list[dict]:
        """Roda uma consulta DAX só de leitura no modelo (API executeQueries).

        Devolve as linhas da primeira tabela do resultado. Exige a opção de locatário
        "Dataset Execute Queries REST API" ligada e não vale para modelos com RLS ou SSO.
        """
        path = f"/groups/{group_id}/datasets/{dataset_id}/executeQueries"
        corpo = self._request("POST", path, body={"queries": [{"query": query}],
                                                  "serializerSettings": {"includeNulls": True}})
        resultado = (corpo.get("results") or [{}])[0]
        tabela = (resultado.get("tables") or [{}])[0]
        erro = resultado.get("error") or tabela.get("error")
        if erro:
            raise PowerBIError(400, _short(json.dumps(erro, ensure_ascii=False)), path)
        return tabela.get("rows", [])


def _short(text: str, n: int = 300) -> str:
    text = (text or "").strip().replace("\n", " ")
    return text[:n]
