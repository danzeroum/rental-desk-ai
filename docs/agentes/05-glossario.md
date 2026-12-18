# 05 · Glossário: palavra do produto ↔ nome no código

Use sempre o termo da coluna "No código" ao procurar (`grep`). Docs e textos ao cliente são em
português; identificadores são em inglês.

## Pessoas e papéis

| No produto | No código | Observação |
|---|---|---|
| imobiliária | `tenant` (`app/models/tenant.py:Tenant`) | tudo de negócio tem `tenant_id` |
| hóspede / cliente | `contact` (`Contact`) | WhatsApp: `phone_e164`; Telegram: `channel` + `external_user_id`; chat do site: `external_user_id` = hash da sessão |
| gestor / corretor | `tenant_member.role` = `gestor` / `corretor` | `MemberRole` em `app/models/enums.py` |
| operador / suporte | `app_user.is_operator` | entra na conta da imobiliária pela área `/operador`; papel na sessão `operador` |

## Conversa

| No produto | No código | Onde |
|---|---|---|
| conversa | `conversation` (`state_json` = `ConversationState`) | `app/models/conversation.py`, `app/domain/state.py` |
| lote | `InboundBatch` (mensagens juntadas pelo debounce) | `app/workers/processor.py` |
| volta / turno | uma execução de `ConversationEngine.run` | `app/workers/engine.py` |
| pedido (o que o cliente quer) | `Slots` (datas, pessoas, valor, bairro, modalidade, tipo…) | `app/domain/state.py` |
| lista vigente | `last_offered` (posições 1..3) | idem |
| janela de recentes | `presented_listings` (até 6 códigos) | idem |
| imóvel em foco ("esse aí") | `active_listing_code` | idem |
| extração | `Extraction` (`intent`, `slots_update`, `refers_to`, `attribute_asked`) | `app/domain/extraction.py` |
| decisão | `Decision` (`Action`, `HandoffReason`) | `app/domain/decision.py` |
| passagem ao corretor | `handoff` | `app/models/conversation.py`, `app/workers/handoffs.py` |
| aviso de privacidade | `privacy_notice` + `render.intro` | 1ª resposta de toda conversa |
| reserva da mensagem | `message.processing_started_at` (D057) | `app/workers/processor.py:_claim` |
| trava da conversa | `WorkQueue.lock` (Redis) | `app/workers/queue.py` |

## Catálogo

| No produto | No código |
|---|---|
| planilha modelo | `app/importer/schema.py` (abas, colunas) |
| versão aprovada | `data_snapshot` + `tenant.active_snapshot_id` |
| catálogo (para o motor) | `Catalog` (`app/workers/engine.py`) com `PropertyData`, `RateData`, `BlockData` (`app/domain/catalog.py`) |
| modalidade | `Modality`: `temporada`, `locacao_anual`, `venda` (`app/domain/modality.py`) |
| link de fotos | `photos_url` (coluna `link_fotos` da planilha) |
| aba Regras | `Catalog.rules` |
| perfil institucional | `tenant.institutional_profile` (D058) |

## Valores fechados (use exatamente estes)

- `IntentKind` (`app/domain/extraction.py`): `search`, `ask_attribute`, `choose`, `visit`,
  `proposal`, `guarantee`, `commercial_inquiry`, `info`, `negotiate`, `complaint`, `payment`,
  `cancel`, `human`, `smalltalk`, `out_of_scope`, `other_language`.
- `Action` (`app/domain/decision.py`): `ask`, `search`, `answer_attribute`, `ask_reference`,
  `acknowledge`, `handoff`, `unsupported_modality`, `answer_rule`, `out_of_scope`,
  `answer_info`, `unknown_reference`.
- `HandoffReason`: `negotiate`, `complaint`, `payment`, `cancel`, `human`, `choose`, `visit`,
  `proposal`, `guarantee`, `commercial_inquiry`, `out_of_scope`, `other_language`,
  `clarification_attempts`, `llm_unavailable`.
- `TenantStatus` (`app/models/enums.py`): `onboarding`, `shadow` (modo sombra: grava, não
  envia), `active`, `suspended`.
- `SkipReason` (`app/workers/processor.py`): por que um lote não teve resposta.
- Canais (`tenant_channel.channel`, `contact.channel`): `whatsapp`, `telegram`, `web`.

## Demonstrações (três coisas diferentes)

| Nome | Rota | Código | Quem usa |
|---|---|---|---|
| Simulador do painel | `/painel/simulador` | `app/workers/simulator.py` | gestor na implantação |
| Demonstração ao Vivo | `/operador/simulador` | `app/workers/live_simulator.py`, `app/domain/simulation.py` | operador mostrando o produto |
| Test-drive por link | `/operador/demo` (criar e revogar), `/demo/...` (visitante) | `app/workers/test_drive.py`, `app/domain/test_drive.py` | imobiliária real experimentando o assistente pelo celular (D106) |
| Resumo executivo do test-drive | `/operador/demo/<id>/resumo` (e `.json`) | `app/domain/demo_summary.py`, `app/workers/demo_summary.py` | números do link, ao vivo ou congelados no expurgo; sem dado pessoal (D119) |
| Dossiê LGPD | `/painel/dossie-lgpd`, `/operador/imobiliarias/<id>/dossie-lgpd` (e `.json`) | `app/domain/lgpd_dossier.py`, `app/workers/lgpd_dossier.py` | relatório técnico-operacional A4 + JSON com `dossier_sha256`; sem dado pessoal (D120) |
| provision-demo | `make provision-demo` / `python -m app.cli provision-demo` | `app/provisioning.py` | imobiliária em implantação pronta para demo em um comando (D119) |

## Siglas

- **RFnn**: requisito funcional do `docs/SPEC.md`. **Dnnn**: decisão em `docs/DECISIONS.md`.
- **RLS**: Row Level Security do Postgres; contexto `app.current_tenant_id`, função
  `app_current_tenant()`; papel da aplicação sem BYPASSRLS.
- **Golden / conjunto de ouro**: conversas de referência em `tests/golden/cases/`.
