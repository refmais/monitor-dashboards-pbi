"""Regras que decidem se um modelo está atualizado e, se não estiver, a causa provável.

Funções puras (sem chamadas de rede) para poderem ser testadas offline.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from enum import Enum
from zoneinfo import ZoneInfo


class Status(str, Enum):
    OK = "ok"
    ATUALIZANDO = "atualizando"
    PENDENTE = "pendente"
    FALHOU = "falhou"
    NAO_EXECUTOU = "nao_executou"
    DESATIVADO = "desativado"
    SEM_ACESSO = "sem_acesso"
    NAO_APLICAVEL = "nao_aplicavel"
    DADOS_ATRASADOS = "dados_atrasados"


ICONES = {
    Status.OK: "✅",
    Status.ATUALIZANDO: "🔄",
    Status.PENDENTE: "⏳",
    Status.FALHOU: "❌",
    Status.NAO_EXECUTOU: "⚠️",
    Status.DESATIVADO: "⛔",
    Status.SEM_ACESSO: "🔒",
    Status.NAO_APLICAVEL: "🔗",
    Status.DADOS_ATRASADOS: "📅",
}

# Status que contam como "dashboard está em dia" no resumo.
EM_DIA = {Status.OK, Status.NAO_APLICAVEL}


@dataclass
class Result:
    status: Status
    titulo: str                      # frase curta: o que aconteceu
    causa: str = ""                  # causa provável
    acao: str = ""                   # o que fazer
    detalhe: str = ""                # trecho do erro original
    ultima_atualizacao: datetime | None = None
    falhas_seguidas: int = 0
    extras: dict = field(default_factory=dict)

    @property
    def icone(self) -> str:
        return ICONES[self.status]


# ---------------------------------------------------------------------------
# Catálogo de erros: (id, padrões procurados no texto do erro, causa, ação).
# A ordem importa: o primeiro que casar vence (do mais específico ao genérico).
# ---------------------------------------------------------------------------
CATALOGO = [
    ("credenciais",
     ["credential", "oauth", "accessunauthorized", "unauthorized", "authentication",
      "login failed", "password", "reauthenticat", "token has expired", "consent"],
     "Credenciais da fonte de dados expiradas ou inválidas",
     "Reautenticar em Configurações do modelo semântico → Credenciais da fonte de dados "
     "(comum em conectores OAuth como Google, Meta, SharePoint e BigQuery, ou após troca de senha)."),
    ("gateway",
     ["gateway", "dm_gwpipeline", "on-premises data gateway"],
     "Gateway offline ou inacessível",
     "Confirmar que a máquina do gateway está ligada, com o serviço rodando e atualizado, "
     "e que a fonte está mapeada no gateway."),
    ("timeout",
     ["timeout", "timed out", "timelimit", "time limit", "exceeded the time"],
     "Tempo limite de atualização excedido",
     "O limite é 2 h (Pro) ou 5 h (Premium/Fabric). Reduzir o volume (atualização "
     "incremental, filtros, menos colunas) ou mover o agendamento para um horário com menos carga."),
    ("memoria",
     ["memory", "outofmemory", "resourcegovern", "capacity", "exceedsmaxsize",
      "maximum allowed size", "exceeds the maximum", "insufficient"],
     "Memória ou capacidade insuficiente",
     "O modelo passou do limite da capacidade (1 GB no Pro). Reduzir o tamanho do modelo, "
     "escalonar os horários de atualização ou subir a capacidade."),
    ("limite_api",
     ["toomanyrequests", "429", "throttl", "rate limit", "quota", "concurrent",
      "another refresh", "already in progress"],
     "Limite de requisições ou atualizações simultâneas",
     "A fonte (API de anúncios, BigQuery etc.) ou o Power BI bloqueou por excesso de chamadas. "
     "Espaçar os horários de atualização entre os modelos que usam a mesma fonte."),
    ("privacidade",
     ["privacy level", "formula.firewall", "information is needed in order to combine data",
      "nível de privacidade", "nivel de privacidade"],
     "Nível de privacidade das fontes não definido (Power Query combina fontes diferentes)",
     "No Power BI: Configurações do modelo semântico → Credenciais da fonte de dados → Editar credenciais "
     "de cada fonte → definir o Nível de privacidade (normalmente Organizacional) → Entrar. "
     "Se persistir, no .pbix: Arquivo → Opções → Privacidade → ignorar níveis de privacidade e republicar."),
    ("conexao",
     ["unable to connect", "could not connect", "couldn't connect", "network",
      "connection", "server was not found", "host", "ssl", "certificate", "firewall"],
     "Fonte de dados indisponível (falha de conexão)",
     "Verificar se o servidor ou a API de origem está no ar e acessível; se for "
     "instabilidade, uma nova atualização manual costuma resolver."),
    ("consulta",
     ["datasource.error", "expression.error", "dataformat.error", "datasource.notfound",
      "column", "coluna", "couldn't find", "could not find", "not found", "does not exist",
      "processingerror", "duplicate", "conversion", "type mismatch", "sharepoint", "file"],
     "Erro na consulta ou na estrutura da fonte (Power Query)",
     "Algo mudou na origem: coluna renomeada ou removida, arquivo movido, planilha alterada, "
     "chave duplicada ou tipo de dado inválido. Abrir o .pbix e atualizar para ver a etapa que quebra."),
]


def classificar_erro(service_exception_json: str | None) -> tuple[str, str, str, str]:
    """Retorna (id, causa, ação, trecho_do_erro) a partir do serviceExceptionJson."""
    raw = service_exception_json or ""
    codigo, descricao = "", ""
    try:
        data = json.loads(raw) if raw else {}
        codigo = str(data.get("errorCode", ""))
        descricao = str(data.get("errorDescription", ""))
        if not codigo and isinstance(data.get("error"), dict):
            codigo = str(data["error"].get("code", ""))
    except (ValueError, TypeError):
        descricao = raw
    texto = f"{codigo} {descricao} {raw}".lower()
    trecho = " — ".join(p for p in (codigo, descricao) if p)[:220] or raw[:220]

    for ident, padroes, causa, acao in CATALOGO:
        if any(p in texto for p in padroes):
            return ident, causa, acao, trecho
    return ("desconhecido",
            f"Falha não classificada{f' ({codigo})' if codigo else ''}",
            "Abrir o histórico de atualização do modelo no Power BI e ler a mensagem completa.",
            trecho)


# ---------------------------------------------------------------------------
# Agendamento
# ---------------------------------------------------------------------------
# A API devolve o fuso no padrão Windows; mapeamos os mais comuns.
FUSOS_WINDOWS = {
    "E. South America Standard Time": "America/Sao_Paulo",
    "SA Eastern Standard Time": "America/Fortaleza",
    "Central Brazilian Standard Time": "America/Cuiaba",
    "SA Western Standard Time": "America/Manaus",
    "SA Pacific Standard Time": "America/Bogota",
    "Argentina Standard Time": "America/Argentina/Buenos_Aires",
    "Pacific SA Standard Time": "America/Santiago",
    "Central Standard Time (Mexico)": "America/Mexico_City",
    "Eastern Standard Time": "America/New_York",
    "Central Standard Time": "America/Chicago",
    "Pacific Standard Time": "America/Los_Angeles",
    "GMT Standard Time": "Europe/London",
    "W. Europe Standard Time": "Europe/Berlin",
    "Romance Standard Time": "Europe/Paris",
    "UTC": "UTC",
    "Coordinated Universal Time": "UTC",
}
DIAS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def fuso_do_agendamento(schedule: dict, padrao: str) -> ZoneInfo:
    nome = (schedule or {}).get("localTimeZoneId") or ""
    return ZoneInfo(FUSOS_WINDOWS.get(nome, padrao))


def ultimo_horario_agendado(now: datetime, schedule: dict, fuso_padrao: str) -> datetime | None:
    """Último horário agendado que já passou (<= now). None se não houver agendamento ativo."""
    if not schedule or not schedule.get("enabled") or not schedule.get("times"):
        return None
    tz = fuso_do_agendamento(schedule, fuso_padrao)
    dias = set(schedule.get("days") or DIAS)
    horarios = sorted(schedule["times"], reverse=True)
    local_now = now.astimezone(tz)
    for back in range(8):
        dia = (local_now - timedelta(days=back)).date()
        if DIAS[dia.weekday()] not in dias:
            continue
        for hhmm in horarios:
            h, m = (int(x) for x in hhmm.split(":")[:2])
            slot = datetime(dia.year, dia.month, dia.day, h, m, tzinfo=tz)
            if slot <= local_now:
                return slot
    return None


# ---------------------------------------------------------------------------
# Avaliação principal
# ---------------------------------------------------------------------------
def _dt(value: str | None) -> datetime | None:
    if not value:
        return None
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _hora(dt: datetime, tz: ZoneInfo, now: datetime) -> str:
    local = dt.astimezone(tz)
    hoje = now.astimezone(tz).date()
    if local.date() == hoje:
        return f"hoje {local:%H:%M}"
    if local.date() == hoje - timedelta(days=1):
        return f"ontem {local:%H:%M}"
    return f"{local:%d/%m %H:%M}"


def avaliar(now: datetime, dataset: dict | None, refreshes: list[dict],
            schedule: dict | None, settings: dict) -> Result:
    fuso_padrao = settings.get("timezone", "America/Sao_Paulo")
    tz = ZoneInfo(fuso_padrao)
    max_age = timedelta(hours=settings.get("max_age_hours", 24))
    pending = timedelta(minutes=settings.get("pending_minutes", 30))
    stuck = timedelta(minutes=settings.get("stuck_minutes", 120))

    if dataset is not None and dataset.get("isRefreshable") is False:
        return Result(Status.NAO_APLICAVEL, "Conexão direta (DirectQuery/Live)",
                      causa="O modelo lê a fonte em tempo real; não há atualização agendada para checar.")

    refreshes = sorted(refreshes, key=lambda r: r.get("startTime") or "", reverse=True)
    ultimo = refreshes[0] if refreshes else None
    ultimo_ok = next((r for r in refreshes if r.get("status") == "Completed"), None)
    fim_ok = _dt(ultimo_ok.get("endTime")) if ultimo_ok else None

    falhas = 0
    for r in refreshes:
        if r.get("status") != "Failed":
            break
        falhas += 1

    agendado = ultimo_horario_agendado(now, schedule, fuso_padrao)
    agenda_ativa = bool(schedule and schedule.get("enabled"))
    esperado_desde = agendado or (now - max_age)
    dono = (dataset or {}).get("configuredBy", "")

    base = dict(ultima_atualizacao=fim_ok, falhas_seguidas=falhas, extras={"dono": dono})

    # 1) Em dia
    if fim_ok and fim_ok >= esperado_desde:
        return Result(Status.OK, f"Atualizado {_hora(fim_ok, tz, now)}", **base)

    # 2) Rodando agora
    if ultimo and ultimo.get("status") == "Unknown":
        inicio = _dt(ultimo.get("startTime"))
        if inicio and now - inicio > stuck:
            mins = int((now - inicio).total_seconds() // 60)
            return Result(Status.ATUALIZANDO, f"Atualizando desde {_hora(inicio, tz, now)} ({mins} min)",
                          causa="Atualização possivelmente travada ou muito lenta",
                          acao="Acompanhar; se passar do limite (2 h Pro / 5 h Premium) vai falhar por tempo. "
                               "Avaliar cancelar e disparar de novo.", **base)
        return Result(Status.ATUALIZANDO,
                      f"Atualizando agora (iniciou {_hora(inicio, tz, now) if inicio else '—'})",
                      causa="Atualização em andamento; os dados devem entrar em seguida.", **base)

    # 3) Última tentativa falhou
    if ultimo and ultimo.get("status") == "Failed":
        _, causa, acao, trecho = classificar_erro(ultimo.get("serviceExceptionJson"))
        quando = _dt(ultimo.get("endTime") or ultimo.get("startTime"))
        titulo = f"Falhou {_hora(quando, tz, now)}" if quando else "Última atualização falhou"
        if falhas > 1:
            titulo += f" ({falhas}ª falha seguida)"
        if not agenda_ativa and schedule is not None:
            acao += " Atenção: o agendamento está desativado (o Power BI desliga após 4 falhas seguidas); reativar depois de corrigir."
        return Result(Status.FALHOU, titulo, causa=causa, acao=acao, detalhe=trecho, **base)

    if ultimo and ultimo.get("status") == "Cancelled":
        return Result(Status.FALHOU, "Última atualização foi cancelada",
                      causa="Cancelada manualmente ou interrompida pela capacidade",
                      acao="Disparar uma atualização manual e acompanhar.", **base)

    if ultimo and ultimo.get("status") == "Disabled":
        return Result(Status.DESATIVADO, "Atualização desabilitada",
                      causa="O Power BI desabilitou a atualização deste modelo",
                      acao="Verificar as configurações do modelo semântico e reativar o agendamento.", **base)

    # 4) Sem agendamento ativo e dados velhos
    if not agenda_ativa:
        desde = f"; último sucesso {_hora(fim_ok, tz, now)}" if fim_ok else ""
        return Result(Status.DESATIVADO, f"Agendamento desativado{desde}",
                      causa="Agendamento desligado: o Power BI faz isso após 4 falhas seguidas ou "
                            "2 meses sem ninguém abrir o relatório; também pode ter sido desligado à mão.",
                      acao="Reativar em Configurações do modelo semântico → Atualização agendada "
                           "(e conferir as credenciais antes).", **base)

    # 5) Agendado há pouco e ainda não começou
    if agendado and now - agendado <= pending:
        return Result(Status.PENDENTE, f"Agendado para {_hora(agendado, tz, now)}, ainda não iniciou",
                      causa="Na fila da capacidade; o Power BI pode atrasar o início em até ~15–30 min.",
                      acao="Nenhuma por enquanto.", **base)

    # 6) Horário passou e nada rodou
    desde = f"; último sucesso {_hora(fim_ok, tz, now)}" if fim_ok else ""
    causa = ("O horário agendado passou sem nenhuma tentativa. Causas comuns: o dono do modelo "
             "perdeu a licença Pro ou saiu da empresa, a capacidade estava pausada ou sobrecarregada, "
             "ou o agendamento foi alterado.")
    if dono:
        causa += f" Dono atual: {dono}."
    return Result(Status.NAO_EXECUTOU,
                  f"Não rodou às {_hora(agendado, tz, now) if agendado else '—'}{desde}",
                  causa=causa,
                  acao="Disparar atualização manual; se não iniciar, assumir o modelo (Take over) "
                       "e refazer as credenciais.", **base)


def resultado_erro_api(status_http: int, mensagem: str, etapa: str = "relatorio",
                       workspace_modelo: str | None = None) -> Result:
    """Traduz erro HTTP da API.

    etapa="relatorio": falhou ao abrir o relatório.
    etapa="modelo": o relatório abriu, mas a leitura do modelo semântico foi barrada.
    workspace_modelo: id do workspace do modelo quando ele é DIFERENTE do workspace do relatório.
    """
    detalhe = f"HTTP {status_http} ao ler o {'modelo semântico' if etapa == 'modelo' else 'relatório'}"
    if status_http in (401, 403, 404) and etapa == "modelo":
        if workspace_modelo:
            return Result(Status.SEM_ACESSO, "Monitor sem acesso ao modelo semântico",
                          causa=f"O modelo deste relatório fica em OUTRO workspace (id {workspace_modelo}), "
                                "onde o app do monitor não foi adicionado.",
                          acao=f"Abrir https://app.powerbi.com/groups/{workspace_modelo}/list → Gerenciar acesso "
                               "→ adicionar monitor-dashboards-pbi como Colaborador.",
                          detalhe=detalhe)
        return Result(Status.SEM_ACESSO, "Monitor vê o relatório, mas não o histórico do modelo",
                      causa="O app está no workspace com papel Visualizador. Ler histórico e agendamento "
                            "de atualização exige Colaborador.",
                      acao="No workspace: Gerenciar acesso → monitor-dashboards-pbi → trocar o papel para "
                           "Colaborador.",
                      detalhe=detalhe)
    if status_http in (401, 403, 404):
        return Result(Status.SEM_ACESSO, "Monitor sem acesso ao relatório",
                      causa="O app do monitor não está no workspace, ou o relatório foi excluído/movido.",
                      acao="Adicionar monitor-dashboards-pbi como Colaborador no workspace e conferir a URL.",
                      detalhe=detalhe)
    return Result(Status.SEM_ACESSO, "Erro ao consultar a API do Power BI",
                  causa="Falha temporária da API do Power BI.",
                  acao="Verificar na próxima execução; se persistir, olhar o log do job.",
                  detalhe=f"{detalhe}: {mensagem[:120]}")


# ---------------------------------------------------------------------------
# Data do dado mais recente (opcional: bloco `dados` do dashboard no YAML)
# ---------------------------------------------------------------------------
def consulta_ultima_data(coluna: str) -> str:
    """DAX que devolve a maior data de uma coluna do modelo, ex.: 'Fato'[DATA]."""
    return f'EVALUATE ROW("ultima_data", MAX({coluna}))'


def ler_ultima_data(linhas: list[dict]) -> date | None:
    """Lê a resposta de consulta_ultima_data. None quando a coluna está vazia."""
    if not linhas:
        return None
    valor = next(iter(linhas[0].values()), None)
    if valor in (None, ""):
        return None
    return datetime.fromisoformat(str(valor).replace("Z", "+00:00")).date()


def avaliar_dados(base: Result, ultima: date | None, atraso_max_dias: int,
                  now: datetime, fuso: str, coluna: str = "") -> Result:
    """Completa um resultado ✅ com a data do dado mais recente no modelo.

    atraso_max_dias=1 quer dizer que o modelo tem que ter dado de ontem (ou mais novo).
    Se não tiver, o dashboard vira 📅: a atualização rodou, mas a origem parou.
    """
    hoje = now.astimezone(ZoneInfo(fuso)).date()
    esperado = hoje - timedelta(days=atraso_max_dias)
    extras = {**base.extras, "dados_ate": ultima.isoformat() if ultima else None,
              "dados_esperado": esperado.isoformat()}
    if ultima and ultima >= esperado:
        return replace(base, titulo=f"{base.titulo} · dados até {ultima:%d/%m}", extras=extras)
    if ultima:
        titulo = f"Dados só até {ultima:%d/%m}, esperado {esperado:%d/%m} · {base.titulo}"
    else:
        titulo = f"Modelo sem dados{f' em {coluna}' if coluna else ''} · {base.titulo}"
    return replace(
        base, status=Status.DADOS_ATRASADOS, titulo=titulo, extras=extras,
        causa="O Power BI atualizou, mas a origem não trouxe dados novos: carga parada, "
              "consulta programada com erro ou planilha sem preencher.",
        acao="Conferir a origem: cargas no BigQuery (Supermetrics), consultas programadas e abas das "
             "planilhas. Depois de corrigir, atualizar o modelo no Power BI.")


def dados_nao_verificados(base: Result, status_http: int | None) -> Result:
    """A consulta da data falhou: mantém o status da atualização e avisa no título."""
    if status_http in (401, 403):
        motivo = "sem permissão para consultar o modelo"
    elif status_http == 400:
        motivo = "consulta recusada; conferir dados.coluna"
    else:
        motivo = "falha ao consultar o modelo"
    return replace(base, titulo=f"{base.titulo} · data dos dados não verificada ({motivo})",
                   extras={**base.extras, "dados_erro": status_http})
