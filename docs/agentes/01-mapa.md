# 01 · Mapa do repositório

O inventário completo (todo módulo, rota, migração e teste) está em
`docs/agentes/MAPA-GERADO.md`, gerado do código. Este arquivo explica **as camadas, quem pode
importar quem e os nomes parecidos** — o que o inventário sozinho não diz.

## Camadas e direção das dependências

```
app/api/  app/web/            ← entrada HTTP (webhooks, painel, operador, demo)
      │        │
      ▼        ▼
app/workers/  app/scheduler/  ← orquestração com I/O (banco, Redis, gateways)
      │
      ├──► app/adapters/      ← mundo externo (WhatsApp, Telegram, LLM, e-mail…) + dublês
      ├──► app/models/        ← tabelas (SQLAlchemy) — só estrutura, sem regra
      ├──► app/core/          ← config, banco/RLS, logs, cripto, auditoria, máscara
      ▼
app/domain/                   ← regras puras (sem I/O). Não importa nada acima dele.
app/importer/                 ← planilha modelo: ler/validar (puro) + `service.py` (banco)
```

Regra prática: **se precisa de banco, rede ou Redis, não é `app/domain/`.** O domínio recebe
dados prontos (ex.: `Catalog`, `ConversationState`) e devolve decisões/textos.

## O que vive em cada pasta

| Pasta | Responsabilidade | Exemplos-chave |
|---|---|---|
| `app/api/` | Webhooks (WhatsApp, Telegram), API pública do chat do site, saúde, rastreio de requisição | `app/api/webhook.py`, `app/api/telegram_webhook.py`, `app/api/webchat.py` |
| `app/web/` | Painel (gestor/corretor), área do operador, kit de demo, páginas públicas | `app/web/routes_*.py`, `app/web/templates/` |
| `app/workers/` | Fila, processamento de lote, motor da conversa, envio, passagem ao corretor | `app/workers/processor.py`, `app/workers/engine.py`, `app/workers/pipeline.py` |
| `app/scheduler/` | Tarefas periódicas (escalonamento, lembrete 9h, relatório, retenção, sync) | `app/scheduler/app.py` (lista de `Job`) |
| `app/domain/` | Regras puras: extração, decisão, estado, busca, preços, textos, validador | `app/domain/decision.py`, `app/domain/render.py` |
| `app/adapters/` | Interfaces + implementação real + dublê (`Fake*`) de cada serviço externo | `app/adapters/factory.py` escolhe pela env |
| `app/models/` | Tabelas e `GLOBAL_TABLES` (as únicas sem `tenant_id`) | `app/models/__init__.py` |
| `app/core/` | Infra transversal | `app/core/rls.py` (`tenant_session`), `app/core/audit.py` |
| `app/importer/` | Planilha modelo (SPEC seção 8) e catálogos fictícios das demos | `app/importer/schema.py`, `app/importer/validate.py` |
| `migrations/versions/` | Alembic, numeração `NNNN` contínua; cada uma com `downgrade` | ver MAPA-GERADO |
| `tests/` | `unit/` (sem I/O), `integration/` (Postgres+Redis reais), `system/`, `golden/`, `load/` | `docs/agentes/04-testes.md` |
| `scripts/` | Utilitários de operação e de agente | `scripts/verificar.sh`, `scripts/test-deps-local.sh` |
| `deploy/` | Docker Compose, Caddy, instalação, backup, papéis do Postgres | `deploy/docker-compose.yml` |
| `docs/` | SPEC, decisões, progresso, runbook, guias | `docs/agentes/` (este guia) |

## Processos em produção (`deploy/docker-compose.yml`)

| Processo | Entrada | O que faz |
|---|---|---|
| `app` | `app/main.py` (`create_app`) | HTTP: webhooks, painel, operador, demo |
| `worker` | `python -m app.workers` → `app/workers/app.py` (`run_worker`) | consome a fila de conversas |
| `scheduler` | `python -m app.scheduler` → `app/scheduler/app.py` (`run_scheduler`) | tarefas periódicas |
| `postgres`, `redis`, `caddy`, `backup` | imagens oficiais | dados, fila, HTTPS, backup cifrado |

## Nomes parecidos (fonte nº 1 de dupla interpretação)

| Se você leu… | É isto | Não confundir com |
|---|---|---|
| `app/workers/channel.py` | credencial do **número de WhatsApp** (token cifrado) | `app/workers/channels.py` |
| `app/workers/channels.py` | **canais por imobiliária** (Telegram, chat do site, liga/desliga WhatsApp), D061/D082 | `channel.py`, `app/domain/webchat.py` |
| `app/workers/simulator.py` | simulador do **painel do gestor** (`/painel/simulador`), sem fila | os dois abaixo |
| `app/workers/live_simulator.py` | **Demonstração ao Vivo** do operador (`/operador/simulador`): pipeline real, telefones `+55 00 99999-0xxx` | `simulator.py` |
| `app/workers/test_drive.py` + `app/domain/test_drive.py` | **test-drive por link** (`/operador/demo` e `/demo/...`, D106): imobiliária real, um telefone fictício por visitante na sub-faixa `+55 00 99999 09…`, cota atômica e expurgo escopado ao link | `live_simulator.py` (leitura da conversa), `demo_purge.py` (limpeza das `is_demo`) |
| `app/provisioning.py` | **demo comercial em um comando** (`provision-demo`, D119): perfil, catálogo `.xlsx`/VRSync, snapshot aprovado e link de test-drive numa transação | `app/cli.py`, `app/onboarding.py` |
| `app/domain/lgpd_dossier.py` + `app/workers/lgpd_dossier.py` | **Dossiê LGPD & Governança** (D120): textos fixos, montagem pura e `dossier_sha256`; fatos lidos com RLS | `app/web/routes_dossier.py` |
| `app/domain/demo_summary.py` + `app/workers/demo_summary.py` | **resumo executivo do test-drive** (D119): conta pura + fatos do link; congelado em `demo_link.summary_snapshot` no expurgo | `test_drive.py` |
| `app/domain/simulation.py` | regras puras da Demonstração ao Vivo (rótulos, telefones simulados) | `simulator.py` |
| `app/domain/retention.py` | prazo de retenção (puro) | `app/workers/retention.py` (aplica no banco) |
| `app/domain/health.py` / `app/workers/health.py` / `app/api/health.py` / `app/core/healthcheck.py` | saúde da imobiliária (regras) / coleta / `/health` HTTP / teste do Docker | — |
| `app/demo.py` | demos "Riviera" e "Litoral" (seed) | `app/importer/sample.py`, `app/importer/listing_sample.py` (os dados) |
| `app/domain/notices.py` | avisos ativos (templates da Meta) e resumo da passagem | `app/domain/messages.py` (textos fixos curtos), `app/domain/render.py` (cards e respostas) |
| `tenant.contact_phone` | telefone da imobiliária para o hóspede | `institutional_profile["contact_phone"]` (texto do perfil, D058) |

## Imobiliárias de demonstração (dados fixos usados nos testes)

| Nome | Criada por | Modalidades | Códigos |
|---|---|---|---|
| Imobiliária Demo Riviera | `seed_demo` em `app/demo.py` | temporada | do `app/importer/sample.py` |
| Imobiliária Demo Litoral | `seed_listing_demo` em `app/demo.py` | locação anual + venda | `LT01`…`LT08` (`app/importer/listing_sample.py`) |

Os seeds são **idempotentes e compartilhados entre testes**: veja as armadilhas em
`docs/agentes/04-testes.md`.
