"""Ponto de entrada: checa todos os dashboards e envia o resumo ao Google Chat.

Uso:
    python -m monitor.main                       # roda e envia
    python -m monitor.main --dry-run             # só imprime o JSON da mensagem
    python -m monitor.main --wait-until 09:30    # se chegar antes, espera até 09:30 (fuso do config)
    python -m monitor.main --modo acompanhamento # só pendências; silencioso quando tudo já está em dia
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

from . import estado as estado_mod
from .acompanhamento import decidir
from .diagnose import (Result, Status, avaliar, avaliar_dados, consulta_ultima_data,
                       dados_nao_verificados, ler_ultima_data, resultado_erro_api)
from .gchat import Linha, enviar, mensagem_falha_monitor
from .powerbi import PowerBIClient, PowerBIError

log = logging.getLogger("monitor")


def carregar_config(caminho: str | Path) -> dict:
    with open(caminho, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    cfg.setdefault("timezone", "America/Sao_Paulo")
    cfg.setdefault("defaults", {})
    return cfg


def checar_dados(client, ds_ws: str, ds_id: str, cfg_dados: dict, resultado: Result,
                 now: datetime, fuso: str, cache: dict) -> Result:
    """Dashboards com o bloco `dados`: confere a data do dado mais recente no modelo."""
    coluna = str(cfg_dados["coluna"])
    atraso = int(cfg_dados.get("atraso_max_dias", 1))
    chave = (ds_ws, ds_id, coluna)
    try:
        if chave not in cache:
            cache[chave] = ler_ultima_data(client.execute_dax(ds_ws, ds_id, consulta_ultima_data(coluna)))
    except PowerBIError as e:
        log.warning("Data dos dados não verificada (%s): %s", coluna, e)
        return dados_nao_verificados(resultado, e.status)
    except (ValueError, TypeError) as e:  # resposta num formato que não é data
        log.warning("Data dos dados em formato inesperado (%s): %s", coluna, e)
        return dados_nao_verificados(resultado, None)
    return avaliar_dados(resultado, cache[chave], atraso, now, fuso, coluna)


def checar(client, cfg: dict, now: datetime) -> list[Linha]:
    defaults = {"timezone": cfg["timezone"], **cfg["defaults"]}
    cache: dict[tuple[str, str], Result] = {}  # vários relatórios podem usar o mesmo modelo
    cache_dados: dict[tuple[str, str, str], object] = {}
    linhas: list[Linha] = []

    for cliente in cfg["clientes"]:
        for d in cliente["dashboards"]:
            ws, rep = d["workspace_id"], d["report_id"]
            url = f"https://app.powerbi.com/groups/{ws}/reports/{rep}"
            nome = d.get("nome") or rep[:8]
            settings = {**defaults, **{k: v for k, v in d.items()
                                       if k in ("max_age_hours", "pending_minutes", "stuck_minutes")}}
            etapa, ds_ws = "relatorio", ws
            try:
                report = client.get_report(ws, rep)
                nome = d.get("nome") or report.get("name") or nome
                url = report.get("webUrl") or url
                ds_id = report["datasetId"]
                ds_ws = report.get("datasetWorkspaceId") or ws
                chave = (ds_ws, ds_id)
                etapa = "modelo"
                if chave not in cache:
                    dataset = client.get_dataset(ds_ws, ds_id)
                    refreshable = dataset.get("isRefreshable", True)
                    refreshes = client.get_refresh_history(ds_ws, ds_id) if refreshable else []
                    schedule = client.get_refresh_schedule(ds_ws, ds_id) if refreshable else None
                    cache[chave] = avaliar(now, dataset, refreshes, schedule, settings)
                resultado = cache[chave]
            except PowerBIError as e:
                log.warning("%s / %s: %s", cliente["nome"], rep, e)
                resultado = resultado_erro_api(e.status, e.message, etapa,
                                               ds_ws if ds_ws != ws else None)
            else:
                # Só faz sentido olhar a data dos dados quando a atualização está em dia.
                if d.get("dados") and resultado.status is Status.OK:
                    resultado = checar_dados(client, ds_ws, ds_id, d["dados"], resultado, now,
                                             cfg["timezone"], cache_dados)
            log.info("%-15s %-40s %s %s", cliente["nome"], nome[:40], resultado.icone, resultado.titulo)
            linhas.append(Linha(cliente["nome"], nome, url, resultado))
    return linhas


def esperar_ate(hhmm: str, tz: ZoneInfo, limite_min: int = 60) -> None:
    agora = datetime.now(tz)
    h, m = (int(x) for x in hhmm.split(":"))
    alvo = agora.replace(hour=h, minute=m, second=0, microsecond=0)
    espera = (alvo - agora).total_seconds()
    if 0 < espera <= limite_min * 60:
        log.info("Aguardando %.0f s até %s", espera, hhmm)
        time.sleep(espera)


def _serializar(linhas: list[Linha]) -> list[dict]:
    out = []
    for l in linhas:
        r = asdict(l.resultado)
        r["status"] = l.resultado.status.value
        r["ultima_atualizacao"] = (l.resultado.ultima_atualizacao.isoformat()
                                   if l.resultado.ultima_atualizacao else None)
        out.append({"cliente": l.cliente, "nome": l.nome, "url": l.url, **r})
    return out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--config", default=os.environ.get("MONITOR_CONFIG", "config/dashboards.yaml"))
    p.add_argument("--dry-run", action="store_true", help="não envia ao Google Chat; imprime o JSON")
    p.add_argument("--wait-until", metavar="HH:MM", help="se adiantado, espera até este horário")
    p.add_argument("--output", help="grava o resultado detalhado em JSON neste caminho")
    p.add_argument("--modo", choices=["completo", "acompanhamento"],
                   default=os.environ.get("MONITOR_MODO", "completo"),
                   help="completo = card com tudo; acompanhamento = só pendências, a cada hora")
    args = p.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    cfg = carregar_config(args.config)
    tz = ZoneInfo(cfg["timezone"])
    webhook = os.environ.get("GCHAT_WEBHOOK_URL", "")

    if args.wait_until:
        esperar_ate(args.wait_until, tz)

    now = datetime.now(timezone.utc)
    try:
        client = PowerBIClient(os.environ["PBI_TENANT_ID"], os.environ["PBI_CLIENT_ID"],
                               os.environ["PBI_CLIENT_SECRET"])
        linhas = checar(client, cfg, now)
        estado = estado_mod.carregar()
        payload, novo_estado = decidir(args.modo, linhas, estado, now.astimezone(tz),
                                       cfg.get("acompanhamento", {}).get("ultimo_horario", "18:30"))
    except Exception as e:  # o monitor em si quebrou: avisar, nunca ficar em silêncio
        log.exception("Falha no monitor")
        payload = mensagem_falha_monitor(f"{type(e).__name__}: {e}", now.astimezone(tz))
        if args.dry_run or not webhook:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            enviar(webhook, payload)
        return 1

    if args.output:
        Path(args.output).write_text(json.dumps(_serializar(linhas), ensure_ascii=False, indent=2),
                                     encoding="utf-8")

    if payload is None:
        log.info("Acompanhamento: tudo já estava em dia hoje; nada a enviar")
    elif args.dry_run or not webhook:
        if not webhook and not args.dry_run:
            log.warning("GCHAT_WEBHOOK_URL não definido; imprimindo em vez de enviar")
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        enviar(webhook, payload)
        log.info("Mensagem enviada ao Google Chat (modo %s)", args.modo)

    if not args.dry_run:
        try:
            estado_mod.salvar(novo_estado)
        except Exception:
            log.exception("Não consegui salvar o estado (o acompanhamento pode repetir avisos)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
