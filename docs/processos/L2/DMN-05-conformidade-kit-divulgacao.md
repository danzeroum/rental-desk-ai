# DMN-05 · Conformidade do kit de divulgação (P-06)

**Status real:** `planejado_ciclo_2` · **Hit policy:** `COLLECT` (proposta: todas as falhas aparecem)

**Entradas (proposta):** formato (post completo, status curto, portal modo número, ficha A4) ·
texto gerado. **Saída:** formato liberado ou bloqueado com os motivos.

| # | Condição | **Saída** |
|---|---|---|
| 1 | Valor, data ou código fora do template | bloqueia (regra 2 do `CLAUDE.md`) |
| 2 | Endereço exato no texto | bloqueia (D101) |
| 3 | Sem o aviso "sujeito à confirmação do corretor" onde há valor | bloqueia (C04) |
| 4 | Exigências de CRECI e de cada portal | a definir no SPEC do Ciclo 2 |

## Rastreabilidade

- [Alvo Ciclo 2] Gerador do kit e testes por formato.
- Base: `app/domain/render.py` (`LEGAL_NOTICE`), `app/domain/validator.py`.
