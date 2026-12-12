# 03 · Onde mexer: pedido → arquivos → testes → docs

Ache a linha do pedido. Mexa **só** nos arquivos da linha; escreva/ajuste os testes da linha; se
a mudança cria regra de negócio, registre em `docs/DECISIONS.md`. Pedido que cabe em duas linhas:
faça as duas, uma de cada vez. Pedido sem linha: `INCOMPLETE_PLAN: <dúvida>`.

## Tabela de decisão

| # | Pedido | Mexa em | Teste em |
|---|---|---|---|
| 1 | Texto fixo que o cliente recebe (pergunta, recusa, fallback, card) | `app/domain/render.py` (cards são templates Jinja ali) | `tests/unit/domain/test_render.py` + o teste do fluxo |
| 2 | Texto curto fixo (PARAR, anti-abuso) | `app/domain/messages.py` | `tests/unit/test_messages.py` |
| 3 | Aviso ativo por template da Meta / resumo da passagem | `app/domain/notices.py` + `docs/whatsapp-templates.md` | `tests/unit/domain/test_rotation_notices.py` |
| 4 | O que a IA extrai (campo novo, valor novo de `intent`) | `app/domain/extraction.py` (modelo + validador) + `app/domain/prompts.py` (prompt/esquema) + `app/adapters/fake_llm.py` (dublê) + `tests/golden/cases/*.yaml` | `tests/unit/domain/test_extraction.py`, `make golden` |
| 5 | A IA classifica errado um caso concreto | **guarda determinística** em `app/domain/extraction.py` (função `ground_*`, chamada em `app/workers/engine.py:_extract` na ordem de `02-fluxos.md` A5.4) — não mude o prompt para "consertar" | `tests/unit/domain/test_guardrails.py` (simule o erro com um LLM roteirizado) |
| 6 | Próximo passo da conversa (quando passar ao corretor, perguntar, buscar) | `app/domain/decision.py` | `tests/unit/domain/test_decision.py` |
| 7 | Memória da conversa (lista vigente, foco, janela) | `app/domain/state.py` | `tests/unit/domain/test_session_memory.py`, `tests/unit/domain/test_state.py` |
| 8 | Busca/ranking de temporada, preço da estadia | `app/domain/search.py`, `app/domain/pricing.py` | `tests/unit/domain/test_search.py`, `tests/unit/domain/test_pricing.py` |
| 9 | Busca de venda/locação anual, bairro x cidade, margem 10% | `app/domain/listing.py` | `tests/unit/domain/test_modalities.py`, `tests/unit/domain/test_price_order_and_scope.py` |
| 10 | Pergunta institucional (endereço, horário, CRECI, região) | `app/domain/institutional.py` + `render.answer_info` | `tests/unit/domain/test_guardrails.py`, `tests/integration/test_institutional_profile.py` |
| 11 | Regra que só a IA escreveria (frase de abertura/fechamento) | `app/domain/prompts.py` (WRITER) + `app/domain/validator.py` | `tests/unit/domain/test_validator.py` |
| 12 | Coluna/aba da planilha modelo | `app/importer/schema.py` + `app/importer/validate.py` + `app/importer/cells.py` + `app/domain/catalog.py` + `app/models/catalog.py` + migração | `tests/unit/importer/`, `tests/integration/test_import_service.py` |
| 13 | Coluna/tabela nova | `app/models/*.py` + `migrations/versions/NNNN_*.py` (upgrade **e** downgrade; RLS; GRANT de coluna em `tenant`) | `tests/integration/test_migrations.py` (compara modelos × migrações), `tests/integration/test_tenant_isolation.py` |
| 14 | Tela/rota do painel | `app/web/routes_<área>.py` + `app/web/templates/panel/*.html` (+ link em `app/web/templates/panel/_layout.html`) | `tests/integration/test_panel_*.py` ou o teste da área |
| 15 | Configuração por imobiliária | `app/web/routes_settings.py` + template `panel/settings.html` (abas Assistente · Horário · Perfil, um POST por aba, D074); equipe em `panel/team.html`; canais em `app/web/routes_channels.py` + `panel/channels.html` + `app/cli.py` (se precisar de comando) | `tests/integration/test_configuracoes_canais.py` ou o teste da área |
| 16 | Canal (Telegram, chat do site, liga/desliga WhatsApp) | `app/adapters/telegram.py`, `app/api/telegram_webhook.py`, `app/api/webchat.py`, `app/domain/webchat.py`, `app/web/static/webchat.js`, `app/workers/channels.py`, `app/web/routes_channels.py`, `app/workers/responder.py` (saída) | `tests/unit/test_telegram_adapter.py`, `tests/unit/domain/test_webchat.py`, `tests/integration/test_telegram_channel.py`, `tests/integration/test_webchat_channel.py`, `tests/integration/test_channels_service.py` |
| 17 | Fila, debounce, trava, reentrega, rajada | `app/workers/queue.py`, `app/workers/runner.py`, `app/workers/processor.py`, `app/workers/pipeline.py:_superseded` | `tests/integration/test_queue.py`, `tests/integration/test_turn_idempotency.py` |
| 18 | Passagem ao corretor, escalonamento, plantão, contato de retorno (site/Telegram, D083) | `app/workers/handoffs.py`, `app/workers/brokers.py`, `app/domain/hours.py`, `app/domain/rotation.py`, `app/domain/callback.py`, `app/workers/engine.py:_callback_capture` | `tests/integration/test_handoffs.py`, `tests/unit/domain/test_hours.py`, `tests/unit/domain/test_callback.py` |
| 19 | Tarefa periódica nova | função em `app/workers/` + `Job` na lista de `app/scheduler/app.py` | `tests/integration/test_scheduler.py` |
| 20 | LGPD: retenção, exportar/apagar titular, máscara de logs | `app/workers/retention.py`, `app/workers/subject_rights.py`, `app/core/masking.py`, `app/core/logging.py` | `tests/integration/test_retention.py`, `tests/integration/test_subject_rights.py`, `tests/unit/test_masking.py`, `tests/unit/test_logging.py` |
| 21 | Variável de ambiente nova | `app/core/config.py` + `.env.example` + `deploy/docker-compose.yml` (`x-app-env`) | `tests/unit/test_config.py`, `tests/unit/test_compose.py` |
| 22 | Serviço externo novo | interface + real + `Fake*` em `app/adapters/` + escolha em `app/adapters/factory.py` | teste unitário do adaptador com `httpx2.MockTransport` |
| 23 | Demonstração ao Vivo (operador) | `app/workers/live_simulator.py`, `app/domain/simulation.py`, `app/web/routes_simulator.py`, `app/web/static/simulador.js` | `tests/integration/test_live_simulator.py`, `tests/unit/test_simulation.py` |
| 24 | Comando de administração | `app/cli.py` (+ alvo no `Makefile` se for de uso frequente) | `tests/integration/test_cli.py` |
| 25 | Operação / passo de VPS | `docs/runbook.md` (+ `scripts/`, `deploy/`) | `make shellcheck` |
| 26 | Operador: criar, convidar gestor, editar, suspender/reativar imobiliária (D084) | `app/web/routes_tenant_admin.py`, `app/workers/tenant_admin.py`, `app/domain/tenant_admin.py`, `app/onboarding.py`, `app/web/context.py` (só leitura), migração 0019 | `tests/integration/test_operador_imobiliarias.py`, `tests/unit/domain/test_tenant_admin.py` |
| 27 | Agenda de visitas: horários livres, pré-agendamento, bloqueios (D085, `docs/spec-agenda-visitas.md`) | `app/domain/agenda.py`, `app/domain/visit_chat.py` (escolha e textos), `app/models/agenda.py`, `app/workers/agenda.py` (serviço, travas, `ServiceAgenda`), `app/workers/engine.py` (`_visit_*`), job `pre_agendamentos` em `app/scheduler/app.py`, migração 0020 | `tests/unit/domain/test_agenda.py`, `tests/unit/domain/test_visit_chat.py`, `tests/integration/test_agenda_service.py`, ouro V01–V07, E2E A27–A28 |
| 28 | Retomada humana (eco), devolver ao assistente, chip de teste e troca de número (D087) | `app/workers/ingest.py` (`_store_echo`), `app/workers/takeover.py`, `app/workers/tenant_admin.py` (número), `app/web/routes_panel.py`, `app/web/routes_tenant_admin.py`, migração 0021 | `tests/integration/test_retomada_humana.py`, `tests/integration/test_operador_imobiliarias.py` |
| 29 | Agenda de visitas, etapa 4: "1"/"2" do corretor, nova oferta, painel da agenda e Google Agenda (D089) | `app/workers/visits.py` (`VisitService`), `app/workers/calendar_sync.py` (`CalendarSync`, provedores), `app/domain/calendar_sync.py` (porta, `visit_event`), `app/adapters/google_calendar.py`, `app/workers/handoffs.py` ("1"/"2"), `app/web/routes_agenda.py`, `app/web/templates/panel/agenda.html`, migração 0022 | `tests/integration/test_agenda_etapa4.py`, `tests/integration/test_painel_agenda.py`, `tests/unit/domain/test_calendar_sync.py`, `tests/unit/test_google_calendar.py` |
| 30 | Piloto com chip de teste: vincular/trocar número pelo operador, motivos do escalonamento da visita, variáveis de ambiente e `check-piloto` (D090) | `app/domain/tenant_admin.py` (`clean_number`), `app/workers/tenant_admin.py` (`link_number`), `app/web/routes_tenant_admin.py`, `app/workers/visits.py` (`_escalation_reason`), `app/core/config.py` (`_check_public_base_url`, `_check_google_oauth`), `app/piloto.py`, `deploy/docker-compose.yml` | `tests/integration/test_piloto_numero.py`, `tests/integration/test_piloto_trava.py`, `tests/integration/test_piloto_conferencia.py`, `tests/unit/test_piloto_conferencia.py`, `tests/unit/test_compose.py`, `tests/unit/test_config.py` |
| 31 | Página inicial pública em `/` (D091, D092) | `app/web/routes_auth.py` (`root`, `LANDING_SUBTITLE`), `app/web/templates/landing.html`, `app/web/templates/_publico.html` (blocos `og_descricao`, `og_extra`), `app/web/static/painel.css` (bloco D091: `.topo-landing*`, `.landing*`, `.passo-num`) | `tests/integration/test_landing.py`, `tests/unit/test_painel_acessibilidade.py` |
| 32 | Página pública `/fluxo` com os processos em BPMN e DMN, em níveis (D093, D094, D095) | `app/web/routes_public.py` (`flow_page`, `_architecture`), `app/web/templates/public/fluxo.html` (dados dos fluxos no topo; níveis, proteção e regras vêm de `arquitetura.json`), `app/web/static/fluxo.css`, `app/web/static/fluxo.js`, `app/web/static/fluxo/` (gerado por `docs/processos/fonte/pagina.mjs`); modelos e catálogo em `docs/processos/fonte/` (ver `docs/processos/README.md`) | `tests/integration/test_fluxo.py` |
| 33 | Chat embutido do painel: ler e responder a conversa, modelo fora das 24 h, ficha, reatribuir, devolver à IA e tempo real (D100); qualquer regra de quem vê ou responde vale também para o app | regras: `app/workers/conversation_desk.py` (mesa única, app e painel) + `app/domain/app_rules.py`; painel: `app/web/routes_conversa.py`, `app/web/routes_panel.py` (assumir, desfecho, devolver), `app/web/templates/panel/{handoffs,_fila,_conversa,_linha_tempo,_imoveis}.html`, `app/web/static/painel-conversa.js`, `painel.css` (bloco D100); SSE comum: `app/workers/live_events.py`; Caddy: `deploy/Caddyfile` + `app/piloto_app.py` | `tests/integration/test_painel_conversa.py` + `tests/integration/test_app_passagens.py`, `test_app_isolamento.py` (as duas portas) |
| 34 | Imagem no chat (tipos, 5 MB, limpeza de EXIF/GPS, retenção, quem vê/baixa) ou endereço/CEP do imóvel e link do mapa (D101) | domínio puro: `app/domain/media.py`, `app/domain/catalog.py` (`postal_code`, `maps_query`, `PRIVATE_FIELDS`); envio: `Desk.send_image`/`media_file` em `app/workers/conversation_desk.py` + `app/workers/responder.py` (canais); disco: `app/adapters/media_storage.py`; expurgo: `app/workers/media_purge.py` + `app/scheduler/app.py`; rotas: `app/api/app/passagens.py`, `app/web/routes_conversa.py`, `app/api/webchat.py`, `app/api/media_http.py`; planilha: `app/importer/{schema,validate,workbook,model}.py`; agenda: `app/web/routes_agenda.py`, `app/api/app/agenda.py`; app: `mobile/lib/core/{media,photo_picker}.dart`, `mobile/lib/features/inbox/*` | `tests/unit/test_media_lgpd.py`, `tests/integration/test_chat_midia_e_endereco.py`, `tests/integration/test_migrations.py`; app: `mobile/test/unit/chat_imagem_test.dart`, `mobile/test/widget/conversa_imagem_test.dart` |

## Invariantes que nenhuma linha autoriza quebrar

- Fato (casa, preço, data, disponibilidade, capacidade, código) **nunca** vem do texto da IA.
- `app/domain/` não faz I/O. Relógio: receba `today`/`now` por parâmetro.
- Toda consulta de negócio passa por `tenant_session` / `ctx.db()` (RLS). `global_session` só
  para tabelas de `GLOBAL_TABLES` (`app/models/__init__.py`).
- Toda resposta enviada grava `audit_log` (`app/workers/responder.py`).
- Dado pessoal (nome, telefone, chat id, CPF, e-mail) não vai para a IA nem para os logs.
- Dinheiro em centavos (`int`); noites: entrada inclusiva, saída exclusiva; fuso `America/Sao_Paulo`.

## Documentação (regras fixas)

- `docs/DECISIONS.md`: número = maior `Dnnn` existente + 1; a entrada nova entra **logo depois da
  entrada de maior número** (o arquivo tem D041–D044 no fim por histórico; não as mova). Formato:
  `## Dnnn · Título`, depois itens com **Problema/Escolha/Alternativa descartada**.
- `docs/PROGRESS.md`: seção nova logo abaixo da tabela de marcos (primeiro `---`), com
  "concluído em DD/MM/AAAA", testes e "Depende de humano".
- `docs/CHANGELOG.md`: item em "Não lançado" (Adicionado/Corrigido).
- Módulo, rota, migração ou teste criado/apagado/renomeado → `make mapa`.
- Passo operacional → `docs/runbook.md`.
