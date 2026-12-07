import json
from datetime import datetime, timezone

import pytest

from monitor.diagnose import Status, avaliar, classificar_erro, ultimo_horario_agendado
from monitor.gchat import montar_mensagem
from monitor.main import checar
from monitor.powerbi import PowerBIError

# 03/12/2026 09:30 em Brasília = 12:30 UTC (quinta-feira)
NOW = datetime(2026, 12, 3, 12, 30, tzinfo=timezone.utc)
SET = {"timezone": "America/Sao_Paulo", "max_age_hours": 24, "pending_minutes": 30, "stuck_minutes": 120}
AGENDA = {"enabled": True, "days": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"],
          "times": ["07:00"], "localTimeZoneId": "E. South America Standard Time"}
DS = {"isRefreshable": True, "configuredBy": "dono@agencia.com"}


def ref(status, start, end=None, erro=None):
    r = {"status": status, "startTime": start, "refreshType": "Scheduled"}
    if end:
        r["endTime"] = end
    if erro:
        r["serviceExceptionJson"] = json.dumps(erro)
    return r


def test_ultimo_horario_agendado_pula_fim_de_semana():
    segunda = datetime(2026, 12, 7, 9, 0, tzinfo=timezone.utc)  # 06:00 BRT, antes das 07:00
    slot = ultimo_horario_agendado(segunda, AGENDA, "America/Sao_Paulo")
    assert slot.strftime("%a %H:%M") == "Fri 07:00"


def test_ok_quando_atualizou_depois_do_horario():
    r = avaliar(NOW, DS, [ref("Completed", "2026-12-03T10:00:05Z", "2026-12-03T10:12:00Z")], AGENDA, SET)
    assert r.status is Status.OK
    assert r.titulo == "Atualizado hoje 07:12"


def test_falha_de_credencial_com_contagem():
    erro = {"errorCode": "ModelRefreshFailed_CredentialsNotSpecified", "errorDescription": "x"}
    hist = [ref("Failed", "2026-12-03T10:00:00Z", "2026-12-03T10:01:00Z", erro),
            ref("Failed", "2026-12-02T10:00:00Z", "2026-12-02T10:01:00Z", erro),
            ref("Completed", "2026-12-01T10:00:00Z", "2026-12-01T10:10:00Z")]
    r = avaliar(NOW, DS, hist, AGENDA, SET)
    assert r.status is Status.FALHOU
    assert "Credenciais" in r.causa
    assert r.falhas_seguidas == 2
    assert "2ª falha seguida" in r.titulo


@pytest.mark.parametrize("codigo,desc,esperado", [
    ("DMTS_OAuthTokenRefreshFailedError", "", "credenciais"),
    ("DM_GWPipeline_Gateway_MashupDataAccessError", "", "gateway"),
    ("ModelRefresh_ShortMessage_ProcessingError", "Refresh timed out", "timeout"),
    ("", "The operation has been cancelled because there is not enough memory available", "memoria"),
    ("", "Expression.Error: The column 'Data' of the table wasn't found.", "consulta"),
    ("", "Unable to connect to the remote server", "conexao"),
    ("ModelRefresh_ShortMessage_ProcessingError",
     "Information is needed in order to combine data. Please specify a privacy level for each data source.",
     "privacidade"),
    ("XPTO", "algo estranho", "desconhecido"),
])
def test_catalogo(codigo, desc, esperado):
    ident, *_ = classificar_erro(json.dumps({"errorCode": codigo, "errorDescription": desc}))
    assert ident == esperado


def test_nao_executou_quando_horario_passou_sem_tentativa():
    hist = [ref("Completed", "2026-12-02T10:00:00Z", "2026-12-02T10:10:00Z")]
    r = avaliar(NOW, DS, hist, AGENDA, SET)
    assert r.status is Status.NAO_EXECUTOU
    assert "dono@agencia.com" in r.causa


def test_pendente_quando_agendado_ha_pouco():
    agenda = {**AGENDA, "times": ["09:15"]}
    hist = [ref("Completed", "2026-12-02T12:15:00Z", "2026-12-02T12:20:00Z")]
    assert avaliar(NOW, DS, hist, agenda, SET).status is Status.PENDENTE


def test_em_andamento_e_travado():
    r = avaliar(NOW, DS, [ref("Unknown", "2026-12-03T12:10:00Z")], AGENDA, SET)
    assert r.status is Status.ATUALIZANDO and not r.causa.startswith("Atualização possivelmente")
    r = avaliar(NOW, DS, [ref("Unknown", "2026-12-03T09:00:00Z")], AGENDA, SET)
    assert "travada" in r.causa


def test_agendamento_desativado():
    hist = [ref("Completed", "2026-11-20T10:00:00Z", "2026-11-20T10:10:00Z")]
    r = avaliar(NOW, DS, hist, {**AGENDA, "enabled": False}, SET)
    assert r.status is Status.DESATIVADO


def test_sem_agenda_mas_atualizado_por_api_fica_ok():
    hist = [ref("Completed", "2026-12-03T08:00:00Z", "2026-12-03T08:05:00Z")]
    assert avaliar(NOW, DS, hist, None, SET).status is Status.OK


def test_directquery():
    assert avaliar(NOW, {"isRefreshable": False}, [], None, SET).status is Status.NAO_APLICAVEL


class FakeClient:
    def __init__(self):
        self.chamadas_historico = 0

    def get_report(self, ws, rep):
        if rep == "sem-acesso":
            raise PowerBIError(401, "Unauthorized", "/reports")
        ds_ws = "w-modelo" if rep == "outro-ws" else ws
        if rep == "outro-ws":
            return {"name": "R", "datasetId": "ds9", "datasetWorkspaceId": "w-visualizador", "webUrl": "https://x"}
        return {"name": f"Relatório {rep}", "datasetId": "ds1", "datasetWorkspaceId": ds_ws, "webUrl": "https://x"}

    def get_dataset(self, ws, ds):
        if ws == "w-visualizador":
            raise PowerBIError(403, "insufficient privileges", "/datasets")
        return DS

    def get_refresh_history(self, ws, ds, top=10):
        self.chamadas_historico += 1
        return [ref("Completed", "2026-12-03T10:00:00Z", "2026-12-03T10:05:00Z")]

    def get_refresh_schedule(self, ws, ds):
        return AGENDA


def test_checar_reaproveita_modelo_e_trata_sem_acesso():
    cfg = {"timezone": "America/Sao_Paulo", "defaults": {}, "clientes": [
        {"nome": "TECBAN", "dashboards": [{"workspace_id": "w", "report_id": "a"},
                                          {"workspace_id": "w", "report_id": "b"},
                                          {"workspace_id": "w", "report_id": "sem-acesso"}]}]}
    fake = FakeClient()
    linhas = checar(fake, cfg, NOW)
    assert fake.chamadas_historico == 1
    assert [l.resultado.status for l in linhas] == [Status.OK, Status.OK, Status.SEM_ACESSO]

    msg = montar_mensagem(linhas, NOW)
    assert msg["text"].startswith("⚠️ 1 de 3")
    assert msg["cardsV2"][0]["card"]["sections"][0]["header"] == "TECBAN · 2/3 em dia"


def test_sem_acesso_ao_modelo_distingue_visualizador_e_outro_workspace():
    cfg = {"timezone": "America/Sao_Paulo", "defaults": {}, "clientes": [
        {"nome": "X", "dashboards": [{"workspace_id": "w-visualizador", "report_id": "a"},
                                     {"workspace_id": "w", "report_id": "outro-ws"}]}]}
    l1, l2 = checar(FakeClient(), cfg, NOW)
    assert l1.nome == "Relatório a" and "Visualizador" in l1.resultado.causa
    assert "OUTRO workspace" in l2.resultado.causa and "w-visualizador" in l2.resultado.causa


# --- acompanhamento a cada hora ---------------------------------------------
from zoneinfo import ZoneInfo

from monitor.acompanhamento import decidir, proximo_acompanhamento
from monitor.diagnose import Result
from monitor.gchat import Linha

TZ = ZoneInfo("America/Sao_Paulo")


def _l(nome, status):
    return Linha("C", nome, f"https://x/{nome}", Result(status, "t"))


def test_proximo_acompanhamento():
    assert proximo_acompanhamento(datetime(2026, 12, 7, 9, 30, 5, tzinfo=TZ), "18:30") == "às 10:30"
    assert proximo_acompanhamento(datetime(2026, 12, 7, 11, 16, tzinfo=TZ), "18:30") == "às 11:30"
    assert proximo_acompanhamento(datetime(2026, 12, 7, 18, 30, 4, tzinfo=TZ), "18:30") == "amanhã às 09:30"


def test_fluxo_do_dia():
    t0930 = datetime(2026, 12, 7, 9, 30, tzinfo=TZ)
    linhas = [_l("a", Status.OK), _l("b", Status.FALHOU), _l("c", Status.ATUALIZANDO)]
    msg, est = decidir("completo", linhas, {}, t0930)
    assert "a cada hora" in msg["text"] and est["encerrado"] is False and len(est["pendentes"]) == 2

    # 10:30: c terminou, b continua -> manda só b e lista c como resolvido
    linhas = [_l("a", Status.OK), _l("b", Status.FALHOU), _l("c", Status.OK)]
    msg, est = decidir("acompanhamento", linhas, est, t0930.replace(hour=10))
    secoes = msg["cardsV2"][0]["card"]["sections"]
    assert secoes[0]["header"].startswith("Resolvidos") and "c" in secoes[0]["widgets"][0]["decoratedText"]["text"]
    assert secoes[1]["header"] == "C · 1 pendente(s)"
    assert msg["text"].startswith("⏳ Ainda há 1 de 3")

    # 11:30: tudo ok -> mensagem final e encerra
    linhas = [_l("a", Status.OK), _l("b", Status.OK), _l("c", Status.OK)]
    msg, est = decidir("acompanhamento", linhas, est, t0930.replace(hour=11))
    assert msg["text"].startswith("✅ Todas as pendências foram resolvidas") and est["encerrado"] is True

    # 12:30: silêncio
    msg, est2 = decidir("acompanhamento", linhas, est, t0930.replace(hour=12))
    assert msg is None and est2 == est


def test_acompanhamento_silencioso_quando_0930_ja_estava_tudo_ok():
    t = datetime(2026, 12, 7, 9, 30, tzinfo=TZ)
    _, est = decidir("completo", [_l("a", Status.OK)], {}, t)
    msg, _ = decidir("acompanhamento", [_l("a", Status.OK)], est, t.replace(hour=10))
    assert msg is None


def test_estado_de_ontem_nao_vale_hoje():
    ontem = {"data": "2026-12-06", "pendentes": [], "encerrado": True}
    msg, _ = decidir("acompanhamento", [_l("b", Status.FALHOU)], ontem,
                     datetime(2026, 12, 7, 10, 30, tzinfo=TZ))
    assert msg is not None
