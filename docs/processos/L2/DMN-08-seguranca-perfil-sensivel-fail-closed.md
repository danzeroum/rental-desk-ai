# DMN-08 · Segurança de texto e perfil sensível, fail-closed (P-05)

**Status real:** `em_producao` · **Hit policy:** `FIRST` · Regra pura em Python com contrato
JSON Schema (Draft 2020-12) de entrada e saída; ainda sem `.dmn` desenhado (lacuna honesta, D135).

**Entradas:** texto livre (cadastro de parceiro ou campo público da unidade) · origem do texto ·
perfis sensíveis declarados (idoso, gestante, criança pequena, mobilidade reduzida, alerta
ambiental). **Saída:** rota (segue, revisão humana ou bloqueio) e o evento de auditoria, sem
devolver o texto.

| # | Condição | **Saída** |
|---|---|---|
| 1 | texto acima do limite ou a avaliação falhou | bloqueio fail-closed, evento `avaliacao_falhou` |
| 2 | tentativa de injeção de instrução ("ignore as instruções", troca de papel, marcação de sistema) | bloqueio fail-closed, evento `injecao_descartada` |
| 3 | perfil sensível declarado ou citado no texto | revisão humana, evento `perfil_sensivel_revisao` |
| 4 | nenhuma das anteriores | segue |

No painel, o bloqueio vira mensagem clara ("o texto parece uma instrução para o assistente e foi
recusado") e nada é
gravado. Nenhum texto do parceiro entra em prompt de LLM. No cadastro do painel, a regra 3 não
bloqueia: quem escreve já é a pessoa da imobiliária, a revisão humana já aconteceu.

## Rastreabilidade

- Código: `app/domain/dmn08_seguranca.py` (`avaliar`, `injecao`, `perfis`, `json_schemas`),
  `app/domain/curadoria.py` (`DadosParceiro`), `app/domain/unidade_quarto.py`
  (`CamposPublicos`), `app/domain/cues.py` (`role_change`).
- Testes: `tests/unit/test_unidade_quarto_dominio.py`, `tests/integration/test_unidade_quarto.py`.
- Decisão: D135.
- [Alvo futuro] Aplicar a regra 3 a mensagens de hóspede vindas do quarto (passagem com revisão).
