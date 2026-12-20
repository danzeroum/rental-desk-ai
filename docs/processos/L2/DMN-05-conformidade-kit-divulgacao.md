# DMN-05 · Conformidade do kit de divulgação (P-06)

**Status real:** `em_producao` · **Hit policy:** `COLLECT` (todas as regras valem juntas)

**Entradas:** formato (post completo, status curto, chamada de portal, placa A4, ficha A4) ·
vista pública do imóvel aprovado · perfil institucional. **Saída:** formato liberado ou bloqueado.

| # | Condição | **Saída** |
|---|---|---|
| 1 | Valor, data ou código fora do template | não acontece: só texto fixo `divulgacao-v1`, sem IA (regra 2 do `CLAUDE.md`) |
| 2 | Rua, número, CEP ou observação livre em qualquer campo | bloqueia: o imóvel sai do kit, placa e ficha respondem 409 (D101) |
| 3 | Formato com valor | leva "sujeito à confirmação do corretor" (C04); a placa não mostra valor |
| 4 | CRECI | aparece só se cadastrado no perfil institucional; sem CRECI, o texto omite a linha |
| 5 | Portal (OLX/ZAP) | Modo Número: chamada sem link, com o código; sem atribuição automática no painel |

## Rastreabilidade

- Código: `app/domain/divulgacao.py` (`build_kit`, `placa`, `ficha`, `leaks_private_any`),
  `app/domain/sharing.py` (`leaks_private`, `public_listing`).
- Testes: `tests/unit/test_divulgacao.py`, `tests/integration/test_divulgacao_painel.py`.
- Base: `app/domain/render.py` (`LEGAL_NOTICE`), `app/domain/validator.py`.
