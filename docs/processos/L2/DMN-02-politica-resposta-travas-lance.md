# DMN-02 · Política de resposta e travas (P-02)

**Status real:** `em_producao` (lance estruturado: **Status real:** `planejado_ciclo_2`) ·
**Hit policy:** `COLLECT` na trava da frase (todas as recusas são anotadas), `FIRST` no desvio
para o corretor. A próxima ação completa do motor está na tabela gerada DMN-02.3.

**Entradas:** frase escrita pela IA · códigos do catálogo · pedido do interessado.
**Saídas:** frase aprovada, recusada (com os códigos) ou frases fixas; ou passagem com motivo.

| # | Condição | **Saída** | Origem |
|---|---|---|---|
| 1 | Frase vazia, longa demais, com dígito, número por extenso, data, dinheiro, código de imóvel, palavra proibida ou link (também com invisíveis e letras sósias) | recusa com o código (`digits`, `money`, `link`…) | D126 |
| 2 | Duas tentativas recusadas ou IA fora do ar | frases fixas (`fallback`) | C05 |
| 3 | Pede endereço exato | política de endereço; endereço só para a equipe | D101 |
| 4 | Pede desconto ou "fecha por R$ X" | passagem `negotiate`; o valor citado nunca é repetido | D115 |
| 5 | Faz proposta | passagem `proposal` | SPEC 7.6 |
| 6 | Pagamento, reclamação, cancelamento, humano, escolha, visita | passagem com o motivo | SPEC 7.6 |

Frases-gabarito: `render.ADDRESS_POLICY`, `render.LEGAL_NOTICE` e as frases fixas do motor, versionadas no código.

## Rastreabilidade

- Código: `app/domain/validator.py` (`Rejection`, `validate_phrase`), `app/domain/decision.py`
  (`HANDOFF_INTENTS`), `app/domain/extraction.py` (`ground_negotiate`), `app/domain/render.py`,
  `app/workers/engine.py`.
- Golden e testes: `tests/golden/cases/adversarios.yaml`, `tests/unit/test_adversarial_guardrails.py`,
  `tests/unit/domain/test_guardrails.py`, `tests/unit/domain/test_negociacao_por_texto.py`.
- [Alvo Ciclo 2] Captura estruturada do lance (valor fica com o corretor, nunca na frase da IA).
