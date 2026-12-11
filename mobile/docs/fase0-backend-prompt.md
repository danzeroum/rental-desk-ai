# Prompt da Fase 0 — API do app no backend

Cole este texto numa sessão nova de agente, no repositório `rental-desk-ai`, num branch próprio.

---

Leia `CLAUDE.md`, `AGENTS.md`, `docs/SPEC.md` e, nesta ordem, `mobile/docs/D098-proposta.md`,
`mobile/docs/contrato-api.md` e `mobile/docs/MOBILE_SPEC.md`. O app Flutter em `mobile/` já
está pronto e usa exatamente esse contrato; `mobile/lib/data/demo/demo_server.dart` é a
referência executável das regras (e `mobile/test/unit/demo_server_rules_test.dart` lista os
casos). Sua tarefa é implementar a API `/api/v1/app/*` no FastAPI **sem mudar o comportamento
do painel**.

Marco único, em passos (testes primeiro em cada passo):

1. **ADR:** registre a D098 em `docs/DECISIONS.md` a partir da proposta.
2. **Migração 0024** (`migrations/versions/20261212_0024_app_sessions.py`, reversível):
   `app_session(id, tenant_id, user_id, family_id, secret_hash, expires_at, revoked_at,
   replaced_by, created_at, user_agent)` e `app_device(id, tenant_id, user_id, platform,
   token_hash, token_cipher, created_at, last_seen_at)`, ambas com RLS igual às outras tabelas
   de negócio; `tenant_member.duty_status` (`online`|`pausa`, padrão `online`).
3. **Autenticação** (`app/api/app/auth.py`): login reaproveitando a verificação de senha e
   bloqueio do painel; `mfa_token` e `choice_token` assinados com validade de 5 min; TOTP pelo
   mesmo verificador; JWT de 15 min (segredo e emissor por env, `.env.example` atualizado);
   refresh `<tenant_id>.<segredo>` com rotação e revogação da família no reuso. Operador → 403.
   Nunca use papel de banco com BYPASSRLS: o prefixo do refresh define o `SET app.tenant_id`.
4. **Dependência de requisição** que valida o JWT, abre a sessão com RLS do tenant, carrega
   membro/papel e bloqueia escrita em `OUT_OF_SERVICE` (`403 TENANT_OUT_OF_SERVICE`).
   Envelope de erro `{"error": {"code", "message"}}` com os códigos do contrato.
5. **Rotas** de passagens, conversa, agenda, catálogo, datas, resultados, equipe, plantão,
   configurações — chamando os mesmos serviços de domínio do painel. Fichas por template Jinja
   (nada de LLM). Toda resposta ao cliente grava `audit_log`. `client_id` idempotente
   (chave única por tenant). Contato do cliente só com `can_contact` (D071).
6. **SSE** `/api/v1/app/stream` com Redis pub/sub (`app:events:<tenant_id>`), ping a cada
   20 s, filtro por papel; publicar os eventos nos pontos onde o painel já muda o estado
   (passagem criada/assumida/encerrada, mensagem nova, visita, status do tenant, sessões
   revogadas). Ajuste o `deploy/Caddyfile` com `flush_interval -1` nessa rota.
7. **Push:** interface `PushSender` + `FakePushSender` em `app/adapters/push.py` (como
   `mailer.py`). Provedor por env (`PUSH_PROVIDER`, `FCM_PROJECT_ID`, credencial por arquivo
   montado). Payload só com ids. Só para membros `online`.
8. **Testes:** unidade (tokens, RBAC, janela de 24 h), integração com Postgres e RLS
   (isolamento entre dois tenants em **todas** as rotas, operador recusado, suspensa somente
   leitura, assumir concorrente com duas sessões), e um teste de contrato que lê os exemplos de
   `mobile/docs/contrato-api.md`.
9. `make lint test` verde, `docs/PROGRESS.md` atualizado, PR com o que foi feito, como testar
   (`flutter run --dart-define=API_BASE_URL=http://localhost:8000` em `mobile/`) e o que ficou
   de fora.

Perguntas abertas que você **não** deve decidir sozinho (escreva `INCOMPLETE_PLAN:` se
precisar): envio em sombra, conversa após PARAR, efeito do plantão na escala de visitas,
tempo máximo de sessão. A opção conservadora atual está em `mobile/docs/ANALISE-DO-PROMPT.md`.
