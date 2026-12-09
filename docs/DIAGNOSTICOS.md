# Catálogo de diagnósticos

A lógica fica em [`src/monitor/diagnose.py`](../src/monitor/diagnose.py).

## Como o status é decidido

```
último horário agendado que já passou  (ex.: hoje 07:00; numa segunda, a sexta 07:00 se o agendamento é só em dias úteis)
        │
        ├─ houve sucesso terminado depois dele? ─────────────► ✅ Atualizado
        │     └─ (só com o bloco `dados`) o dado mais recente
        │        é anterior ao esperado? ────────────────────► 📅 Dados parados
        ├─ a atualização mais recente está rodando? ─────────► 🔄 Atualizando (travada se > 2 h)
        ├─ a mais recente falhou? ───────────────────────────► ❌ Falhou + causa pelo código do erro
        ├─ a mais recente foi cancelada ou desabilitada? ────► ❌ / ⛔
        ├─ o agendamento está desligado? ────────────────────► ⛔ Agendamento desativado
        ├─ o horário passou há menos de 30 min? ─────────────► ⏳ Na fila
        └─ senão ────────────────────────────────────────────► ⚠️ Não rodou
```

Modelos **sem agendamento** (atualizados por API, Power Automate ou à mão) são aceitos se
tiveram sucesso nas últimas `max_age_hours` (padrão 24 h).

**Data dos dados (opcional).** Nos dashboards com o bloco `dados` no YAML, depois do ✅ o monitor roda no
modelo `EVALUATE ROW("ultima_data", MAX(<coluna>))` pela API *executeQueries*. Se a data for anterior a
hoje menos `atraso_max_dias`, o status vira 📅 (conta como pendência). Se a consulta falhar, o status
continua ✅ e o título avisa "data dos dados não verificada".

## Falhas: código do erro → causa provável

O texto do erro (`serviceExceptionJson`) é comparado com os padrões abaixo, nesta ordem.
O primeiro que casar define a causa.

| # | Causa provável | Padrões procurados | O que fazer |
|---|---|---|---|
| 1 | Credenciais expiradas ou inválidas | `credential`, `oauth`, `unauthorized`, `authentication`, `login failed`, `password`, `token has expired` | Reautenticar em Configurações do modelo → Credenciais da fonte de dados |
| 2 | Gateway offline | `gateway`, `DM_GWPipeline` | Ligar a máquina e o serviço do gateway; conferir o mapeamento da fonte |
| 3 | Tempo limite excedido | `timeout`, `timed out`, `time limit` | Atualização incremental, filtros, mudar horário |
| 4 | Memória ou capacidade | `memory`, `capacity`, `resourcegovern`, `exceedsmaxsize` | Reduzir o modelo, escalonar horários, subir capacidade |
| 5 | Limite de requisições | `429`, `throttl`, `quota`, `rate limit`, `concurrent` | Espaçar horários entre modelos que usam a mesma API |
| 5b | Nível de privacidade não definido | `privacy level`, `Formula.Firewall`, `information is needed in order to combine data` | Credenciais da fonte → Nível de privacidade (Organizacional) em cada fonte |
| 6 | Fonte indisponível | `unable to connect`, `network`, `connection`, `ssl` | Checar se a fonte está no ar; tentar manual |
| 7 | Erro na consulta (Power Query) | `Expression.Error`, `DataSource.Error`, `column`, `not found`, `duplicate` | Coluna renomeada, arquivo movido, tipo inválido: abrir o .pbix e atualizar |
| – | Não classificada | — | Ler a mensagem completa no histórico do modelo |

O card também mostra **quantas falhas seguidas** o modelo acumula. Na 4ª, o Power BI desliga o
agendamento sozinho, e o status passa a ⛔ até alguém reativar.

## Ajustar ou criar regras

Adicione uma tupla em `CATALOGO` (em `diagnose.py`) **antes** das genéricas e um caso em
`tests/test_monitor.py::test_catalogo`. Rode `PYTHONPATH=src pytest -q`.

Ideia: quando aparecer uma falha "não classificada" no Chat, copie o código do erro para cá.
