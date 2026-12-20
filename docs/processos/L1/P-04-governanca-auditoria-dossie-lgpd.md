# P-04 · Trilha auditável, dossiê LGPD e encerramento

## 1. Cabeçalho

**Status real:** `em_producao` · **Departamento:** produto e operação · **Gatilho:** toda resposta
enviada (trilha e livro), o gestor ou o operador pede o dossiê, a limpeza diária, o pedido do
titular, ou o fim do contrato · **Saída:** trilha append-only encadeada por hash, livro de decisões
sem dado pessoal, dossiê A4/JSON, dados vencidos anonimizados, imobiliária arquivada.

## 2. Atores

Sistema (worker, scheduler) · Gestor · Operador · Titular dos dados (pedido de exclusão).

## 3. Fluxo

```mermaid
flowchart LR
  subgraph S["Sistema"]
    R(("Resposta enviada")) --> A["[Automática Síncrona]<br/>audit_log com hash"] --> L["[Automática Assíncrona]<br/>livro de decisões, fail-open"]
    T(("Todo dia")) --> RT{"[Regra DMN]<br/>DMN-04.1: o que fazer<br/>com o contato"} --> AN["Anonimiza vencidos"]
    VF["[Automática Assíncrona]<br/>verifica a corrente"] --> OKC{"Íntegra?"}
    OKC -->|não| AL(("Alerta no Cockpit"))
    OKC -->|sim| FIM(("Ok"))
  end
  subgraph G["Gestor / operador"]
    D(("Pede dossiê")) --> DS["[Automática Síncrona]<br/>dossiê do estado real"] --> PDF(("A4 ou JSON"))
    E(("Titular pede exclusão")) --> EX["[Humana]<br/>exclui pelo painel"] --> FX(("Dados apagados"))
    ENC(("Contrato encerra")) --> SU["[Humana]<br/>suspende e arquiva"] --> FA(("Arquivada"))
  end
```

## 4. Orquestração e tolerância a falhas

- Trilha gravada no envio (AC-02.4), append-only e encadeada por hash; o verificador da corrente
  roda fora do banco (D121).
- Livro de decisões depois do commit, *fail-open*, expurgo por `DECISION_LEDGER_RETENTION_DAYS`.
- Arquivar só a partir de suspensa; arquivada não é atendida, webhooks só gravam (D097).

## 5. Regras acionadas

DMN-04.1 (retenção, gerada). O livro não tem tabela própria: os campos são categorias fechadas
(`app/domain/decision_ledger.py`).

## 6. KPIs

Corrente íntegra (sim/não, Cockpit); contatos anonimizados por mês; pedidos do titular atendidos
no prazo.

## 7. Exceções e rastreabilidade

- Exceções: corrente quebrada (primeira sequência quebrada aponta onde); contato com passagem
  aberta não é anonimizado (DMN-04.1).
- Código: `app/core/audit.py`, `app/core/erasure_ledger.py`, `app/domain/audit_integrity.py`,
  `app/workers/audit_integrity.py`, `app/domain/decision_ledger.py`,
  `app/workers/decision_ledger.py`, `app/models/compliance.py`, `app/domain/lgpd_dossier.py`,
  `app/workers/lgpd_dossier.py`, `app/web/routes_dossier.py`, `app/workers/retention.py`,
  `app/workers/subject_rights.py`, `app/domain/lifecycle.py`.
- Testes: `tests/unit/domain/test_audit_integrity.py`, `tests/unit/domain/test_decision_ledger.py`,
  `tests/integration/test_decision_ledger.py`, `tests/integration/test_lgpd_dossier.py`,
  `tests/integration/test_retention.py`, `tests/integration/test_subject_rights.py`.
- Modelos: `docs/processos/04-proteger-os-dados/AC-04-protecao-dos-dados.bpmn`, AC-04.1, AC-04.2.
- Decisões: D097, D120, D121, D123 em `docs/DECISIONS.md`.
- [Alvo futuro] Portabilidade (exportar o catálogo e a trilha da imobiliária ao encerrar): não há
  rota de exportação dedicada hoje; o dossiê JSON cobre a governança, não os dados.
