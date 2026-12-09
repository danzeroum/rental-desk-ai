# Passagem de trabalho — D089 (rodapé + agenda etapa 4 + Google Agenda)

Branch: `claude/agenda-etapa4-1796838714` (criada a partir da `main` em `38f58c2`, depois dos
merges dos PRs #34 e #35).

> **Concluída.** As seções 3 e 4 abaixo descrevem o estado do WIP e o roteiro seguido; o
> resultado está na D089 (`docs/DECISIONS.md`), em `docs/PROGRESS.md` e no PR do branch.

Leia antes: `CLAUDE.md`, `docs/SPEC.md`, `docs/spec-agenda-visitas.md`, `AGENTS.md`.

## 1. Pedido do usuário (resumo fiel)

1. **Rodapé público:** trocar a assinatura com o domínio (D086) por
   `Assistente Certo · um produto BuildToValue` (manual da marca). Nenhum grep pelo texto antigo
   pode sobrar no repositório. **Feito.**
2. **Agenda etapa 4 + agenda externa:**
   - porta `CalendarProvider` com `InternalCalendarProvider` (padrão) e `GoogleCalendarProvider`
     (OAuth2 por corretor, tokens cifrados, fallback para a interna se o token vencer ou a API
     oscilar);
   - free/busy do Google somado ao ocupado interno antes de oferecer horários;
   - corretor confirma com "1" (WhatsApp) ou no painel → `confirmed`, auditoria, evento no Google,
     mensagem ao cliente;
   - corretor recusa com "2" ou no painel → libera o horário, apaga evento externo, nova oferta
     automática ao cliente, com limite configurável; passado o limite, a equipe combina;
   - painel: conectar/desconectar Google Agenda, situação (Conectado / Token expirado / Apenas
     agenda interna), design system Maré (tokens da `main`, `--borda-forte` `#83867d`/`#6b7672`,
     alvos ≥ 44 px);
   - testes: (a) disponibilidade combinada, (b) confirmação "1"/painel com evento + aviso ao
     cliente, (c) recusa com nova oferta e escalonamento após limite, (d) fallback do Google,
     (e) rodapé.
   - rodar lint, segurança e toda a suíte antes de concluir; um branch e um PR (o usuário faz o
     merge; nunca aprove nem faça merge).

## 2. Decisões do usuário (respondidas nesta sessão — registrar como D089)

| Pergunta | Resposta |
|---|---|
| Dado no evento do Google | **Sem dado pessoal**: título padronizado, código/título/bairro do imóvel, horário e link da passagem no painel. Nome e telefone ficam no painel (mantém D085 §2.4). |
| Quem conecta | **Cada corretor** a própria agenda; gestor vê a situação de todos e pode desconectar. |
| Limite de novas ofertas | **2, configurável de 0 a 5** (`agenda_config.max_reoffers`). |
| Quando o evento vai ao Google | **Só na confirmação** (o pré-agendamento ocupa só a agenda interna). |

Outras decisões tomadas por mim (registrar em D089, com alternativas):
- `calendars.html`/`blocks.html`/`data*.html` são das noites das casas de temporada (iCal do
  Airbnb), **não** da agenda de visitas. A agenda interna de visitas é `availability_rule` +
  `booking`; o `InternalCalendarProvider` não soma nada nem grava fora (a base já é a fonte).
- Free/busy é lido **fora** das transações com trava (antes de `offer_slots` e de novo antes do
  `hold`), com tempo-limite (6 s); falha → só agenda interna; recusa de credencial (400/401/403)
  → conexão vira `expired` + auditoria `calendar_token_expired`.
- "2" recusa **sem assumir** a passagem (o assistente precisa ler a escolha do cliente); a nova
  oferta devolve a conversa ao assistente (`status=assistant`, `muted_until=now`).
- Quem confirma é quem vai: o primeiro aviso da passagem vai ao corretor dono do pré-agendamento;
  corretor diferente que confirma assume a visita se estiver livre (senão erro "você tem outro
  compromisso..."); gestor confirma sem mudar o dono.
- Janela de 24 h do WhatsApp: fora dela (ou tenant pausado/suspenso/sombra, ou contato com
  PARAR) nada de texto livre ao cliente; auditoria `visit_client_not_notified`; o corretor é
  avisado para falar com o cliente. Telegram e chat do site: sempre.
- Escalonamento após o limite: cliente recebe `render.VISIT_TEAM_WILL_SCHEDULE`, gestores com
  consentimento recebem o template `passagem_copia_gestor` com o motivo, auditoria
  `visit_reoffer_stopped`.
- Novo pré-agendamento numa passagem já existente (após recusa): `VisitService.notify_rehold`
  manda o template `passagem_corretor` ao corretor dono, com o horário no resumo.
- CSP: `form-action 'self' https://accounts.google.com` (o POST "Conectar" termina no Google).
- `state` do OAuth: Redis `rd:gcal:state:<token>`, 10 min, uso único (`GETDEL`), preso ao tenant e
  ao usuário logado. Escopos mínimos: `calendar.freebusy` + `calendar.events`.
- Mensagens de erro/aviso do painel vão por **chave** na URL (`?aviso=`/`?erro=`), nunca texto
  livre refletido (`routes_agenda.NOTICES`/`ERRORS`).
- `HttpGoogleCalendar` só com `GOOGLE_OAUTH_CLIENT_ID`/`GOOGLE_OAUTH_CLIENT_SECRET`; testes usam
  `FakeGoogleCalendar`; sem cliente configurado, o painel mostra "indisponível" e vale a interna.

## 3. O que já está no branch

- **Rodapé:** `app/web/templates/_publico.html`; `tests/integration/test_marca_balcao_certo.py`
  (ASSINATURA nova + `ASSINATURA_ANTIGA` montada em partes, assert de ausência).
- **Migração 0022** `migrations/versions/20261209_0022_agenda_externa_e_recusa.py`: tabela
  `calendar_connection` (RLS `tenant_isolation`), `booking.external_event_id`,
  `booking.declined_by`. `alembic upgrade head` e `alembic check` passaram.
- **Modelos:** `app/models/agenda.py` (`CalendarConnection`, campos novos de `Booking`),
  `app/models/__init__.py`.
- **Domínio:** `app/domain/calendar_sync.py` (porta, `VisitEvent`, `visit_event`, status),
  `app/domain/agenda.py` (`max_reoffers`, `MAX_REOFFERS=5`), `app/domain/notices.py` (resumo
  com "visita pré-agendada … (2 recusa o horário)", `MEMBER_HELP`, textos ao corretor),
  `app/domain/render.py` (`visit_confirmed`, `VISIT_DECLINED`, `VISIT_TEAM_WILL_SCHEDULE`).
- **Adaptador:** `app/adapters/google_calendar.py` (`HttpGoogleCalendar`, `FakeGoogleCalendar`),
  `app/adapters/factory.py` (`build_google_calendar`), `app/core/config.py`, `.env.example`.
- **Serviços:** `app/workers/calendar_sync.py` (`CalendarSync`: provider por corretor, busy,
  publish, withdraw, connect, disconnect, statuses), `app/workers/visits.py` (`VisitService`:
  confirm, decline, notify_rehold, janela 24 h), `app/workers/agenda.py` (`external_busy`,
  `offer_slots(calendars=, exclude=)`, `hold(calendars=)`, `confirm_changed`, `_take_over`,
  `decline`, `declines_for`, `ServiceAgenda.calendars`), `app/workers/handoffs.py` ("1"/"2",
  `visits=`, aviso ao dono), `app/workers/pipeline.py` (agenda externa + `notify_rehold`),
  `app/workers/app.py` e `app/main.py` (wiring: `app.state.agenda_sync`, `app.state.visits`).
- **Painel:** `app/web/routes_agenda.py`, `app/web/templates/panel/agenda.html`, botões na
  passagem (`_handoff_card.html` + `routes_panel._visits`), menu "Agenda de visitas"
  (`_layout.html`), registro em `app/web/panel.py`, CSP em `app/web/common.py`.
- **Testes:** `tests/factories.py` (linha de `calendar_connection` para o teste de isolamento),
  `tests/integration/test_agenda_etapa4.py` (**escrito, nunca executado**; a última edição de
  limpeza de imports pode ter ficado pela metade — confira o arquivo).
- `docs/agentes/MAPA-GERADO.md` regenerado (`make mapa`) — regenere de novo no fim.

## 4. O que falta (em ordem)

1. Subir o banco de teste e migrar:
   ```bash
   TEST_PG_DATA=/var/lib/postgresql/rdtest bash scripts/test-deps-local.sh --reset
   su postgres -c "psql -h /tmp -p 55432 -U postgres -X -q -c \"ALTER USER postgres PASSWORD 'postgres'\""
   DATABASE_MIGRATION_URL=postgresql://rentaldesk_owner:owner_pw@localhost:55432/rentaldesk_test uv run alembic upgrade head
   ```
   (Ou o equivalente do ambiente: `make test` usa docker compose.)
2. `uv run ruff check --fix tests/integration/test_agenda_etapa4.py && uv run ruff format .` e
   rodar `uv run pytest -q tests/integration/test_agenda_etapa4.py`; corrigir o que falhar
   (código ou teste). Pontos que merecem atenção:
   - no teste (c), qual corretor recebe o 2º pré-agendamento depende do rodízio
     (`agenda._rotation`): conferir se é a Bia;
   - `FakeGoogleCalendar` usa `datetime.now` real para validade do token; com o relógio de teste
     no futuro, o token é renovado a cada chamada (esperado);
   - `world.gateway.texts` existe em `FakeWhatsAppGateway`? (usado em test_handoffs).
3. Testes de painel que faltam (usar `tests/integration/panel_client.py` e `_member` de
   `test_panel_manager`, como em `test_retomada_humana.py`):
   - gestor: `GET /painel/agenda` mostra configurações; `POST /painel/agenda/configuracoes`
     salva e valida faixa (`?erro=config-<campo>`);
   - corretor: `POST /painel/agenda/google/conectar` → 303 para `accounts.google.com` com
     `state`; `GET /painel/agenda/google/retorno?state=…&code=abc` → "Conectado"; state reusado
     ou de outro usuário → `?erro=state`; desconectar (corretor só a própria → 403 para outra);
   - `POST /painel/visitas/{id}/confirmar` e `/recusar` (gestor qualquer; corretor de outra
     visita → 403); botões aparecem no cartão da passagem;
   - cabeçalho CSP contém `form-action 'self' https://accounts.google.com`;
   - página sem `style="`.
4. Unidade: `tests/unit/domain/` para `calendar_sync.visit_event` (sem dado pessoal, título
   truncado), `agenda.Settings.from_json` com `max_reoffers` (0, 5, 6 inválido, bool), e
   `notices.summary_text` com `visita_pre_agendada`. `HttpGoogleCalendar` com
   `httpx2.MockTransport` (free/busy, 401 → `CalendarAuthError`, 503/rede →
   `CalendarUnavailableError`, delete 404/410 ignorado, tokens nunca na mensagem de erro).
5. Golden/E2E: conferir se o ouro (`make golden`) e a suíte E2E continuam verdes (o resumo da
   passagem mudou: `summary_text` agora inclui a visita pré-agendada).
6. Docs: `docs/DECISIONS.md` (**D089** com as decisões da seção 2), `docs/spec-agenda-visitas.md`
   (etapa 4 ✅, Google sai de "Fica fora", §2.4 mantido, §5 passos 5–6, §6), `docs/SPEC.md` se
   citar a agenda, `docs/CHANGELOG.md`, `docs/PROGRESS.md`, `docs/runbook.md` (criar cliente
   OAuth no Google Cloud, URI `<PUBLIC_BASE_URL>/painel/agenda/google/retorno`, tela de
   consentimento, verificação do escopo `calendar` acima de 100 usuários, revogação),
   `docs/agentes/03-onde-mexer*` (linha da agenda externa), política de privacidade **não** muda
   (nenhum dado do cliente vai ao Google). Item humano: criar o cliente OAuth e definir as envs.
7. `bash scripts/verificar.sh` (ruff, format, mypy, shellcheck, mapa, migrações ida e volta,
   testes com cobertura, ouro), `uv run bandit -q -c pyproject.toml -r app`,
   `uvx semgrep==1.186.0 scan --error --metrics=off --config p/python --config p/dockerfile --config p/secrets app deploy migrations`.
8. Commit, push e PR para `main` (título sugerido: "Agenda de visitas, etapa 4: confirmar e
   recusar pelo corretor, nova oferta e Google Agenda (D089)"; corpo com o que foi feito, como
   testar, o que ficou de fora). Rodapé dos commits/PR conforme as regras de atribuição da sua
   sessão. Não faça merge.

## 5. Fora do escopo (mencionar no PR)

- Bloqueios do corretor/imóvel pelo painel e grade semanal própria (`availability_rule weekly`)
  pela tela: continuam só por dados; etapa futura.
- Link iCal por corretor (etapa 5) e visitas no lembrete das 9h (etapa 6).
- Aviso ao cliente quando o pré-agendamento vence (job `pre_agendamentos`).
- Agenda compartilhada da equipe no Google (decisão: só por corretor).
