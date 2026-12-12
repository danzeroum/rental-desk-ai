# Assistente Certo — app da imobiliária (Flutter)

App para **Android, iPhone/iPad e Mac** usado pela equipe da imobiliária: **gestor** e
**corretor**. O hóspede continua no WhatsApp/Telegram/chat do site; o suporte (operador)
continua no painel web.

> O backend já tem a API do app (`/api/v1/app/*`, Fase 0, D098 em `docs/DECISIONS.md`). Sem
> `API_BASE_URL`, o app roda em **modo demonstração**, com um servidor em memória que segue as
> mesmas regras do contrato (`docs/contrato-api.md`, testado contra a API real).

## O que o app faz

| Área | Gestor | Corretor |
|---|---|---|
| Entrar (senha → código do autenticador → imobiliária) | ✔ | ✔ |
| Passagens: Abertas / Sem desfecho / Todas, contadores em tempo real | todas | abertas + as dele |
| Assumir (com aviso "Fulano assumiu antes") | ✔ | ✔ |
| Conversa: histórico com a IA, responder, janela de 24 h do WhatsApp, template aprovado | ✔ | as dele |
| Enviar ficha de imóvel (montada pelo servidor, com aviso de confirmação) | ✔ | ✔ |
| Desfecho (Fechou / Perdeu / Pendente), devolver para a IA | ✔ | as dele |
| Reatribuir conversa | ✔ | — |
| Agenda de visitas: confirmar, pedir outro horário, mapa, ir para a conversa | todas | as dele |
| Catálogo rápido, ficha, calendário de datas | ✔ | ✔ |
| Bloquear/desbloquear datas, marcar "datas conferidas" | ✔ | — |
| Resultados | imobiliária + ranking | os próprios |
| Equipe e plantão: convidar, pausa, encerrar sessões, remover | ✔ | — |
| Assistente: pausar/religar, horário dos corretores | ✔ | — |
| Canais (saúde) | ✔ | — |
| Minha disponibilidade (plantão) | ✔ | ✔ |
| PIN ao reabrir (1 min fora do app, 5 erros encerram a sessão) | ✔ | ✔ |
| Imobiliária suspensa/arquivada: tudo somente leitura, com faixa | ✔ | ✔ |
| Busca local, filtros por canal e "Só minhas", SLA por cor | ✔ | ✔ |
| Respostas rápidas (botão ou `/`), rascunho por conversa (só em memória) | ✔ | ✔ |
| Faixa "Sem conexão em tempo real" com "Tentar agora" | ✔ | ✔ |
| Mac/teclado: Enter envia, Shift+Enter quebra linha, Cmd/Ctrl+K paleta, Esc fecha | ✔ | ✔ |
| Escudo de privacidade no seletor de apps | ✔ | ✔ |
| Painel da demonstração (só sem `API_BASE_URL`) | ✔ | ✔ |

Celular: barra inferior. Tela larga (≥ 768 px: Mac, iPad, tablet): trilho lateral; a partir
de 960 px, Passagens mostra lista e conversa lado a lado; a partir de 1200 px, ganha o
**Dossiê do Atendimento** (recolhível) como terceiro painel.

## Capturas

| Passagens | Conversa | Datas do imóvel |
|---|---|---|
| ![](docs/capturas/02-passagens.png) | ![](docs/capturas/03-conversa.png) | ![](docs/capturas/05-imovel-datas.png) |

Mac/iPad (lista e conversa lado a lado):

![](docs/capturas/07-mac-passagens.png)

Monitor largo, com o Dossiê do Atendimento:

![](docs/capturas/10-mac-dossie.png)

| Conexão e filtros | Respostas rápidas | Painel da demonstração |
|---|---|---|
| ![](docs/capturas/12-conexao-e-filtros.png) | ![](docs/capturas/13-respostas-rapidas.png) | ![](docs/capturas/14-painel-demo.png) |

Todas as capturas em `docs/capturas/`.

## Rodar

Pré-requisito: Flutter 3.50 ou mais novo (`flutter --version`).

```bash
cd mobile
flutter pub get
flutter run                      # modo demonstração (padrão)
flutter run -d macos             # no Mac
flutter run --dart-define=API_BASE_URL=https://app.suaimobiliaria.com.br   # servidor real
```

### Contra o backend local

`http` só é aceito em **debug** e só para `localhost`, `127.0.0.1` ou `10.0.2.2` (emulador
Android); build de release só sobe com `https` (o CI também recusa). Na raiz do repositório,
com o Postgres e o Redis de teste no ar (`make test-deps-up`):

```bash
bash scripts/app-smoke.sh --servir
```

Isso sobe a API em `http://localhost:8000`, cria uma imobiliária com gestor, corretor e uma
passagem, e mostra e-mail, senha e o segredo do autenticador de cada um. Depois, em `mobile/`:

```bash
flutter run --dart-define=API_BASE_URL=http://localhost:8000
```

Smoke automático (login → passagens → assumir → enviar → SSE → encerrar sessão), também no CI:

```bash
make app-smoke
```

### Contas da demonstração

Senha de todas: `demo1234` · código do autenticador: `123456`.

| E-mail | Papel |
|---|---|
| `rita@demo.assistentecerto.com.br` | gestora da Imobiliária Demo Riviera |
| `carlos@demo.assistentecerto.com.br` | corretor (Riviera) |
| `juliana@demo.assistentecerto.com.br` | corretora em pausa (Riviera) |
| `ana@demo.assistentecerto.com.br` | corretora na Riviera e gestora da Maré Alta (escolhe a imobiliária) |
| `bruno@demo.assistentecerto.com.br` | gestor da Maré Alta (suspensa: somente leitura) |
| `suporte@demo.assistentecerto.com.br` | operador: recusado no app, usa o painel web |

No modo demonstração, o gestor tem em **Mais** os botões "Simular nova passagem" e
"Simular suspensão". Depois que um corretor responde, o "cliente" responde sozinho em 4 s.
Todos os dados são fictícios e ficam só na memória.

## Testes

```bash
cd mobile
flutter analyze
flutter test                     # 197 testes: unidade + telas, sem rede
CAPTURAS=1 flutter test test/capturas   # regera as capturas de docs/capturas/
```

- `test/unit/demo_server_rules_test.dart`: regras do contrato (login, código, rotação e
  reuso de refresh, RBAC, OUT_OF_SERVICE, assumir com conflito, janela de 24 h, idempotência
  por `client_id`, bloqueios com fim exclusivo, resultados por escopo, plantão, eventos).
- `test/unit/http_app_api_test.dart`: cliente HTTP real contra um adaptador falso
  (Bearer, renovação única do token em 401, envelope de erro, SSE).
- `test/unit/core_test.dart`, `session_test.dart`: formatação (centavos, fuso de São Paulo),
  máscara de dados pessoais nos logs, rotas protegidas, PIN, sessão.
- `test/widget/*`: cada tela e fluxo, no celular e na tela larga.

## Estrutura

```
lib/
  app/        app, rotas, casca adaptativa, providers, tempo real
  core/       config, erros, formatação, tema Farol, armazenamento seguro, SSE, PII, push
  data/       modelos, contrato AppApi, cliente HTTP, demo/ (servidor em memória + dados)
  features/   auth, inbox (passagens/conversa), agenda, catalogo, gestao, mais
test/         unit/ e widget/
docs/         análise, contrato da API, ADR proposta, prompt da Fase 0, decisões, push, distribuição
```

## Documentos

- `docs/ANALISE-DO-PROMPT.md` — o que foi feito, o que foi ajustado no plano e o que falta.
- `docs/contrato-api.md` — endpoints `/api/v1/app/*`, formatos, erros e eventos.
- `docs/D098-proposta.md` — ADR proposta para registrar em `docs/DECISIONS.md`.
- `docs/fase0-backend-prompt.md` — prompt para implementar a API no backend.
- `docs/MOBILE_SPEC.md` — telas, permissões, paleta Farol, regras do app.
- `docs/DECISOES-MOBILE.md` — decisões locais do app.
- `docs/push-notificacoes.md` — passos humanos para FCM/APNs.
- `docs/distribuicao.md` — CI, assinatura e publicação (Play, App Store, Mac).
- `docs/PROGRESSO.md` — fases e situação.
