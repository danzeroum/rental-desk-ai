# DMN-07 · Frescor da disponibilidade do parceiro em 24 h (P-05)

**Status real:** `em_producao` · **Hit policy:** `FIRST` · Regra pura em Python com contrato
JSON Schema (Draft 2020-12) de entrada e saída; ainda sem `.dmn` desenhado (lacuna honesta, D135).

**Entradas:** `last_freshness_at` (data/hora com fuso da última conferência da agenda do parceiro,
ou vazio) · `agora` (relógio do servidor, com fuso). **Saída:** `freshness_ok`, se a cotação pode
ser automática, o selo do cartão e a rota.

| # | Última conferência | Diferença para agora | **Saída** |
|---|---|---|---|
| 1 | vazia | — | selo "Sob consulta humana", rota passagem humana, sem cotação automática |
| 2 | no futuro além da tolerância de 5 min | — | selo "Sob consulta humana", rota passagem humana (relógio inconsistente) |
| 3 | preenchida | até 24 h (24 h exatas ainda vale) | selo "Agenda conferida", rota cotação determinística |
| 4 | preenchida | mais de 24 h (24 h e 1 min já não vale) | selo "Sob consulta humana", rota passagem humana |

A coluna `freshness_ok` gravada no banco (recalculada a cada 10 min pelo scheduler) só pode
rebaixar o selo: a página do quarto recalcula a janela na hora e nunca promove um parceiro com a
coluna em falso. Valor, data e disponibilidade do parceiro nunca passam pelo LLM.

## Fontes do frescor (D136)

`last_freshness_at` é alimentado sem LLM e sem atrito por duas fontes:

| Fonte | Quem | Efeito |
|---|---|---|
| iCal do parceiro (a cada 15 min) | link cadastrado no painel, cifrado | leitura válida → agora e `freshness_ok = true`; falha → `freshness_ok = false` na hora |
| `OK HOJE` / `AGENDA OK` no WhatsApp | o parceiro (pelo número do vínculo) ou o gestor (`AGENDA OK <n>`) | agora e `freshness_ok = true`, trilha `partner_freshness_confirmed` |

Com falha seguida no iCal o job de 10 min não reabilita o vínculo, a não ser que uma confirmação
humana seja mais nova que a última leitura válida. Passadas 24 h sem nenhuma das duas, vale a
linha 4 da tabela. Escolha do vínculo e frase de resposta: `app/domain/frescor_comando.py`.

## Rastreabilidade

- Código: `app/domain/dmn07_frescor.py` (`avaliar`, `fresco`, `json_schemas`),
  `app/domain/curadoria.py` (`cartoes`), `app/workers/manutencao_unidade.py`
  (`refresh_freshness`), `app/workers/unidade_quarto.py`, `app/domain/frescor_comando.py`,
  `app/workers/frescor_parceiro.py`.
- Testes: `tests/unit/test_unidade_quarto_dominio.py`, `tests/integration/test_unidade_quarto.py`,
  `tests/unit/test_frescor_atribuicao_dominio.py`, `tests/integration/test_frescor_atribuicao.py`.
- Decisões: D135, D136.
