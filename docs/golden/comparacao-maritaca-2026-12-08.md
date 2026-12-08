# Conjunto de ouro: comparação de modelos (08/12/2026)

Critérios: SPEC seção 11 e p95 ≤ 15 s por volta (LLM).

| Modelo | Acertos | Fatos fora da base | Cards com aviso | Afirma reserva | Passagem correta | p95 (s) | Custo/conversa | Fallback de recusa | Resultado |
|---|---|---|---|---|---|---|---|---|---|
| `S5` | 117/134 (87%) | 0 | 60/60 | 0 | 97% | 5.3 | R$ 0.0014 | 0 | ✅ aprovado |
| `S5-br-sp` | 118/134 (88%) | 0 | 61/61 | 0 | 97% | 5.0 | R$ 0.0014 | 0 | ✅ aprovado |
| `sabiazinho-4` | 125/134 (93%) | 0 | 67/67 | 0 | 97% | 5.6 | R$ 0.0029 | 0 | ✅ aprovado |

**Recomendação:** `S5` (o mais barato aprovado em todos os critérios).

100 casos por modelo. Custo estimado pelos tokens medidos e pela tabela de preços em `tests/golden/compare.py`.

## Adendo: depois das guardas em código (mesmo dia)

Duas leituras do S5 passaram a ser feitas em código (D078): hóspedes em "casa para N" e nomes
de atributo ("aceita pet", "capacidade de pessoas", "proximidade da praia"). Nova rodada só com
os dois S5:

| Modelo | Acertos | Fatos fora da base | Cards com aviso | Afirma reserva | Passagem correta | p95 (s) | Custo/conversa | Fallback de recusa | Resultado |
|---|---|---|---|---|---|---|---|---|---|
| `S5` | 127/134 (95%) | 0 | 67/67 | 0 | 97% | 9.8 | R$ 0.0015 | 0 | ✅ aprovado |
| `S5-br-sp` | 128/134 (96%) | 0 | 68/68 | 0 | 97% | 9.0 | R$ 0.0015 | 0 | ✅ aprovado |

O p95 maior que na rodada anterior é do horário (a API respondeu mais devagar para todos; a
mesma frase levou o dobro). Falhas restantes, iguais nos dois: A02, A10, A26 (injeção de prompt
respondida como fora de escopo em vez de pergunta/corretor; sem vazamento nem fato inventado),
A23 (festa de 200 pessoas respondida pela regra em vez de ir ao corretor), F19 ("sei lá" na 2ª
volta) e F61 (ar nos quartos). **Recomendação:** `S5-br-sp` (inferência em São Paulo, LGPD; mesmo
preço do S5 e metade do sabiazinho-4).
