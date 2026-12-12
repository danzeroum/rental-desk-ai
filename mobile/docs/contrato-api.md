# Contrato da API do app — `/api/v1/app/*`

Fonte da verdade do lado do app: `lib/data/app_api.dart` (interface), `lib/data/http_app_api.dart`
(cliente HTTP) e `lib/data/models.dart` (formatos). O servidor em memória
`lib/data/demo/demo_server.dart` implementa as mesmas regras e é a referência executável.
Do lado do servidor (Fase 0, D098), as rotas ficam em `app/api/app/`. Este documento é o contrato
e é **testado**: `tests/integration/test_app_contrato.py` lê as tabelas de rotas, a tabela de
códigos de erro e os formatos abaixo e confere tudo contra a API real (rotas a mais ou a menos,
código com outro HTTP, campo faltando ou sobrando quebram o teste). Mudou aqui, mude lá.

## Convenções

- JSON em `snake_case`. Datas e horas em ISO 8601 com fuso (`2026-12-11T15:00:00Z`); datas
  civis como `AAAA-MM-DD`. Dinheiro em **centavos** (`int`). Fuso de exibição `America/Sao_Paulo`.
- Intervalos de datas: **entrada inclusiva, saída exclusiva** (`end_date` é o dia do check-out).
- Autenticação: `Authorization: Bearer <access_token>` (JWT, 15 min). Rotas de `/auth/*`
  marcadas "pública" não levam o cabeçalho.
- Todo acesso passa por RLS com `SET app.tenant_id` do token; papel de banco **sem** BYPASSRLS.
- Erros sempre no envelope:

```json
{"error": {"code": "HANDOFF_ALREADY_ASSUMED", "message": "Juliana Lima assumiu esta passagem antes."}}
```

`message` é em português, pronta para mostrar. O app trata pelo `code`.

## Códigos de erro

| HTTP | code | Quando |
|---|---|---|
| 401 | `INVALID_CREDENTIALS` | e-mail ou senha errados |
| 423 | `ACCOUNT_LOCKED` | 5 erros seguidos de senha |
| 403 | `OPERATOR_NOT_ALLOWED` | operador tentando entrar no app |
| 403 | `NO_TENANT` | conta sem imobiliária |
| 401 | `INVALID_TOTP` | código do autenticador errado |
| 401 | `MFA_EXPIRED` | passaram 5 min entre senha e código |
| 401 | `REFRESH_INVALID` | refresh vencido ou desconhecido |
| 401 | `REFRESH_REUSED` | refresh antigo reutilizado → família revogada; sem outra sessão ativa da pessoa na imobiliária, os aparelhos de push dela ali são apagados (D103) |
| 401 | `SESSION_REVOKED` | gestor encerrou as sessões / pessoa removida |
| 401 | `UNAUTHENTICATED` | sem token ou token vencido (o app renova uma vez e repete) |
| 403 | `FORBIDDEN` | papel sem acesso (corretor em rota de gestor, conversa de outro) |
| 404 | `NOT_FOUND` | recurso não existe **nesta** imobiliária |
| 403 | `TENANT_OUT_OF_SERVICE` | escrita em imobiliária `suspended` ou `archived` (D097) |
| 409 | `TENANT_NOT_ACTIVE` | envio ao cliente em imobiliária em `onboarding` ou `shadow` |
| 409 | `HANDOFF_ALREADY_ASSUMED` | outra pessoa assumiu antes (mensagem traz o nome) |
| 409 | `HANDOFF_NOT_ASSUMED` | responder/desfecho sem ter assumido |
| 422 | `WHATSAPP_WINDOW_EXPIRED` | texto livre ou imagem no WhatsApp após 24 h da última mensagem do cliente |
| 413 | `MEDIA_TOO_LARGE` | imagem com mais de 5 MB (D101) |
| 415 | `MEDIA_UNSUPPORTED_TYPE` | arquivo que não é JPEG, PNG ou WebP pelos *magic bytes*, ou imagem corrompida (D101) |
| 410 | `MEDIA_PURGED` | imagem já removida pela política de retenção (`MEDIA_RETENTION_DAYS`, D101) |
| — | (`delivery_status: failed`) | o canal recusou a entrega: a mensagem fica gravada com `delivery_error` e o app mostra na bolha |
| 422 | `VALIDATION_ERROR` | entrada inválida |
| 409 | `CONFLICT` | estado não permite (passagem encerrada, datas já ocupadas, cliente pediu PARAR) |
| 429 | `RATE_LIMITED` | pedidos demais da mesma sessão: rajada de `APP_API_RATE_BURST` (20) e depois `APP_API_RATE_PER_MINUTE` (120) por minuto; cabeçalho `Retry-After` em segundos. O app mostra a mensagem e não repete sozinho |

## Autenticação

| Método e rota | Corpo | Resposta |
|---|---|---|
| `POST /auth/login` (pública) | `{email, password}` | `{mfa_token}` |
| `POST /auth/totp` (pública) | `{mfa_token, code}` | `TokenPair` **ou** `{tenant_choice_required: true, choice_token, tenants: [{id, name, role}]}` |
| `POST /auth/escolher` (pública) | `{choice_token, tenant_id}` | `TokenPair` |
| `POST /auth/refresh` (pública) | `{refresh_token}` | `TokenPair` (refresh **rotaciona**; o antigo deixa de valer) |
| `POST /auth/logout` | `{refresh_token}` (opcional; vale quando o access já venceu) | `204` (revoga a família; se era a última sessão ativa da pessoa na imobiliária, apaga os aparelhos de push que sobraram dela ali, D103) |
| `GET /auth/me` | — | `Me` |
| `POST /devices` | `{platform: android\|ios\|macos, token}` | `204`; depois de uma revogação, o próximo login registra de novo sem bloqueio |
| `DELETE /devices` | `{token}` (no corpo: não aparece em log de acesso) | `204` |
| `DELETE /devices/{token}` | — (forma antiga, mantida para apps já instalados) | `204` |

`TokenPair = {access_token, refresh_token, expires_in, session: Me}`.
Formato do refresh: `<tenant_id>.<segredo aleatório de 32 bytes>`; o banco guarda só o hash
do segredo, com `family_id`, `expires_at` (30 dias) e `revoked_at`.

`Me = {user: {id, name, email}, tenant: {id, name, status, read_only, assistant_paused,
channel_alert}, role: gestor|corretor, duty_status: online|pausa}`.

## Passagens e conversa

| Método e rota | Quem | Notas |
|---|---|---|
| `GET /passagens?filtro=abertas\|sem_desfecho\|todas&cursor=` | todos | corretor vê abertas + as dele. Resposta `{items: [Handoff], counts: {abertas, sem_desfecho, todas}, next_cursor}` |
| `POST /passagens/{id}/assumir` | todos | atômico (`UPDATE … WHERE status='open'`); silencia o assistente por `human_takeover_minutes`; `audit_log` (`via=app`); evento. Quem perde a corrida recebe `409 HANDOFF_ALREADY_ASSUMED` com o nome |
| `POST /passagens/{id}/reatribuir` `{user_id}` | gestor | |
| `POST /passagens/{id}/desfecho` `{outcome: won\|lost\|pending, notes}` | quem assumiu ou gestor | won/lost encerram |
| `GET /conversas/{id}` | gestor ou quem pode ver | `ConversationDetail` com `whatsapp_window`, `can_reply`, `reply_block_reason`, `guest_contact` só se `can_contact` |
| `GET /conversas/{id}/mensagens?before_id=` | idem | `{items: [ChatMessage], has_more}` (50 por página, ordem cronológica) |
| `POST /conversas/{id}/mensagens` `{text, client_id}` | quem assumiu ou gestor | idempotente por `client_id` (UUID do app: repetir devolve a mesma mensagem, sem reenviar); máx. 4096 caracteres; `audit_log`; cliente que pediu PARAR → `409 CONFLICT` |
| `POST /conversas/{id}/mensagens` `{template}` | idem | template aprovado; funciona com a janela fechada |
| `POST /conversas/{id}/mensagens/imagem` (multipart: `file`, `client_id`, `caption?`) | quem assumiu ou gestor | D101: JPEG/PNG/WebP até 5 MB, conferido pelos *magic bytes*; EXIF/GPS/câmera removidos no servidor antes de gravar e enviar; mesma regra do texto (janela de 24 h, PARAR, `client_id` idempotente, `audit_log`); `413`/`415` no envelope. Devolve `ChatMessage` com `kind: image` |
| `GET /midias/{id}` | quem pode ver a conversa | D101: os bytes da imagem (Bearer + RLS + papel), com `Cache-Control: private, no-store`. Nunca há URL pública. Expurgada: `410 MEDIA_PURGED`. O app guarda só em memória |
| `GET /conversas/{id}/templates` | idem | `[{name, label, preview}]` só os aprovados para o canal |
| `POST /conversas/{id}/fichas` `{property_code}` | idem | ficha montada por **template Jinja no servidor**, com o aviso de confirmação; vai ao cliente como texto (`kind: text`) e segue a janela de 24 h |
| `POST /conversas/{id}/devolver-ia` | quem assumiu ou gestor | zera `muted_until` |

`Handoff`: `id, conversation_id, status (open|assumed|closed), reason_label, summary, channel,
created_at, guest_name, guest_contact?, assumed_by? {id, name}, assumed_by_me, assumed_at?,
outcome?, notes?, opted_out, unread_count, option? {code, title, estimate_label}, visit_id?,
can_set_outcome, can_reply, simulated`.

`ChatMessage`: `id, sender_type (lead|assistant|agent|system), text, created_at, kind
(text|template|image|media), image? {id, mime_type, size_bytes, url, expired},
image_status? (received|pending|not_received), sender_name?,
delivery_status? (pending|sent|delivered|read|failed|simulated), delivery_error?,
via_business_app`.

`image` (D101) só vem em `kind: image`; `text` é a legenda (pode ser vazia). `url` é o caminho
de `GET /midias/{id}` (relativo à base da API, sempre com o Bearer). `expired: true` = removida
pela retenção: o app mostra "Imagem removida pela política de retenção" e não busca os bytes.

D102, imagem **do cliente** (WhatsApp ou Telegram): o servidor baixa pela API oficial, tira
EXIF/GPS e guarda com a mesma retenção; ela chega como `kind: image` igual à da equipe.
`image_status` (só em `kind: image`): `received` (há `image`), `pending` (o worker ainda está
baixando; chega `mensagem.nova` de novo quando termina) ou `not_received` (arquivo inválido,
acima de 5 MB ou indisponível no canal; não há `image`). `kind: media` = vídeo, documento,
figurinha ou localização: o sistema não baixa nem mostra, e o app exibe só o aviso. A
referência da mídia no canal nunca sai do servidor.

`ConversationDetail`: `id, channel, status, guest_name, whatsapp_window, handoff?, muted_until?,
guest_contact?, opted_out, can_reply, reply_block_reason?`.

`whatsapp_window`: `{applies, can_send_freeform, expires_at?}` — só se aplica ao WhatsApp;
`expires_at` = última mensagem do cliente + 24 h.

## Agenda

| Método e rota | Notas |
|---|---|
| `GET /visitas?periodo=hoje\|semana&escopo=minhas\|todas` | corretor sempre `minhas`; dia civil de São Paulo |
| `POST /visitas/{id}/confirmar` | `hold` → `confirmed`; evento `visita.atualizada` |
| `POST /visitas/{id}/recusar` | cancela o pré-agendamento e pede outro horário ao cliente (template) |

`Visit`: `id, starts_at, ends_at, status (hold|confirmed|cancelled|expired), broker {id, name},
property_code, property_title, neighborhood, address?, postal_code?, maps_query,
hold_expires_at?, conversation_id?, handoff_id?, guest_name?, can_act`.

`maps_query` (D101): `"{endereço}, {bairro}, {CEP}"` quando a planilha tem a coluna opcional
`endereco`; senão `"{título}, {bairro}"`, como antes. `address`/`postal_code` são só da equipe:
ficha e respostas ao cliente seguem com o bairro.

## Catálogo e datas

| Método e rota | Quem | Notas |
|---|---|---|
| `GET /imoveis?q=&bairro=&quartos_min=&valor_max_centavos=` | todos | busca sem acento; `{items, neighborhoods}`; cada item traz `address?` e `postal_code?` (D101, só para a equipe) |
| `GET /imoveis/{code}` | todos | `PropertyDetail` com `ficha_lines` (texto da ficha já renderizado) |
| `GET /imoveis/{code}/disponibilidade?mes=AAAA-MM` | todos | `{code, month, days: [{date: "AAAA-MM-DD", status: "free"\|"blocked"}], blocks, stale, updated_at, can_block}` (um item por dia do mês, em ordem); `stale` = datas não conferidas há mais de 24 h |
| `POST /imoveis/{code}/bloqueios` `{start_date, end_date, note}` | gestor | fim exclusivo; `409` se sobrepõe; `422` se fim ≤ início |
| `DELETE /bloqueios/{id}` | gestor | só bloqueios feitos no painel/app (`can_remove`); planilha e iCal não |
| `POST /datas/confirmar` | gestor | marca as datas como conferidas agora |

## Gestão

| Método e rota | Quem | Notas |
|---|---|---|
| `GET /resultados?periodo=hoje\|7d\|30d` | todos | gestor: `scope: tenant` com `team`; corretor: `scope: me` |
| `GET /equipe` | gestor | `[TeamMember]` |
| `POST /equipe` `{name, email, role}` | gestor | convite pendente; e-mail pelo `Mailer` |
| `DELETE /equipe/{user_id}` | gestor | revoga sessões e apaga os aparelhos de push da pessoa nesta imobiliária |
| `POST /equipe/{user_id}/sessoes/revogar` | gestor | revoga as sessões e **apaga os aparelhos de push** da pessoa nesta imobiliária (D103; as de outra imobiliária ficam); evento `sessao.revogada` para a pessoa. Mesma regra do botão "Encerrar sessões do app" do painel |
| `PUT /equipe/{user_id}/plantao` `{status}` | gestor | |
| `PUT /me/plantao` `{status}` | todos | devolve `Me` |
| `GET /configuracoes` | gestor | `{assistant_paused, assistant_name, broker_hours, human_takeover_minutes, channels}` |
| `POST /assistente/pausa` `{paused}` | gestor | efeito imediato; `audit_log` |
| `PUT /configuracoes/horario` `{broker_hours}` | gestor | `{"0": [["09:00","18:00"]], …}` (0 = segunda); `HH:MM`, fim depois do início |

Toda rota de escrita: `403 TENANT_OUT_OF_SERVICE` se a imobiliária estiver suspensa/arquivada.

## Tempo real — `GET /stream` (SSE)

`Accept: text/event-stream`, com Bearer. Comentário `: ping` a cada 20 s. O app reconecta com
espera crescente (1, 2, 4 … 30 s). Eventos (`event:` + `data:` JSON só com ids):

| event | data | Para quem |
|---|---|---|
| `passagem.criada` | `{handoff_id, conversation_id}` | toda a equipe da imobiliária |
| `passagem.atualizada` | `{handoff_id, conversation_id, status}` | equipe (corretor só se a vê) |
| `mensagem.nova` | `{conversation_id, message_id, from: lead\|agent\|assistant}` | quem vê a conversa |
| `visita.atualizada` | `{visit_id}` | dono da visita e gestores |
| `tenant.status_alterado` | `{status}` | todos da imobiliária |
| `sessao.revogada` | `{}` | só a pessoa |

Nenhum evento leva nome, telefone ou texto do cliente: o app busca pela API com o token.
Com vários workers, publicar via Redis pub/sub (`app:events:<tenant_id>`). No Caddy:
`reverse_proxy` com `flush_interval -1` nessa rota.

## Push

Conteúdo mínimo, igual ao do SSE: título e corpo genéricos fixos e `data` só com `type` e ids
(UUID). O servidor recusa montar um push com qualquer outra chave.

| `type` | `data` | Quem recebe |
|---|---|---|
| `passagem.criada` | `{type, handoff_id, conversation_id}` | toda a equipe **no plantão** (`online`) |
| `mensagem.nova` (só do cliente) | `{type, conversation_id}` | quem assumiu (mesmo em pausa) e gestores no plantão |
| `visita.atualizada` (só ao ficar confirmada) | `{type, visit_id}` | dono da visita (mesmo em pausa) e gestores no plantão, menos quem confirmou |

Token que o FCM recusa (`UNREGISTERED`, `SENDER_ID_MISMATCH` ou `INVALID_ARGUMENT` no campo do
token) apaga o aparelho no servidor; o app registra de novo no próximo login ou quando o FCM
trocar o token (`onTokenRefresh`). Ver `push-notificacoes.md`.
