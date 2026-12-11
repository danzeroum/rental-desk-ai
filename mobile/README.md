# Assistente Certo — app da imobiliária (Flutter)

App para **Android, iPhone/iPad e Mac** usado pela equipe da imobiliária: **gestor** e
**corretor**. O hóspede continua no WhatsApp/Telegram/chat do site; o suporte (operador)
continua no painel web.

> Esta pasta é nova e independente: nada fora de `mobile/` foi alterado. O backend ainda não
> tem a API do app (`/api/v1/app/*`, Fase 0). Por isso o app traz um **modo demonstração**
> com um servidor em memória que segue as mesmas regras do contrato. Com a Fase 0 pronta,
> basta apontar `API_BASE_URL` para o servidor real. Veja `docs/ANALISE-DO-PROMPT.md`.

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

Celular: barra inferior. Tela larga (≥ 768 px: Mac, iPad, tablet): trilho lateral; a partir
de 960 px, Passagens mostra lista e conversa lado a lado.

## Capturas

| Passagens | Conversa | Datas do imóvel |
|---|---|---|
| ![](docs/capturas/02-passagens.png) | ![](docs/capturas/03-conversa.png) | ![](docs/capturas/05-imovel-datas.png) |

Mac/iPad (lista e conversa lado a lado):

![](docs/capturas/07-mac-passagens.png)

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
