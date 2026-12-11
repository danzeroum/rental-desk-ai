# Análise do plano do app móvel e do que foi entregue

Data: 11/12/2026 · Escopo pedido: **só coisas novas em Flutter, numa pasta nova**, sem mudar
nada que já existe no repositório, com testes de todas as funções da equipe da imobiliária.

## 1. Resumo

| Item do plano | Situação | Onde |
|---|---|---|
| Fase 0 — API `/api/v1/app/*` no backend (FastAPI) | **Implementada depois** (D098, `app/api/app/`), com contrato testado e smoke ponta a ponta. | `docs/contrato-api.md`, `docs/D098-proposta.md`, `docs/fase0-backend-prompt.md` |
| Fase 1 — base Flutter, tema Farol, navegação adaptativa, login | Feito | `lib/core`, `lib/app`, `lib/features/auth` |
| Fase 2 — Passagens, conversa, tempo real, push com deep link | Feito (push com interface + falso; FCM depende de contas) | `lib/features/inbox`, `lib/core/push.dart`, `docs/push-notificacoes.md` |
| Fase 3 — Agenda, catálogo rápido, enviar ficha, calendário e bloqueios | Feito | `lib/features/agenda`, `lib/features/catalogo` |
| Fase 4 — Resultados, equipe/plantão, assistente/horário, canais | Feito | `lib/features/gestao` |
| Fase 5 — LGPD, PIN, CI/CD, piloto | PIN, máscara de PII, nada de conversa em disco, CI pronto; assinatura/lojas dependem de contas | `docs/distribuicao.md`, `.github/workflows/mobile.yml` |
| Testes | 197 testes (unidade + telas), sem rede | `test/` |

Como o backend ainda não tem a API, o app tem **dois clientes** para o mesmo contrato
(`AppApi`): `HttpAppApi` (servidor real) e `DemoAppApi` sobre um **servidor em memória**
(`DemoServer`) que aplica as mesmas regras (RBAC, janela de 24 h, conflito ao assumir, somente
leitura fora de serviço, rotação de refresh etc.). É o que deixa o app completo e testável hoje.
O `DemoServer` também serve de **especificação executável** para a Fase 0.

## 2. Ajustes ao plano (o repositório manda)

O plano colado foi escrito sem olhar todos os detalhes do repositório. Estes pontos foram
corrigidos no app e na ADR proposta:

1. **Papéis:** o banco usa `gestor` e `corretor` (`MemberRole`), não `tenant_admin`/`agent`.
   O app usa os mesmos nomes.
2. **Login em três passos:** o SPEC (§5) exige TOTP para todos. O login é senha → código do
   autenticador → escolha da imobiliária (a mesma pessoa pode estar em mais de uma, como em
   `/painel/escolher`). O plano previa só e-mail e senha.
3. **Operador do suporte não entra no app** (`OPERATOR_NOT_ALLOWED`): ele usa o painel web,
   que tem a trava de operador e a tela Saúde.
4. **OUT_OF_SERVICE (D097):** `suspended` e `archived` deixam tudo somente leitura, inclusive
   no app, com faixa vermelha. Toda escrita devolve `403 TENANT_OUT_OF_SERVICE`.
5. **Imobiliária em implantação ou sombra:** o assistente não atende de verdade, então o app
   **não envia** mensagens (`409 TENANT_NOT_ACTIVE`). Pergunta aberta abaixo.
6. **Desfecho:** `won` e `lost` encerram a passagem; `pending` mantém com quem assumiu
   (mesma regra do painel). "Sem desfecho" = assumidas ainda sem nenhum desfecho.
7. **Contato do cliente** só para o gestor ou para quem assumiu (regra `can_contact`, D071).
8. **Silêncio do assistente ao assumir** usa `human_takeover_minutes` (D087, padrão 1440).
9. **Cards e fichas por template no servidor** (regra 2 do CLAUDE.md): o app só manda o código
   do imóvel; valores e o aviso "sujeito à confirmação do corretor" vêm do servidor.
10. **Mapa sem endereço:** o catálogo não tem coluna de endereço; o mapa abre pelo bairro e
    cidade. Endereço exato fica para quando a planilha tiver a coluna.
11. **SSE atrás do Caddy** (não nginx): `flush_interval -1` na rota `/api/v1/app/stream`, e
    publicação dos eventos via Redis pub/sub para funcionar com vários workers.
12. **Refresh token sem BYPASSRLS** (regra 3): o token leva um prefixo com o tenant
    (`<tenant_id>.<segredo>`) para a busca já entrar com o `SET app.tenant_id` certo; no banco,
    só o hash do segredo.
13. **Push sem dados pessoais:** o payload leva só ids (`conversation_id`, tipo do evento) e um
    texto genérico ("Nova passagem para a equipe."). Nome e mensagem do cliente nunca passam pelo
    Firebase/Apple.
14. **Envio de imagem pelo app:** adiado (retenção e LGPD de mídia ainda não estão no SPEC).
15. **Mensagem enviada pelo app do WhatsApp Business** (coexistência) aparece identificada
    na conversa ("pelo app do WhatsApp"), como no painel.
16. **Toda resposta enviada grava `audit_log`** (regra 8): o contrato exige isso também nas
    rotas do app (mensagem, template, ficha, assumir, desfecho, devolver para a IA).
17. **Template para o hóspede:** os templates em `docs/whatsapp-templates.md` são só alertas
    internos. Os de "retomar atendimento" e "lembrar visita" precisam ser **cadastrados e
    aprovados na Meta** por alguém da equipe (passo humano).

## 3. Perguntas abertas (INCOMPLETE_PLAN)

Seguindo o CLAUDE.md, estas regras de negócio não foram inventadas no backend; no app/demo
ficou a opção mais conservadora, fácil de trocar:

- `INCOMPLETE_PLAN:` imobiliária em **sombra** pode responder clientes pelo app? (Hoje: não,
  `409 TENANT_NOT_ACTIVE` com orientação para usar o app do WhatsApp Business.)
- `INCOMPLETE_PLAN:` cliente que escreveu **PARAR** (opt-out): o corretor pode continuar a
  conversa em andamento? (Hoje: pode, com aviso amarelo. Mensagem ativa nova continua
  proibida, regra do CLAUDE.md.)
- `INCOMPLETE_PLAN:` **plantão** (disponível/pausa) é conceito novo. Pausa só tira dos avisos
  de passagem ou também da escala de visitas? (Hoje: só dos avisos.)
- `INCOMPLETE_PLAN:` por quanto tempo o app pode ficar logado sem uso? (Hoje: refresh de 30
  dias, access de 15 min, PIN opcional.)

## 4. O que depende de pessoas

- Contas: Apple Developer, Google Play Console, Firebase (FCM + APNs).
- Assinatura: keystore Android, certificados iOS/macOS (segredos no GitHub, nunca no código).
- Cadastro e aprovação dos templates de WhatsApp voltados ao hóspede.
- Política de privacidade publicada (link usado no app: `https://buildtovalue.com.br/privacidade`)
  e texto das lojas (dados coletados: e-mail da conta e token de push).
- ~~Implementar a Fase 0 no backend~~ (feito, D098). Rodar o piloto com uma imobiliária.

## 5. Como o app protege dados (resumo)

- Access token só na memória; refresh token no Keychain/Keystore (`flutter_secure_storage`).
- Conversas, telefones e nomes **não são gravados no aparelho**; o app busca do servidor.
- Logs do app passam por `scrubPii` (CPF, cartão, e-mail, chave Pix, telefone, Bearer).
- PIN guardado só como hash com sal; 5 erros encerram a sessão e apagam o PIN.
- Encerrar sessões (gestor) derruba o app da pessoa na hora (`sessao.revogada`).
- Reuso de refresh token antigo revoga a família inteira (sinal de roubo).
