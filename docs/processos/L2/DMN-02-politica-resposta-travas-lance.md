# DMN-02 · Política de resposta e travas (P-02)

**Status real:** `em_producao` (lance estruturado: **Status real:** `em_producao`) ·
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
| 5 | Lance, permuta ou condição detectados no texto (verbo de orçamento só com imóvel em foco; abaixo de R$ 100 não conta) | passagem `proposal` + Ficha da Proposta + template fixo `proposta-v1` (dentro/fora do horário); o valor citado nunca volta ao cliente | D129 |
| 5b | Pedido de desconto sem valor | passagem `negotiate` + Ficha da Proposta + o mesmo template | D129 |
| 6 | Pagamento, reclamação, cancelamento, humano, escolha, visita | passagem com o motivo | SPEC 7.6 |

Frases-gabarito: `render.ADDRESS_POLICY`, `render.LEGAL_NOTICE` e as frases fixas do motor, versionadas no código.

## Rastreabilidade

- Código: `app/domain/validator.py` (`Rejection`, `validate_phrase`), `app/domain/decision.py`
  (`HANDOFF_INTENTS`), `app/domain/extraction.py` (`ground_negotiate`), `app/domain/render.py`,
  `app/workers/engine.py`.
- Golden e testes: `tests/golden/cases/adversarios.yaml`, `tests/unit/test_adversarial_guardrails.py`,
  `tests/unit/domain/test_guardrails.py`, `tests/unit/domain/test_negociacao_por_texto.py`.
- Captura estruturada do lance: `app/domain/proposal.py` (`detect_offer`, `reply`),
  `app/workers/engine.py` (`_ground_offer`, `_handoff`); testes `tests/unit/test_proposal.py` e
  os casos `F-LANCE-*` em `tests/golden/cases/fluxos.yaml` (template conferido literalmente).
