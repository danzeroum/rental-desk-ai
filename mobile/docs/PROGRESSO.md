# Progresso do app móvel

| Fase | Situação | Observação |
|---|---|---|
| 0 · API `/api/v1/app/*` no backend | ✅ | D098; contrato testado contra a API real; smoke E2E (`make app-smoke`) |
| 1 · Base, tema Farol, navegação adaptativa, login 3 passos | ✅ | |
| 2 · Passagens, conversa, tempo real, deep link do push | ✅ | cliente FCM pronto (D099); ligar depende do projeto Firebase (`push-notificacoes.md`) |
| 3 · Agenda, catálogo, ficha, calendário e bloqueios | ✅ | |
| 4 · Resultados, equipe/plantão, assistente/horário, canais | ✅ | |
| 5 · LGPD no aparelho, PIN, CI | ✅ | assinatura e lojas dependem de contas (`distribuicao.md`) |
| Push real (FCM) e endurecimento do piloto | ✅ | D099; fallback sem push enquanto não há Firebase |
| Piloto com uma imobiliária | ⏳ | pronto para começar; ativar o push e publicar nas lojas dependem de contas |

Testes: 230 (unidade + telas) + 1 ponta a ponta contra o backend real (pulado sem
`E2E_API_BASE_URL`; roda no CI e com `make app-smoke`), `flutter analyze` sem avisos.

## Push real (FCM) — 11/12/2026 (D099)

- `FcmPushService` (`lib/core/push_fcm.dart`) atrás de `MessagingPort`: permissão logo depois
  do login, token registrado em `POST /devices`, troca de token reenviada (e o antigo removido),
  saída com `DELETE /devices` (token no corpo) e `deleteToken()`.
- Fallback seguro: sem `PUSH_FCM=true`, sem `google-services.json` / `GoogleService-Info.plist`,
  no modo demonstração, nos testes e na web → `NoPushService`. Android aplica o plugin
  `google-services` só se o JSON existir; iOS/macOS copiam o plist por uma fase opcional.
- Toque na notificação (`lib/app/push_navigation.dart`): conversa ou agenda, só depois do login
  e do PIN; o destino é descartado ao sair da conta. Funciona com o app aberto, em segundo plano
  e encerrado.
- CI: segredos `FIREBASE_*_BASE64` recriam os arquivos e ligam `PUSH_FCM`; sem eles, build sem
  push.
- Lojas: textos prontos de Data safety (Google) e App Privacy (Apple) em `distribuicao.md`.

## Fase 0 (backend) — 11/12/2026

- API `/api/v1/app/*` no FastAPI (D098): login em 3 etapas, refresh rotativo com revogação
  da família, revogação imediata (REST e SSE), passagens, conversa com envio idempotente,
  agenda, catálogo e bloqueios, gestão, SSE por Redis e push (FCM com dublê).
- App alinhado à API real: `days` da disponibilidade em lista, ficha enviada como texto,
  PARAR bloqueia o envio também na demonstração, modelos com os mesmos nomes e textos do
  servidor, `http` só em debug para o computador ou o emulador.
- CI: confere a versão do Flutter com o `pubspec.lock`/`material_ui`, roda quando o contrato
  ou a API do app mudam e faz o smoke ponta a ponta com Postgres e Redis.
Capturas de tela: `docs/capturas/` (gere de novo com `CAPTURAS=1 flutter test test/capturas`).
