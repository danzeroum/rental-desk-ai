# Progresso do app móvel

| Fase | Situação | Observação |
|---|---|---|
| 0 · API `/api/v1/app/*` no backend | ✅ | D098; contrato testado contra a API real; smoke E2E (`make app-smoke`) |
| 1 · Base, tema Farol, navegação adaptativa, login 3 passos | ✅ | |
| 2 · Passagens, conversa, tempo real, deep link do push | ✅ | FCM real depende de contas (`push-notificacoes.md`) |
| 3 · Agenda, catálogo, ficha, calendário e bloqueios | ✅ | |
| 4 · Resultados, equipe/plantão, assistente/horário, canais | ✅ | |
| 5 · LGPD no aparelho, PIN, CI | ✅ | assinatura e lojas dependem de contas (`distribuicao.md`) |
| Piloto com uma imobiliária | ⏳ | pronto para começar; push real e lojas dependem de contas |

Testes: 209 (unidade + telas) + 1 ponta a ponta contra o backend real (pulado sem
`E2E_API_BASE_URL`; roda no CI e com `make app-smoke`), `flutter analyze` sem avisos.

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
