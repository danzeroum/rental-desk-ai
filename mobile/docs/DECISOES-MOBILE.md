# Decisões locais do app (DM)

Decisões do app que não mudam o produto. As de produto vão para `docs/DECISIONS.md` (D098).

## DM-001 · Servidor de demonstração em memória com as regras do contrato

- **Contexto:** a API `/api/v1/app/*` ainda não existe e o pedido foi não mexer no backend.
- **Escolha:** `DemoServer` (Dart, em memória) implementa o contrato inteiro com as mesmas
  regras; `DemoAppApi` passa pela mesma interface `AppApi` que o `HttpAppApi`. Sem
  `API_BASE_URL`, o app roda em demonstração; com ela, fala com o servidor real.
- **Alternativas:** mocks por tela (não testariam fluxos de verdade); servidor fake em Python
  (exigiria mexer no repositório e rede nos testes).

## DM-002 · Modelos escritos à mão em vez de Freezed

- **Contexto:** o plano sugeria Freezed + json_serializable.
- **Escolha:** classes imutáveis com `fromJson` à mão (`lib/data/models.dart`).
- **Por quê:** sem geração de código (build_runner) no CI e no dia a dia, menos dependências,
  formatos pequenos e estáveis; os testes do `HttpAppApi` cobrem o parse.
- **Alternativa:** Freezed, se os modelos crescerem muito.

## DM-003 · Riverpod 3 + GoRouter + Dio

- Riverpod para estado (sem geração de código), GoRouter com `StatefulShellRoute` para as
  cinco abas, Dio pelo interceptor de renovação única de token e pelo stream do SSE.

## DM-004 · Material do Flutter 3.50 (`material_ui`)

- O Flutter 3.50 trouxe o Material como pacote `material_ui`. As localizações vêm dele
  (`GlobalMaterialLocalizations`); não usar `flutter_localizations` junto (import ambíguo).

## DM-005 · SSE em vez de WebSocket

- Eventos só vão do servidor para o app; SSE passa pelo Caddy e reconecta simples. O app
  reconecta com espera crescente até 30 s.

## DM-006 · Mapa pelo bairro

- O catálogo não tem endereço. O botão "Mapa" usa "bairro, cidade" (vindo do servidor em
  `maps_query`) no Apple Maps (iPhone/Mac) ou Google Maps (resto), aberto fora do app.

## DM-007 · Avisos curtos

- Confirmações (SnackBar) duram 2 s para não cobrir o campo de mensagem; erros ficam 4 s.

## DM-008 · Depois do PIN, voltar para onde estava

- A rota do PIN guarda o caminho anterior (`/bloqueado?de=…`) e só aceita caminhos internos
  que não sejam telas de entrada.

## DM-009 · Painel da demonstração para qualquer pessoa, só no modo demonstração

- **Contexto:** os cenários de demonstração ficavam no fim de "Mais", só para o gestor. Para
  vender, é preciso trocar de pessoa (gestor ⇄ corretor) e disparar eventos ao vivo.
- **Escolha:** tela própria (`/mais/demo`), aberta a qualquer pessoa, mas só sem
  `API_BASE_URL`. A proteção tem três camadas:
  - em produção a rota nem é registrada;
  - a guarda (`resolveRedirect(..., demoMode:)`, falso por padrão) manda para "Mais";
  - a entrada não aparece no menu.
  - Os testes provam as três.
- **Alternativa:** manter só para o gestor. Recusada: a troca de pessoa existe justamente para
  mostrar a visão do corretor.

## DM-010 · Estado da ligação gerado pelo próprio cliente

- **Contexto:** a faixa "Tentar agora" precisa saber quando o SSE cai e volta, sem mudar o
  contrato (zero backend).
- **Escolha:**
  - O `HttpAppApi` emite eventos locais no mesmo stream: `conexao.aberta` ao receber a
    resposta e `conexao.caiu` antes de esperar a próxima tentativa.
  - O `DemoAppApi` emite `conexao.aberta` ao assinar.
  - O `RealtimeHub` consome esses eventos (não os repassa) e publica `conexao.retomada` quando
    a ligação volta, para as telas relerem.
  - "Tentar agora" reassina o stream, o que cancela a espera do laço.
- **Alternativa:** um `Stream<LinkStatus>` novo na interface `AppApi`. Mais código e duas
  fontes de verdade.

## DM-011 · Rascunho, filtros e dossiê só em memória

- Rascunho por conversa, busca e filtros das Passagens e o dossiê aberto/recolhido ficam em
  providers do Riverpod, nunca em disco (LGPD: rascunho é dado do cliente).
- O rascunho some ao sair da conta ou trocar de imobiliária.
- As respostas rápidas são fixas no app e não têm número, valor, data nem código (regra 1 do
  produto). Um teste confere isso.
