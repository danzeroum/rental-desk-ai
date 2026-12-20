# DMN-04 · Roteamento do link/QR da placa e imóvel retirado (P-05)

**Status real:** `planejado_ciclo_2` · **Hit policy:** `FIRST` (proposta) · Não confundir com a
tabela gerada DMN-04.1 (retenção, AC-04): sem ponto = regra de negócio desta camada.

**Entradas (proposta):** slug da imobiliária existe e está atendendo · referência existe no
catálogo aprovado · imóvel retirado. **Saída:** destino do toque.

| # | Imobiliária atendendo | Ref no catálogo aprovado | **Destino** |
|---|---|---|---|
| 1 | não | — | a definir no SPEC do Ciclo 2 |
| 2 | sim | sim | tela-ponte → WhatsApp com a REF |
| 3 | sim | não (retirado ou inexistente) | a definir no SPEC do Ciclo 2 |

Nenhuma regra além dessas três linhas foi inventada: as células "a definir" são INCOMPLETE_PLAN.

## Rastreabilidade

- [Alvo Ciclo 2] Rota `/i/{slug}/{ref}`, testes de roteamento e de imóvel retirado.
- Base: `app/domain/lifecycle.py` (situação da imobiliária), `app/domain/catalog.py`.
