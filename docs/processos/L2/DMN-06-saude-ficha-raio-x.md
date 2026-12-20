# DMN-06 · Saúde da ficha no Raio-X da carteira (P-07)

**Status real:** `backlog` · **Hit policy:** `COLLECT` (proposta)

**Entradas (proposta):** campos preenchidos da ficha · idade da versão aprovada · travas do imóvel
no livro de decisões. **Saída:** lista de problemas e prioridade.

| # | Condição | **Saída** |
|---|---|---|
| 1 | Aviso da importação ainda presente na versão ativa | a corrigir |
| 2 | Imóvel com trava recorrente no livro | a revisar |
| 3 | Limiares de "ficha antiga" e de prioridade | a definir quando sair do backlog |

## Rastreabilidade

- [Backlog] Regra e testes.
- Sinais existentes: `app/importer/validate.py` (avisos por linha), `app/domain/activity.py` (travas por turno).
