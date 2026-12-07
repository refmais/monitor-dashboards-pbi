"""Decide o que enviar em cada execução.

- modo "completo" (09:30 e envios manuais): card com todos os dashboards. Se houver pendências,
  avisa que haverá acompanhamento a cada hora.
- modo "acompanhamento" (a cada hora): só fala se ainda havia pendências. Envia as pendências que
  restam e o que foi resolvido desde a última checagem. Quando tudo fica em dia, manda um último
  "tudo resolvido" e fica em silêncio até o envio completo do dia seguinte.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from .diagnose import EM_DIA
from .gchat import Linha, montar_mensagem


def _chave(l: Linha) -> str:
    return f"{l.cliente}|{l.url or l.nome}"


def proximo_acompanhamento(now_local: datetime, ultimo_hhmm: str) -> str:
    """Texto do horário da próxima checagem horária (minuto :30, até ultimo_hhmm)."""
    h_lim, m_lim = (int(x) for x in ultimo_hhmm.split(":"))
    prox = now_local.replace(minute=30, second=0, microsecond=0)
    if prox <= now_local:
        prox += timedelta(hours=1)
    limite = now_local.replace(hour=h_lim, minute=m_lim, second=0, microsecond=0)
    if prox > limite:
        return "amanhã às 09:30"
    return f"às {prox:%H:%M}"


def decidir(modo: str, linhas: list[Linha], estado: dict, now_local: datetime,
            ultimo_hhmm: str = "18:30") -> tuple[dict | None, dict]:
    """Retorna (mensagem ou None para não enviar, novo estado)."""
    hoje = now_local.date().isoformat()
    pendentes = [l for l in linhas if l.resultado.status not in EM_DIA]
    chaves_agora = {_chave(l) for l in pendentes}
    total = len(linhas)
    novo = {"data": hoje, "pendentes": sorted(chaves_agora), "encerrado": not pendentes,
            "atualizado_em": now_local.isoformat(timespec="minutes")}
    proxima = proximo_acompanhamento(now_local, ultimo_hhmm)

    if modo == "completo":
        aviso = (f"🔁 Vou checar as pendências de novo a cada hora (próxima {proxima}) até ficarem resolvidas."
                 if pendentes and proxima != "amanhã às 09:30" else None)
        return montar_mensagem(linhas, now_local, aviso=aviso), novo

    # modo acompanhamento
    mesmo_dia = estado.get("data") == hoje
    if mesmo_dia and estado.get("encerrado"):
        return None, estado  # já estava tudo em dia: silêncio

    antes = set(estado.get("pendentes", [])) if mesmo_dia else set()
    resolvidos = [l for l in linhas if _chave(l) in antes and _chave(l) not in chaves_agora]

    if not pendentes:
        resumo = f"✅ Todas as pendências foram resolvidas. Os {total} dashboards estão em dia."
        msg = montar_mensagem(linhas, now_local, titulo="Pendências resolvidas", so_pendentes=True,
                              resolvidos=resolvidos, resumo=resumo,
                              aviso="Acompanhamento encerrado por hoje; próximo envio amanhã às 09:30.")
        return msg, novo

    resumo = f"⏳ Ainda há {len(pendentes)} de {total} dashboards pendentes."
    if resolvidos:
        resumo += f" {len(resolvidos)} resolvido(s) desde a última checagem."
    aviso = (f"🔁 Próxima checagem {proxima}." if proxima != "amanhã às 09:30"
             else "Última checagem do dia; o que restar volta no envio de amanhã às 09:30.")
    msg = montar_mensagem(linhas, now_local, titulo="Acompanhamento das pendências",
                          so_pendentes=True, resolvidos=resolvidos, resumo=resumo, aviso=aviso)
    return msg, novo
