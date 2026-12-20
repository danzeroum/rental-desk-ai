# DMN-03 · Horário comercial (America/Sao_Paulo) da Atividade (P-02, P-03)

**Status real:** `em_producao` · **Hit policy:** `FIRST` · Régua nacional fixa, igual para todas as
imobiliárias (D127). Não é o horário de plantão configurado (esse é o da página Resultados).

**Entrada:** instante do turno (UTC no banco, convertido para America/Sao_Paulo).
**Saída:** dentro ou fora do horário.

| # | Dia (local) | Hora local | **Saída** |
|---|---|---|---|
| 1 | feriado nacional de data fixa (1/1, 21/4, 1/5, 7/9, 12/10, 2/11, 15/11, 20/11, 25/12) | — | fora |
| 2 | segunda a sexta | 09:00 ≤ hora < 18:00 | dentro |
| 3 | sábado | 09:00 ≤ hora < 13:00 | dentro |
| 4 | qualquer | qualquer | fora |

Feriados móveis contam como dia útil. Percentual com arredondamento meio-para-cima, sempre ao lado
do absoluto. **Amortecimento de notificação** por horário não existe no código: o escalonamento da
passagem segue os prazos da tabela gerada DMN-02.5, sem régua de horário comercial.

## Rastreabilidade

- Código: `app/domain/activity.py` (`HOLIDAYS`, `is_business_hours`, `percent`), `app/core/config.py` (`TIMEZONE`).
- Testes: `tests/unit/test_activity.py`, `tests/integration/test_panel_activity.py`.
