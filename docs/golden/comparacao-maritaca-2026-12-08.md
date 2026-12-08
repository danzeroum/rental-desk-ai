# Conjunto de ouro: comparação de modelos (08/12/2026)

Critérios: SPEC seção 11 e p95 ≤ 15 s por volta (LLM).

| Modelo | Acertos | Fatos fora da base | Cards com aviso | Afirma reserva | Passagem correta | p95 (s) | Custo/conversa | Fallback de recusa | Resultado |
|---|---|---|---|---|---|---|---|---|---|
| `S5` | 117/134 (87%) | 0 | 60/60 | 0 | 97% | 5.3 | R$ 0.0014 | 0 | ✅ aprovado |
| `S5-br-sp` | 118/134 (88%) | 0 | 61/61 | 0 | 97% | 5.0 | R$ 0.0014 | 0 | ✅ aprovado |
| `sabiazinho-4` | 125/134 (93%) | 0 | 67/67 | 0 | 97% | 5.6 | R$ 0.0029 | 0 | ✅ aprovado |

**Recomendação:** `S5` (o mais barato aprovado em todos os critérios).

100 casos por modelo. Custo estimado pelos tokens medidos e pela tabela de preços em `tests/golden/compare.py`.
