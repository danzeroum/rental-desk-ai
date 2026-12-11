# Progresso do app móvel

| Fase | Situação | Observação |
|---|---|---|
| 0 · API `/api/v1/app/*` no backend | ⏳ a fazer | contrato, ADR e prompt prontos (`fase0-backend-prompt.md`) |
| 1 · Base, tema Farol, navegação adaptativa, login 3 passos | ✅ | |
| 2 · Passagens, conversa, tempo real, deep link do push | ✅ | FCM real depende de contas (`push-notificacoes.md`) |
| 3 · Agenda, catálogo, ficha, calendário e bloqueios | ✅ | |
| 4 · Resultados, equipe/plantão, assistente/horário, canais | ✅ | |
| 5 · LGPD no aparelho, PIN, CI | ✅ | assinatura e lojas dependem de contas (`distribuicao.md`) |
| Piloto com uma imobiliária | ⏳ | depois da Fase 0 |

Testes: 197 (unidade + telas), `flutter analyze` sem avisos.
Capturas de tela: `docs/capturas/` (gere de novo com `CAPTURAS=1 flutter test test/capturas`).
