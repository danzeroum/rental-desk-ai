# rental-desk-ai — comandos do dia a dia. `make help` lista tudo.
SHELL := /usr/bin/env bash
.DEFAULT_GOAL := help

COMPOSE      := docker compose --project-directory . -f deploy/docker-compose.yml --env-file .env
TEST_COMPOSE := docker compose --project-directory . -f deploy/docker-compose.test.yml
UV           := uv run
# pse-suite (D104): repositório irmão, fixado por commit; não é dependência do app.
PSE_SUITE_REF ?= a2d30748cd391c202a73bac2b343b884d28c1b2c
PSE_SUITE_DIR ?= ../pse-suite
SCRIPTS      := deploy/*.sh deploy/backup/*.sh deploy/postgres/*.sh scripts/*.sh

.PHONY: help
help: ## Lista os comandos
	@grep -hE '^[a-z0-9-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2}'

.env:
	@deploy/gen-env.sh .env

# --- Sistema -----------------------------------------------------------------
.PHONY: up down logs ps migrate operator tenant provision-demo reset-totp seed-demo template backup restore restore-drill test-restore check-isolation check-piloto stamp-git-sha pre-push
up: .env ## Sobe tudo (gera .env com segredos na primeira vez; UP_PROFILES=caddy inclui o Caddy standalone)
	@deploy/stamp-git-sha.sh
	$(COMPOSE) $(if $(UP_PROFILES),--profile $(UP_PROFILES),) up -d --build --wait

stamp-git-sha: ## Registra o commit atual (APP_GIT_SHA) no .env antes do build/up
	@deploy/stamp-git-sha.sh

down: ## Para tudo (mantém os dados)
	$(COMPOSE) down

logs: ## Acompanha os logs
	$(COMPOSE) logs -f --tail=200

ps: ## Estado dos serviços
	$(COMPOSE) ps

migrate: .env ## Aplica as migrações do banco
	$(COMPOSE) run --rm --build migrate

backup: ## Gera um backup cifrado agora
	$(COMPOSE) exec backup backup-now

operator: ## Cria o operador e imprime o convite (EMAIL=voce@exemplo.com)
	@test -n "$(EMAIL)" || { echo "use: make operator EMAIL=voce@exemplo.com" >&2; exit 2; }
	$(COMPOSE) exec -T app python -m app.cli create-operator --email "$(EMAIL)"

tenant: ## Cria imobiliária e convida o gestor (NAME="Imobiliária Sol" EMAIL=gestor@...)
	@test -n "$(NAME)" -a -n "$(EMAIL)" || { echo 'use: make tenant NAME="Imobiliária Sol" EMAIL=gestor@exemplo.com' >&2; exit 2; }
	$(COMPOSE) exec -T scheduler python -m app.cli create-tenant --name "$(NAME)" --gestor-email "$(EMAIL)"

provision-demo: ## Imobiliária demo pronta: perfil + catálogo + snapshot aprovado + test-drive (D119)
	@test -n "$(OPERATOR)" -a -n "$(EMAIL)" -a -n "$(CATALOG)" || { echo 'use: make provision-demo OPERATOR=voce@... EMAIL=gestor@... CATALOG=/caminho/catalogo.xlsx|.xml|https://... [NAME=...] [PROFILE=/caminho/perfil.json] [ARGS="--dry-run --json"]' >&2; exit 2; }
	$(COMPOSE) exec -T app python -m app.cli provision-demo --operator-email "$(OPERATOR)" --email "$(EMAIL)" --catalog "$(CATALOG)" $(if $(NAME),--name "$(NAME)") $(if $(PROFILE),--profile "$(PROFILE)") $(ARGS)

reset-totp: ## Apaga o autenticador de quem perdeu o celular (EMAIL=...)
	@test -n "$(EMAIL)" || { echo "use: make reset-totp EMAIL=pessoa@exemplo.com" >&2; exit 2; }
	$(COMPOSE) exec -T app python -m app.cli reset-totp --email "$(EMAIL)"

seed-demo: ## Cria/renova a Imobiliária Demo Riviera (RF25); PNID=<número de teste> e DEMO_WHATSAPP_TOKEN no shell
	$(COMPOSE) exec -T -e DEMO_WHATSAPP_TOKEN scheduler python -m app.cli seed-demo $(if $(PNID),--phone-number-id "$(PNID)")

template: ## Gera a planilha modelo (planilha-modelo.xlsx) e o exemplo Demo Riviera
	$(UV) python -m app.importer template --out planilha-modelo.xlsx
	$(UV) python -m app.importer sample --out exemplo-demo-riviera.xlsx

restore: ## Restaura um backup e troca o banco (FILE=/backups/... | latest | remote); para app, worker e scheduler antes
	@test "$(CONFIRM)" = "sim" || { echo 'confirme: make restore FILE=latest CONFIRM=sim (o banco atual fica guardado como rentaldesk_antes_<data>)' >&2; exit 2; }
	$(COMPOSE) stop app worker scheduler
	$(COMPOSE) exec -T backup restore-backup "$(or $(FILE),latest)" --swap
	$(COMPOSE) run --rm migrate
	$(COMPOSE) exec -T backup sh -c 'cat /backups/erasures.jsonl 2>/dev/null || true' \
	  | $(COMPOSE) run --rm -T scheduler python -m app.cli replay-erasures --merge-stdin
	$(COMPOSE) up -d --wait

check-isolation: ## Auditoria de isolamento entre imobiliárias (RLS) com o papel da aplicação
	bash scripts/check_isolation.sh

check-piloto: ## Conferência antes do piloto: migrações, configuração, marca, app móvel (push, SSE, RLS) e a imobiliária (SLUG=rita-imoveis)
	$(COMPOSE) run --rm -T migrate python -m app.piloto migracoes
	$(COMPOSE) exec -T scheduler python -m app.piloto conferir $(if $(SLUG),--slug "$(SLUG)")
	$(COMPOSE) exec -T caddy cat /etc/caddy/Caddyfile | $(COMPOSE) exec -T scheduler python -m app.piloto caddy -

restore-drill: ## Exercício de restauração (RTO): restaura o último backup num banco à parte, confere e apaga
	$(COMPOSE) exec -T backup restore-backup "$(or $(FILE),latest)"

test-restore: ## Restauração isolada (D121): Postgres descartável, alembic, tabelas e verify-audit-chain; RPO/RTO (FILE=latest|remote|/caminho)
	FILE="$(or $(FILE),latest)" bash scripts/test-restore.sh

# --- Desenvolvimento ----------------------------------------------------------
.PHONY: dev fmt lint test coverage-core test-unit test-deps-up test-deps-down test-deps-local verificar verificar-rapido mapa atlas golden golden-live shellcheck security load app-smoke pse-install pse-check marketing-media marketing-dossie marketing-fontes marketing-og marketing-simulacao divulgacao-og marketing-demo-presencial site site-conferir
dev: ## Instala as dependências locais (uv)
	uv sync --frozen

fmt: ## Formata o código
	$(UV) ruff format .
	$(UV) ruff check --fix .

lint: ## ruff + mypy + shellcheck
	$(UV) ruff check .
	$(UV) ruff format --check .
	$(UV) mypy
	@$(MAKE) --no-print-directory shellcheck

shellcheck:
	uvx --from shellcheck-py==0.11.0.1 shellcheck $(SCRIPTS)

pre-push: ## Checagem rápida pré-push (ruff + mypy + shellcheck + drift de mapa/atlas; mesma lógica do CI)
	$(UV) ruff format --check .
	$(UV) ruff check .
	$(UV) mypy app tests
	@$(MAKE) --no-print-directory shellcheck
	$(UV) python -m scripts.mapa_do_repositorio --check
	$(UV) python -m scripts.gerar_atlas_bpm --verificar

marketing-media: ## Mídia da landing (vídeo e prints) do produto real com catálogo fictício, em ambiente descartável (OUT=marketing/site/assets/demo-AAAA-MM)
	bash scripts/gerar_midia_marketing.sh $(OUT)

marketing-fontes: ## Fontes .woff2 da vitrine (OFL, versões pinadas) em marketing/site/assets/fonts/
	bash scripts/baixar_fontes_landing.sh marketing/site/assets/fonts

marketing-og: ## og-card-v4.jpg (1200×630, < 300 KB) da vitrine (--icones refaz os ícones -v3), renderizados de HTML local com as fontes do site (sem rede)
	node scripts/gerar_og_card.mjs

divulgacao-og: ## Imagem de reserva do Open Graph da Tela-Ponte /i/... (1200×630, neutra, fontes locais, sem rede; D129)
	node scripts/gerar_og_imovel.mjs

site: ## Vitrine estática (D140): HTML de marketing/site/ a partir do catálogo comercial (YAML), de marketing/content/*.json e dos templates
	$(UV) python -m scripts.gerar_site

site-conferir: ## Confere se marketing/site/ está em dia com as fontes (sai com 1 se precisar de make site)
	$(UV) python -m scripts.gerar_site --conferir

marketing-simulacao: ## Micro-teste da vitrine: respostas do motor real (FakeLLM, catálogo fictício) em exemplo.html e simulacao.json (rode make site depois)
	$(UV) python -m scripts.gerar_simulacao_vitrine

marketing-demo-presencial: ## PDFs A4 sintéticos do kit de demo presencial (placa e ficha da Maré Alta, MA-101), sem banco e sem rede
	$(UV) python -m scripts.gerar_demo_presencial

marketing-dossie: ## PDF do Dossiê LGPD de exemplo (seguranca.html) do produto real com imobiliária fictícia, em ambiente descartável
	DECISION_LEDGER_ENABLED=true MM_DRIVER=scripts/gerar_dossie_exemplo.mjs MM_SEM_VIDEO=1 bash scripts/gerar_midia_marketing.sh marketing/site/assets/demo-2026-12

test: ## Testes de unidade e integração, com cobertura (precisa de make test-deps-up)
	$(UV) pytest tests/unit tests/integration tests/system --cov --cov-report=term-missing
	@$(MAKE) --no-print-directory coverage-core

# SPEC, seção 5: cobertura ≥ 80% nos módulos centrais (aqui exigimos 90%).
CORE_MODULES := app/domain/*,app/importer/*,app/workers/engine.py,app/core/masking.py
coverage-core:
	$(UV) coverage report --include='$(CORE_MODULES)' --fail-under=90 --skip-covered

test-unit: ## Só testes de unidade (sem Postgres/Redis)
	$(UV) pytest tests/unit

test-deps-up: ## Postgres e Redis de teste (portas 55432 e 56379)
	$(TEST_COMPOSE) up -d --wait

# tests/system/test_backup_restore.py cria bancos como superusuário: precisa de
# TEST_DATABASE_ADMIN_URL (padrão postgres:postgres@localhost:55432, o mesmo de test-deps-up e
# test-deps-local). Com outro Postgres de teste, exporte a URL do superusuário dele.
test-deps-local: ## Postgres e Redis de teste SEM Docker (sandbox de agente); --reset: RESET=1
	bash scripts/test-deps-local.sh $(if $(RESET),--reset,)

verificar: ## Verificação completa de entrega, igual ao CI (lint, mapa, migrações, testes, ouro)
	bash scripts/verificar.sh

verificar-rapido: ## Verificação sem banco: lint, mapa, unidade e conjunto de ouro
	bash scripts/verificar.sh --rapido

mapa: ## Regenera docs/agentes/MAPA-GERADO.md a partir do código
	$(UV) python -m scripts.mapa_do_repositorio

atlas: ## Atlas BPM do operador (D134): inventário JSON e HTML offline a partir de docs/processos e do código
	$(UV) python -m scripts.gerar_atlas_bpm

test-deps-down:
	$(TEST_COMPOSE) down -v

golden: ## Conjunto de ouro com o FakeLLM determinístico
	$(UV) pytest tests/golden -q -s

app-smoke: ## App móvel (Flutter) ponta a ponta contra a API local (precisa de make test-deps-up e flutter)
	bash scripts/app-smoke.sh

golden-live: ## Compara modelos no conjunto de ouro (LLM_API_KEY; Maritaca: LLM_PROVIDER=openai_compatible MODELS=S5,sabiazinho-4)
	$(UV) python -m tests.golden.compare $(if $(MODELS),--models $(MODELS)) --out docs/golden/comparacao-$$(date +%F).md

e2e: ## Suíte de validação (D078) na trilha FakeLLM, com banco e fila reais (make test-deps-up)
	$(UV) pytest tests/integration/test_suite_validacao.py -q

e2e-live: ## Suíte com IA real: MODELO=S5 [CENARIOS="S05 B06"] [RUNS=3] [GATE=1] [PLANILHA=arquivo.xlsx]
	$(UV) python -m tests.e2e_suite $(CENARIOS) --modelo $(MODELO) $(if $(RUNS),--runs $(RUNS)) $(if $(GATE),--gate) $(if $(PLANILHA),--planilha $(PLANILHA)) --saida relatorios/suite

load: ## Teste de carga: 200 conversas em 10 imobiliárias (precisa de make test-deps-up)
	$(UV) python -m tests.load.run_load

pse-install: ## Instala a pse-suite fixada (PSE_SUITE_REF) do clone irmão em .pse-venv (PSE_SUITE_DIR=../pse-suite)
	@test -d "$(PSE_SUITE_DIR)/.git" || { echo "pse-suite não encontrada em $(PSE_SUITE_DIR): clone danzeroum/pse-suite ou passe PSE_SUITE_DIR=..." >&2; exit 1; }
	@test "$$(git -C "$(PSE_SUITE_DIR)" rev-parse HEAD)" = "$(PSE_SUITE_REF)" || { echo "pse-suite fora do commit fixado: git -C $(PSE_SUITE_DIR) checkout $(PSE_SUITE_REF)" >&2; exit 1; }
	python3 -m venv .pse-venv
	.pse-venv/bin/pip install -q "$(PSE_SUITE_DIR)"

pse-check: ## Régua pse-suite (LGPD/segurança/ética) contra a triagem em docs/pse; pula sem a suíte instalada
	bash scripts/pse-check.sh

security: ## Auditoria de dependências, SAST e segredos no histórico (gitleaks via Docker)
	uv export --frozen --no-dev --no-hashes --format requirements-txt -o /tmp/rental-desk-requirements.txt
	$(UV) pip-audit --strict -r /tmp/rental-desk-requirements.txt
	$(UV) bandit -q -c pyproject.toml -r app
	docker run --rm -v "$(CURDIR):/repo" ghcr.io/gitleaks/gitleaks:v8.28.0 git /repo --redact
