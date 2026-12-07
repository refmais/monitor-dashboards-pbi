"""Memória entre execuções: quais dashboards estavam pendentes e se o dia já foi encerrado.

Guardado num objeto do Cloud Storage (variável STATE_BUCKET) ou, localmente, num arquivo
(.estado.json) quando a variável não existe.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

OBJETO = "estado.json"


def _bucket():
    from google.cloud import storage  # import tardio: só no Google Cloud
    return storage.Client().bucket(os.environ["STATE_BUCKET"])


def carregar() -> dict:
    try:
        if os.environ.get("STATE_BUCKET"):
            blob = _bucket().blob(OBJETO)
            return json.loads(blob.download_as_text()) if blob.exists() else {}
        p = Path(os.environ.get("STATE_FILE", ".estado.json"))
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    except Exception:  # estado ilegível não pode impedir o aviso
        return {}


def salvar(estado: dict) -> None:
    texto = json.dumps(estado, ensure_ascii=False, indent=2)
    if os.environ.get("STATE_BUCKET"):
        _bucket().blob(OBJETO).upload_from_string(texto, content_type="application/json")
    else:
        Path(os.environ.get("STATE_FILE", ".estado.json")).write_text(texto, encoding="utf-8")
