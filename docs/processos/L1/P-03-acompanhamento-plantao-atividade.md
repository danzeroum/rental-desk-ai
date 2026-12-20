# P-03 · Acompanhamento do plantão e retorno operacional

## 1. Cabeçalho

**Status real:** `em_producao` · expansão (origens `?src=`, propostas pendentes × retornadas):
**Status real:** `em_producao` · **Departamento:** produto (painel do gestor) · **Gatilho:**
o gestor abre `/painel/atividade` ou `/painel/resultados`; o corretor recebe a passagem
· **Saída:** visão do atendimento fora do horário, passagens, imóveis mais citados e travas; a
passagem assumida e com desfecho marcado.

## 2. Atores

Gestor · Corretor de plantão · Sistema (leitura do livro de decisões, escalonamento agendado).

## 3. Fluxo

```mermaid
flowchart LR
  subgraph S["Sistema"]
    L[("decision_ledger")] --> R["[Automática Síncrona]<br/>agrega 7 ou 30 dias"] --> C{"[Regra DMN]<br/>DMN-03: dentro do horário?"}
    C --> V["Atividade: fora do horário,<br/>passagens, top 5, travas"]
    H["[Automática Assíncrona]<br/>escalona passagem a cada 60 s"]
  end
  subgraph G["Gestor"]
    A(("Abre Atividade")) --> R
    V --> D(("Decide reforço<br/>do plantão"))
  end
  subgraph K["Corretor"]
    H --> T["[Humana]<br/>assume a passagem"] --> M["[Humana]<br/>marca desfecho"] --> F(("Retorno feito"))
  end
```

## 4. Orquestração e tolerância a falhas

- A página só lê o livro (sem migração, sem tocar no motor); com `DECISION_LEDGER_ENABLED`
  desligado ela avisa, em vez de mostrar zero.
- Conta respostas, não conversas: o `correlation_id` é novo a cada turno (limitação dita no rodapé).
- Escalonamento: DMN-02.5 (scheduler a cada 60 s), com os prazos e alertas da tabela gerada.

## 5. Regras acionadas

[DMN-03](../L2/DMN-03-horario-comercial-brt-notificacao.md) · DMN-02.5 (escalonamento, gerada).

## 6. KPIs

Atendimentos fora do horário (absoluto + %); passagens por motivo; tempo até assumir (Resultados).
Hipótese: imobiliária que vê "fora do horário" alto renova (P-13).

## 7. Exceções e rastreabilidade

- Exceções: período sem dados (estado vazio desenhado); turnos de test-drive contados à parte.
- Código: `app/domain/activity.py`, `app/workers/activity.py`, `app/web/routes_activity.py`,
  `app/web/routes_results.py`, `app/workers/handoffs.py`, `app/domain/report.py`.
- Testes: `tests/unit/test_activity.py`, `tests/integration/test_panel_activity.py`,
  `tests/integration/test_handoffs.py`.
- Decisão: D127 em `docs/DECISIONS.md`.
- Expansão do Ciclo 2 (D129): Divulgação por origem `?src=` (contador diário anônimo da
  tela-ponte, não por turno) e Propostas pendentes × retornadas na mesma página; fila do corretor
  em `/painel/propostas`. Código: `app/workers/proposals.py` (`proposal_stats`, `share_stats`),
  `app/web/routes_proposals.py`. Testes: `tests/integration/test_propostas.py`.
