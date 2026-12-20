# P-10 a P-13 · Comercial e sucesso do cliente

Ficha de grupo (uma página para os quatro, para não gerar papelada morta).

## 1. Cabeçalho

| Código | Processo | Status | Gatilho → saída |
|---|---|---|---|
| P-10 | Prospecção local e demo física em 60 s | **Status real:** `operacao_ceo` | Visita à imobiliária → demo com a placa A4 na mesa e test-drive oferecido |
| P-11 | Test-drive privado | **Status real:** `em_producao` | Operador cria o link → visitante conversa com o catálogo real; encerra com resumo executivo |
| P-12 | Fechamento, onboarding e ativação | **Status real:** `operacao_ceo` | Contrato → carga do catálogo (P-01), número oficial na Meta, modo sombra, atendendo |
| P-13 | Retenção, sucesso e expansão | **Status real:** `operacao_ceo` | Uso semanal → relatório, conversa de renovação ou upgrade |

## 2. Atores

CEO/operador · Dono e gestor da imobiliária · Sistema (test-drive, onboarding, relatório) ·
Externo (Meta, CRM da imobiliária).

## 3. Fluxo

```mermaid
flowchart LR
  subgraph CEO["CEO / operador"]
    V(("Visita")) --> DM["[Humana]<br/>demo física"] --> L["[Humana]<br/>cria link de test-drive"]
    CT["[Humana]<br/>fecha contrato"] --> ON["[Humana]<br/>implantação assistida"]
  end
  subgraph S["Sistema"]
    L --> TD{"[Regra DMN]<br/>pode receber test-drive?"}
    TD -->|não| MOT(("Motivo na tela"))
    TD -->|sim| C["[Automática Síncrona]<br/>conversa simulada,<br/>nada vai à Meta"] --> RS["[Automática Assíncrona]<br/>resumo congelado"]
    ON --> P01(("P-01 catálogo")) --> SB["Modo sombra"] --> AT(("Atendendo"))
    AT --> REL["[Automática Assíncrona]<br/>relatório semanal"]
  end
  subgraph D["Dono da imobiliária"]
    RS --> DEC{"Contrata?"}
    DEC -->|sim| CT
    DEC -->|não| F(("Fim"))
    REL --> RN["[Humana]<br/>renova ou amplia"]
  end
```

## 4. Orquestração e tolerância a falhas

Test-drive fechado para imobiliária suspensa, arquivada, em sombra ou sem catálogo aprovado; no
test-drive nada vai ao WhatsApp oficial e ninguém da equipe é acionado (C21). Ativação com a Meta
é passo humano documentado (`docs/verificacao-coexistencia.md`).

## 5. Regras acionadas

Elegibilidade do test-drive (`eligibility_problem`); DMN-01 na carga do catálogo.

## 6. KPIs

Demos por semana e test-drives por demo (planilha do CEO); test-drives com resumo gerado (sistema);
dias de contrato até "atendendo"; imobiliárias com uso semanal (Cockpit). Hipótese: test-drive com
o catálogo real converte mais que demo genérica.

## 7. Exceções e rastreabilidade

- P-11: `app/domain/test_drive.py`, `app/workers/test_drive.py`, `app/domain/demo_summary.py`,
  `app/workers/demo_summary.py`, `app/web/routes_demo.py`, `app/provisioning.py`;
  testes `tests/integration/test_test_drive.py`, `tests/unit/domain/test_demo_summary.py`,
  `tests/unit/test_provisioning.py`; decisões D106, D117, D119.
- P-12: `app/domain/onboarding.py`, `app/web/routes_onboarding.py`, `tests/unit/test_onboarding.py`,
  `docs/lancamento.md`, `docs/verificacao-coexistencia.md`, `docs/carga.md`.
- P-13: `app/domain/report.py`, `app/workers/reports.py`, `app/web/routes_results.py`,
  `app/domain/operator_health.py`, `app/web/routes_cockpit.py`, `tests/unit/test_report.py`.
- P-10: `marketing/playbooks/roteiro-abordagem-e-call.md`, `marketing/one-pager/assistente-certo-one-pager.html`.
- [Alvo futuro] Follow-up automático pós-test-drive (Digital Worker da fase 3, `PAINEL-BPM-OPERACIONAL.md`).
