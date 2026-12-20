# Painel BPM operacional (cockpit do negócio, sem suíte BPMS)

O "painel BPM" não é um produto novo: é a lista do que já se mede, onde, e do que falta, por
processo. Fonte da verdade de cada número: o código citado.

## KPIs que já existem no produto

| KPI | Processo | Onde aparece | Código |
|---|---|---|---|
| Atendimentos e % fora do horário | P-02, P-03 | `/painel/atividade` | `app/domain/activity.py`, `app/workers/activity.py` |
| Passagens por motivo, top 5 imóveis, travas | P-02, P-03 | `/painel/atividade` | idem |
| Resultados da semana (passagens, tempo de resposta, desfechos) | P-03, P-13 | `/painel/resultados` e relatório semanal | `app/domain/report.py`, `app/workers/reports.py` |
| Semáforo por imobiliária, corrente da trilha | P-04, P-13 | Cockpit `/operador/saude` | `app/domain/operator_health.py`, `app/web/routes_cockpit.py` |
| Consumo de IA (real × test-drive) | P-20 | Cockpit | `app/domain/metering.py` |
| Resumo do test-drive | P-11 | `/operador/demo/{id}/resumo` | `app/domain/demo_summary.py` |

## Entram no Ciclo 2

Origem do contato (`?src=`: placa, kit, portal), prévia social, propostas pendentes × retornadas
(P-03, P-05, P-06). Cada um precisa de campo novo no livro ou na passagem (ver
`PROCESS-MINING-READINESS.md`, lacuna 4).

## Ficam em planilha do CEO até ganhar escala

Demos por semana e conversão demo → test-drive → contrato (P-10, P-11, P-12); MRR, CAC, margem e
inadimplência (P-20); chamados por imobiliária (P-22).

## Escada de maturidade

| Fase | O que é | Situação |
|---|---|---|
| 1 | Catálogo vivo de processos + teste no CI (`tests/unit/test_processos_bpm.py`) | feito (D128) |
| 2 | Cada ficha L1 ligada ao KPI do painel que a mede | em curso: tabela acima |
| 3 | Dois *digital workers* internos no scheduler: follow-up pós-test-drive e relatório mensal do dono | backlog |
| 4 | Process mining com volume real, depois das lacunas fechadas | backlog |
