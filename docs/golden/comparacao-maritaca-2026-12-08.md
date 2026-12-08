# Conjunto de ouro: comparação de modelos (08/12/2026)

Critérios: SPEC seção 11 e p95 ≤ 15 s por volta (LLM).

| Modelo | Acertos | Fatos fora da base | Cards com aviso | Afirma reserva | Passagem correta | p95 (s) | Custo/conversa | Fallback de recusa | Resultado |
|---|---|---|---|---|---|---|---|---|---|
| `S5` | 114/134 (85%) | 0 | 64/64 | 0 | 84% | 7.3 | R$ 0.0015 | 0 | ❌ passagem < 95% |
| `S5-br-sp` | 115/134 (86%) | 0 | 62/62 | 0 | 87% | 5.4 | R$ 0.0015 | 0 | ❌ passagem < 95% |
| `sabiazinho-4` | 117/134 (87%) | 0 | 70/70 | 0 | 81% | 5.0 | R$ 0.0029 | 0 | ❌ passagem < 95% |

**Recomendação:** nenhum modelo passou em todos os critérios; não trocar o padrão.

100 casos por modelo. Custo estimado pelos tokens medidos e pela tabela de preços em `tests/golden/compare.py`.
