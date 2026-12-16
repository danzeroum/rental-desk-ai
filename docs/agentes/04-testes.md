# 04 · Testes: subir, rodar, escrever e armadilhas

## Subir as dependências de teste

Postgres 16 na porta **55432** (banco `rentaldesk_test`, papéis `rentaldesk_owner`/`owner_pw`,
`rentaldesk_app`/`app_pw` sem BYPASSRLS, `rentaldesk_ops`/`ops_pw`) e Redis 7 na **56379**
(banco 15). Senhas fixas, só para teste.

| Ambiente | Comando |
|---|---|
| Com Docker | `make test-deps-up` (usa `deploy/docker-compose.test.yml`) · desligar: `make test-deps-down` |
| Sem Docker (sandbox de agente) | `bash scripts/test-deps-local.sh` · banco do zero: `bash scripts/test-deps-local.sh --reset` |

As URLs ficam em `tests/conftest.py` (`TEST_DATABASE_URL`, `TEST_DATABASE_MIGRATION_URL`,
`TEST_DATABASE_OPS_URL`, `TEST_REDIS_URL`) e podem ser trocadas por variável de ambiente. As
migrações rodam sozinhas no começo da sessão de testes de integração
(`tests/integration/conftest.py:migrated_database`).

## Rodar

| Objetivo | Comando |
|---|---|
| Entrega (igual ao CI) | `bash scripts/test-deps-local.sh --reset` e depois `bash scripts/verificar.sh` (a ida e volta das migrações pressupõe banco limpo) |
| Sem banco | `bash scripts/verificar.sh --rapido` |
| Um arquivo | `uv run pytest tests/integration/test_telegram_channel.py -q` |
| Um teste | `uv run pytest "tests/unit/domain/test_decision.py::test_nome" -q` |
| Conjunto de ouro | `make golden` (FakeLLM) · com IA real: `make golden-live` (precisa de chave; Maritaca: `LLM_PROVIDER=openai_compatible LLM_BASE_URL=https://chat.maritaca.ai/api MODELS=S5,sabiazinho-4`) |
| Bateria de 40 conversas da imobiliária (D108) | Camada A (FakeLLM, no `verificar.sh`): `uv run pytest tests/golden/test_imobiliaria_bateria_conversas.py -q` · Camada B (IA real): `uv run python -m scripts.bateria_maritaca_imobiliaria --concorrencia 3 [--so imob-c13] [--repeticoes 3]` (relatório em `docs/golden/`) |
| Massa de 165 frases da imobiliária (D109) | CI: `uv run pytest tests/golden/test_massa_imobiliaria.py -q` · diagnóstico: `uv run python -m scripts.diagnostico_massa_imobiliaria --llm fake\|maritaca [--amostra] [--so imob-b05-01] --saida <pasta>` |
| Suíte de validação (lindo-imoveis-litoral, D078) | `make e2e` (FakeLLM, banco e fila reais) · com IA real: `make e2e-live MODELO=S5 [RUNS=3] [GATE=1] [CENARIOS="S05 B06"]` (relatório e `.jsonl` por volta em `relatorios/suite/`) |
| Lint | `make lint` (ruff, formatação, mypy, shellcheck) |

## Onde cada tipo de teste vai

| Pasta | Pode usar | Para quê |
|---|---|---|
| `tests/unit/domain/` | só `app/domain` (+ `FakeLLM` e `ConversationEngine` com `Catalog` em memória) | regras, conversas de vários turnos sem banco |
| `tests/unit/` | adaptadores com `httpx2.MockTransport`, config, logs | contratos externos, parsing |
| `tests/integration/` | Postgres + Redis reais, `TestClient` do FastAPI | fluxo ponta a ponta, RLS, painel, worker |
| `tests/system/` | processos e scripts | backup/restauração, falhas, implantação |
| `tests/golden/cases/*.yaml` | motor + FakeLLM | contrato de comportamento conversa a conversa |
| `tests/golden/bateria_imobiliaria.py` | motor + FakeLLM ou IA real + `tests/golden/conferencias_imobiliaria.py` | cenários multi-volta com conferência por severidade; lacuna conhecida = `xfail(strict=True)` com motivo |
| `tests/e2e_suite/cenarios.yaml` | bancada com banco, fila e worker reais + catálogo importado + oráculo | suíte S/A/B (D078); `fake: false` só com IA real; esperado sempre calculado do catálogo |

## Peças prontas (reuse; não crie paralelas)

| Peça | Onde | Serve para |
|---|---|---|
| `Chat` (motor em memória, estado passa adiante) | `tests/unit/domain/test_session_memory.py`, `tests/unit/domain/test_guardrails.py` | conversa de vários turnos sem banco |
| `ScriptedLLM` (IA "errando" de propósito) | `tests/unit/domain/test_guardrails.py` | provar que a guarda é do código |
| `setup_tenant`, `World`, `GUEST`, fixtures `redis`/`keyring` | `tests/integration/test_pipeline.py` | imobiliária com catálogo e número de WhatsApp |
| `create_tenant`, `create_user`, `seed_tenant_data` | `tests/factories.py` | dados mínimos por tabela |
| `panel_client`, `PanelClient` (login, CSRF, `run`) | `tests/integration/panel_client.py` | rotas do painel e webhooks via HTTP |
| `Worker` (processador + pipeline + passagens reais; `llm=`, `telegram=`) e `_enter`/`_operator` | `tests/integration/test_live_simulator.py` | rodar a fila de verdade e entrar numa imobiliária |
| `processor(...)`, `SlowLLM`, `BurstLLM` | `tests/integration/test_turn_idempotency.py` | concorrência, reentrega, rajada |
| `FakeTelegramGateway`, `FakeWhatsAppGateway`, `FakeMailer`, `FakeTranscriber` | `app/adapters/` | nada sai para fora; o teste lê o que "sairia" |
| `capture_logs` (structlog) | `structlog.testing` | conferir eventos de log (ex.: `turno_processado`) |

## Armadilhas conhecidas (cada uma já custou uma rodada)

1. **Demos compartilhadas.** `seed_demo`/`seed_listing_demo` reaproveitam a mesma imobiliária
   entre testes. Não conte linhas da tabela inteira: filtre pelo seu contato/chat (ids aleatórios,
   ex.: `new_chat()` em `tests/integration/test_telegram_channel.py`) ou meça antes/depois.
2. **Ids únicos globais.** Bot do Telegram é único entre imobiliárias: em tenant novo, gere id
   aleatório (`_bot_id()` em `tests/integration/test_channels_service.py`).
3. **Banco sujo de rodadas antigas** dá falha "fantasma": `bash scripts/test-deps-local.sh --reset`.
4. **Migração editada depois de aplicada** no banco de teste não reaplica (já está em `head`):
   `alembic downgrade <anterior>` e `upgrade head` com `DATABASE_MIGRATION_URL` de dono, ou `--reset`.
5. **Postgres/Redis parados** depois de o sandbox ficar ocioso: rode `scripts/test-deps-local.sh`
   de novo (idempotente).
6. **FakeLLM é um dublê por regras** (`app/adapters/fake_llm.py`): ele não entende tudo. Se um
   teste depende de uma leitura que a IA real faria, use `ScriptedLLM`/LLM roteirizado em vez de
   "ensinar" o FakeLLM — e só mude o FakeLLM quando o golden também precisar.
7. **Não mate processos por nome** (`pkill -f app.workers` mata o pytest, cujo caminho de
   cobertura contém o nome). Guarde o PID.
8. **Testes sensíveis a tempo** (calendário, limite de taxa, carga) podem falhar só numa rodada
   lenta; rode o arquivo isolado antes de concluir que quebrou.
9. **Relógio:** o motor e o pipeline recebem `clock`/`today`; `created_at` vem do banco (`now()`).
   Para "mensagem antiga", atualize `created_at` com `func.now() - timedelta(...)`.

## Definição de pronto

`bash scripts/verificar.sh` verde (lint, formatação, mypy, shellcheck, mapa em dia, migrações
ida-volta-ida, unidade+integração+sistema com cobertura, módulos centrais ≥ 90%, conjunto de
ouro). Se algo não pôde rodar (sem banco, sem Docker), diga exatamente o quê no relatório final.
