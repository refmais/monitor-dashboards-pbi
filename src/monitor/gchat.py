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


def _secao_resolvidos(resolvidos: list[Linha]) -> dict:
    widgets = []
    for l in resolvidos:
        w = {"decoratedText": {"text": f"✅ <b>{escape(l.cliente)} · {escape(l.nome)}</b><br>"
                                       f"{escape(l.resultado.titulo)}", "wrapText": True}}
        if l.url:
            w["decoratedText"]["onClick"] = {"openLink": {"url": l.url}}
        widgets.append(w)
    return {"header": f"Resolvidos desde a última checagem · {len(resolvidos)}", "widgets": widgets}


def montar_mensagem(linhas: list[Linha], now_local: datetime, *,
                    titulo: str = "Status de atualização dos dashboards",
                    so_pendentes: bool = False,
                    resolvidos: list[Linha] | None = None,
                    resumo: str | None = None,
                    aviso: str | None = None) -> dict:
    total = len(linhas)
    ok = sum(1 for l in linhas if l.resultado.status in EM_DIA)
    problemas = total - ok

    if resumo is None:
        if problemas == 0:
            resumo = f"✅ Todos os {total} dashboards estão atualizados."
        else:
            resumo = f"⚠️ {problemas} de {total} dashboards não estão em dia."
    if aviso:
        resumo += f"\n{aviso}"

    sections = []
    if resolvidos:
        sections.append(_secao_resolvidos(resolvidos))

    clientes: dict[str, list[Linha]] = {}
    for l in linhas:
        if so_pendentes and l.resultado.status in EM_DIA:
            continue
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
        if so_pendentes:
            header = f"{escape(cliente)} · {len(itens)} pendente(s)"
        else:
            em_dia = sum(1 for x in itens if x.resultado.status in EM_DIA)
            header = f"{escape(cliente)} · {em_dia}/{len(itens)} em dia"
        sections.append({"header": header, "widgets": widgets})

    if not sections:
        sections.append({"widgets": [{"textParagraph": {"text": "Nenhuma pendência."}}]})

    return {
        "text": resumo,
        "cardsV2": [{
            "cardId": f"status-dashboards-{now_local:%Y%m%d%H%M}",
            "card": {
                "header": {
                    "title": titulo,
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
