# 02 · Fluxos: o caminho de uma mensagem, função por função

Notação: `arquivo:função`. A ordem dos passos é a ordem do código — **mude um passo no lugar
dele**, não crie um caminho paralelo.

## A. Mensagem do cliente → resposta (WhatsApp, Telegram e chat do site)

### A1. Entrada (processo `app`)

| Canal | Passos |
|---|---|
| WhatsApp | `app/api/webhook.py:receive` → confere `X-Hub-Signature-256` → `app/adapters/whatsapp_webhook.py:parse_webhook` → `app/workers/ingest.py:ingest_batch` (rota `tenant_route` pelo `phone_number_id`) |
| Telegram | `app/api/telegram_webhook.py:receive` → rota global (`app/workers/channels.py:route_tenant`) → sob RLS, `app/workers/channels.py:inbound_channel` + `app/adapters/telegram.py:secret_matches` → `app/adapters/telegram.py:parse_update` → piloto (`chat_allowed`) → `app/workers/ingest.py:ingest_channel_message` |
| Chat do site | `app/api/webchat.py:send_message` → rota global (`app/workers/channels.py:route_web_tenant`) → sob RLS, `web_channel` + origem autorizada (`app/domain/webchat.py:origin_allowed`) → sessão no Redis (`_visitor`) → limite por IP → `app/workers/ingest.py:ingest_channel_message` |
| Demonstração ao Vivo | `app/web/routes_simulator.py` → `app/workers/live_simulator.py` → `app/workers/ingest.py:ingest_for_tenant` (telefones simulados; nada vai à Meta) |

Depois, comum a todos: `app/workers/ingest.py:_ingest_inbound` → `_store_inbound` (contato,
conversa e mensagem; **idempotente pelo `external_id`** — RF01) → `audit_log`
(`message_received`) → `app/workers/queue.py:WorkQueue.register_inbound` (anti-abuso) →
`WorkQueue.schedule` (debounce: `DEBOUNCE_QUIET_SECONDS`/`DEBOUNCE_MAX_SECONDS`).

### A2. Fila e trava (processo `worker`)

`app/workers/runner.py:Worker.tick` → `WorkQueue.pump` (debounce vencido → stream) → `read` /
`reclaim` → `_run_job` → `_conversation`: trava Redis por conversa (`WorkQueue.lock`; ocupada →
reagenda em 2 s) + renovação (`_keep_lock`, D057) → `app/workers/processor.py:ConversationProcessor.process`.

### A3. Lote (`app/workers/processor.py`)

1. `_load`: mensagens de entrada sem `processed_at` e sem reserva viva; motivo para não responder
   (`SkipReason`: pausada, inativa, PARAR, corretor assumiu, canal desligado…).
2. `_claim`: **reserva atômica** (`processing_started_at`, D057). Quem não reserva sai com
   `skipped=duplicate` e log `mensagem_duplicada_ignorada`.
3. `_process_claimed`: `_opt_out` (PARAR/VOLTAR) → `_member_command` (corretor respondendo "1")
   → silenciado/skip (marca processada sem resposta) → `_transcribe` (áudio) →
   `handler.handle(batch)` = pipeline → marca processada.
   - `TurnSupersededError` (mensagem nova chegou no meio, D062) → `_release` + reagenda.
   - Qualquer outra exceção → `_release` e a fila tenta de novo.

### A4. Pipeline com banco (`app/workers/pipeline.py:ResponsePipeline.handle`)

1. `_load` → `build_turn_context`: tenant, estado (`conversation.state_json`), histórico curto,
   catálogo aprovado (`load_catalog`), aviso de privacidade, horário dos corretores, modalidades,
   perfil institucional.
2. `app/workers/engine.py:ConversationEngine.run` (abaixo, A5).
3. `_superseded` (D062): chegou mensagem nova do hóspede? → `TurnSupersededError`.
4. Modo sombra → `_record_shadow`; senão `app/workers/responder.py:send_reply`.
5. `_persist`: estado, extração, busca, passagem; `app/workers/handoffs.py:HandoffService.dispatch_new`.

### A5. Motor de uma volta (`app/workers/engine.py`, sem banco)

`run` → `_body`, nesta ordem:

1. Áudio não entendido e sem texto → `render.AUDIO_NOT_UNDERSTOOD`.
2. `/start` (Telegram): `app/domain/extraction.py:strip_start_command`; só `/start` → boas-vindas
   sem IA (D062).
3. Atalho sem IA para fotos/link: `photos_extraction` (mensagem curta, D062).
4. Senão `_extract`: LLM (`app/domain/prompts.py`, esquema JSON) → `parse_extraction` → **guardas
   determinísticas, nesta ordem** (todas em `app/domain/extraction.py`):
   1. `ground_intent` — comercial só com imóvel/captação (D058)
   2. `ground_institutional` — "institucional" com pedido de imóvel vira busca (D059)
   3. `ground_reference` — código escrito pelo cliente vale mais que a IA (D058)
   4. `ground_sort` — "mais barato/mais caro" só com palavra de preço (D055)
   5. `ground_required` — exigências só se citadas no texto (D054)
5. `_cite_from_catalog` — código fora da conversa, mas no catálogo do tenant, entra na janela (D060).
6. `app/domain/decision.py:decide` (A6).
7. `_act` → texto: fixo (`render`), resposta de atributo/regra/perfil, busca (`_search` temporada /
   `_search_listings` venda e locação) com cards Jinja + 2 frases da IA (`_phrases`, conferidas
   por `app/domain/validator.py:validate_phrase`; reprovou → frases fixas).
8. Passagem com imóvel citado do catálogo → card `render.render_brief` antes do texto.
9. `run` acrescenta a apresentação + aviso de privacidade na 1ª resposta e loga `turno_processado`.

### A6. Decisão (`app/domain/decision.py:decide`, puro)

Ordem: sem extração válida → `_failed_clarification` → `_decide_lateral` (fora do escopo,
comercial → corretor, institucional → resposta; **não mexem no estado**) → `merge_extraction`
(`app/domain/state.py`) → `_reference_not_found` (→ `unknown_reference`, estado intacto) →
`_decide_handoff` (visita, proposta, negociar, pagar, humano…) → modalidade não atendida →
`_decide_request` (garantia, atributo, busca, pergunta do que falta).

### A7. Envio (`app/workers/responder.py:send_reply`)

Contato do chat do site → só grava (o navegador busca em `app/api/webchat.py:list_messages`).
Contato do Telegram → `app/workers/channels.py:telegram_target` → Bot API
(`app/adapters/telegram.py`); telefone simulado → grava `simulated`; WhatsApp →
`app/workers/channel.py:channel_for` → gateway. Sempre grava a mensagem de saída e o `audit_log`
(regra 8 do `CLAUDE.md`). Erro definitivo do Telegram → `failed`; passageiro → exceção (fila repete).

## B. Passagem ao corretor

`ResponsePipeline._persist` cria `handoff` → `HandoffService.dispatch_new`: dentro do horário,
aviso por template WhatsApp ao corretor da vez (`app/workers/brokers.py`, só com consentimento);
fora, fila. Escalonamento a cada volta do `scheduler` (`HandoffService.escalate`). Corretor
assume pelo painel (`/painel/passagens/{id}/assumir`) ou respondendo "1".

## C. Planilha (catálogo)

`app/web/routes_data.py` (upload) → `app/importer/service.py` (lê com `app/importer/workbook.py`,
valida com `app/importer/validate.py` contra `app/importer/schema.py`) → versão (`data_snapshot`)
→ gestor aprova → `tenant.active_snapshot_id`. O motor só lê a versão aprovada.

## D. Tarefas periódicas (`app/scheduler/app.py:run_scheduler`)

Lista fixa de `Job`: escalonamento, qualidade do número, lembrete 9h, relatório semanal,
alertas, recuperação de mensagens paradas, calendários iCal, planilha Google, limpeza das demos,
retenção. Cada `Job` usa trava Redis para rodar uma vez só entre réplicas.

## E. Painel

Rotas em `app/web/routes_*.py` (lista completa em `MAPA-GERADO.md`). Dentro de uma imobiliária,
use `TenantCtx` (qualquer membro) ou `ManagerCtx` (gestor/suporte) de `app/web/context.py`; banco
por `ctx.db()` (já com RLS); todo POST chama `verify_csrf`; resposta com `render(...)` de
`app/web/common.py`; mudança de configuração grava `append_audit` (`settings_changed`).
