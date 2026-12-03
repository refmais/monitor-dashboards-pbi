"""Monta e envia a mensagem (card v2) para um webhook do Google Chat."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from html import escape

import requests

from .diagnose import EM_DIA, Result, Status


@dataclass
class Linha:
    cliente: str
    nome: str
    url: str
    resultado: Result


def _texto_linha(l: Linha) -> str:
    r = l.resultado
    partes = [f"{r.icone} <b>{escape(l.nome)}</b>", escape(r.titulo)]
    if r.status not in EM_DIA:
        if r.causa:
            partes.append(f"<b>Causa provável:</b> {escape(r.causa)}")
        if r.acao:
            partes.append(f"<b>O que fazer:</b> {escape(r.acao)}")
        if r.detalhe:
            partes.append(f"<font color=\"#80868b\">{escape(r.detalhe)}</font>")
    return "<br>".join(partes)


def montar_mensagem(linhas: list[Linha], now_local: datetime) -> dict:
    total = len(linhas)
    ok = sum(1 for l in linhas if l.resultado.status in EM_DIA)
    problemas = total - ok

    if problemas == 0:
        resumo = f"✅ Todos os {total} dashboards estão atualizados."
    else:
        resumo = f"⚠️ {problemas} de {total} dashboards não estão em dia."

    sections = []
    clientes: dict[str, list[Linha]] = {}
    for l in linhas:
        clientes.setdefault(l.cliente, []).append(l)

    # Clientes com problema primeiro
    ordem = sorted(clientes.items(),
                   key=lambda kv: all(x.resultado.status in EM_DIA for x in kv[1]))
    for cliente, itens in ordem:
        widgets = []
        for l in sorted(itens, key=lambda x: x.resultado.status in EM_DIA):
            w = {"decoratedText": {"text": _texto_linha(l), "wrapText": True}}
            if l.url:
                w["decoratedText"]["onClick"] = {"openLink": {"url": l.url}}
            widgets.append(w)
        em_dia = sum(1 for x in itens if x.resultado.status in EM_DIA)
        sections.append({
            "header": f"{escape(cliente)} · {em_dia}/{len(itens)} em dia",
            "widgets": widgets,
        })

    return {
        "text": resumo,
        "cardsV2": [{
            "cardId": f"status-dashboards-{now_local:%Y%m%d}",
            "card": {
                "header": {
                    "title": "Status de atualização dos dashboards",
                    "subtitle": f"{now_local:%d/%m/%Y %H:%M} · {ok}/{total} em dia",
                },
                "sections": sections,
            },
        }],
    }


def mensagem_falha_monitor(erro: str, now_local: datetime) -> dict:
    return {"text": (f"🚨 *Monitor de dashboards não conseguiu rodar* ({now_local:%d/%m %H:%M}).\n"
                     f"Sem esta checagem, não dá para garantir que os dashboards foram atualizados hoje.\n"
                     f"Erro: `{erro[:400]}`")}


def enviar(webhook_url: str, payload: dict) -> None:
    r = requests.post(webhook_url, json=payload, timeout=30,
                      headers={"Content-Type": "application/json; charset=UTF-8"})
    if r.status_code >= 300:
        raise RuntimeError(f"Google Chat respondeu HTTP {r.status_code}: {r.text[:300]}")
