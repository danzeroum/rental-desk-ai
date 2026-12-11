# D098 (proposta) · App da imobiliária (Flutter) e API `/api/v1/app/*`

> **Registrada:** a decisão final está em `docs/DECISIONS.md` (D098), com as cinco decisões
> fechadas na implementação da Fase 0. Este arquivo fica como a proposta original.

- **Contexto:** gestores e corretores precisam atender passagens, agenda e datas fora do
  computador. O painel web (Jinja + HTMX) funciona no celular, mas não tem push, não mantém
  sessão com segurança no aparelho e a conversa fica limitada. O hóspede não muda: continua no
  WhatsApp/Telegram/chat do site pelos canais oficiais.
- **Escolha:**
  1. App **Flutter** único para Android, iOS/iPadOS e macOS, na pasta `mobile/`, só para a
     equipe da imobiliária (papéis `gestor` e `corretor`). Operador usa o painel web
     (`403 OPERATOR_NOT_ALLOWED`).
  2. **API JSON nova** em `/api/v1/app/*` dentro do mesmo FastAPI (sem microsserviço). Reusa
     os serviços de domínio do painel; nenhuma regra nova de negócio no app.
  3. **Login** igual ao do painel: senha → TOTP obrigatório (SPEC §5) → escolha da imobiliária.
     Sessão por **JWT de 15 min** + **refresh rotativo de 30 dias** (formato
     `<tenant_id>.<segredo>`, só o hash no banco, família revogada ao detectar reuso). Nova
     tabela `app_session` (com `tenant_id` e RLS) e `app_device` (token de push por aparelho).
  4. **RBAC** pela matriz de `docs/MOBILE_SPEC.md`, aplicada no servidor; o app só esconde o
     que o servidor já recusaria.
  5. **Imobiliária fora de serviço** (`lifecycle.OUT_OF_SERVICE`, D097): leitura liberada,
     toda escrita `403 TENANT_OUT_OF_SERVICE`. Em `onboarding`/`shadow` o app não envia ao
     cliente (`409 TENANT_NOT_ACTIVE`).
  6. **Inbox bidirecional:** assumir é atômico (`409 HANDOFF_ALREADY_ASSUMED` com o nome de quem
     assumiu); responder só quem assumiu ou gestor; texto livre no WhatsApp só dentro da janela
     de 24 h, fora dela só template aprovado (`422 WHATSAPP_WINDOW_EXPIRED`); envio idempotente
     por `client_id`; ficha de imóvel montada por template Jinja no servidor; toda resposta grava
     `audit_log` (regra 8).
  7. **Tempo real por SSE** (`/api/v1/app/stream`) com Redis pub/sub entre workers e Caddy com
     `flush_interval -1`. Eventos e push levam **só ids** (nada de nome, telefone ou texto).
  8. **Push** por FCM (Android) e APNs via FCM (iOS/macOS), atrás de uma interface `PushSender`
     com implementação falsa, como os outros adaptadores.
  9. **LGPD no aparelho:** access token só em memória, refresh no Keychain/Keystore, nenhuma
     conversa gravada em disco, logs mascarados, PIN opcional.
- **Alternativas descartadas:** PWA do painel (sem push confiável no iOS e sem armazenamento
  seguro); React Native (equipe e testes ficam em Dart/Flutter com um só código para Mac);
  WebSocket (SSE basta para eventos do servidor para o app e passa pelo Caddy sem configuração
  extra); sessão por cookie (ruim para app nativo e para revogar por aparelho); GraphQL
  (mais uma pilha sem ganho para ~35 rotas).
- **Consequências:** nova superfície de API para testar (unit + integração com RLS); duas
  tabelas e uma migração (0024); contas de loja e Firebase (passo humano); templates de WhatsApp
  para o hóspede precisam de aprovação na Meta.
