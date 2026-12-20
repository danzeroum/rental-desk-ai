# P-20 a P-23 · Estratégia, engenharia e conformidade

Ficha de grupo (uma página para os quatro).

## 1. Cabeçalho

| Código | Processo | Status | Gatilho → saída |
|---|---|---|---|
| P-20 | Precificação, unit economics e caixa | **Status real:** `operacao_ceo` | Fechamento do mês → margem, MRR, CAC e custo de IA por imobiliária |
| P-21 | Engenharia, qualidade e deploy | **Status real:** `em_producao` | PR → CI (lint, test, security, pse, image) → merge → migração → VPS |
| P-22 | Suporte enxuto e prevenção de retrabalho | **Status real:** `operacao_ceo` | Chamado → auto-serviço no painel, runbook ou correção no produto |
| P-23 | Conformidade jurídica e regulatória | **Status real:** `em_producao` | Mudança de produto ou de norma → aviso, dossiê, página de segurança e régua PSE |

## 2. Atores

CEO · Agentes de engenharia · CI · Operador · Imobiliária (titular do contrato).

## 3. Fluxo

```mermaid
flowchart LR
  subgraph ENG["Engenharia (P-21)"]
    PR(("PR")) --> CI["[Automática Assíncrona]<br/>CI: 5 jobs"] --> OK{"Verde?"}
    OK -->|não| FX["[Humana]<br/>corrige"] --> PR
    OK -->|sim| MG["[Humana]<br/>merge"] --> DP["[Humana]<br/>migra e publica na VPS"] --> F(("No ar"))
  end
  subgraph CEO["CEO (P-20, P-22)"]
    CO["[Automática Síncrona]<br/>consumo do livro (D124)"] --> MR["[Humana]<br/>margem e preço"]
    CH(("Chamado")) --> AS{"Auto-serviço resolve?"}
    AS -->|sim| F2(("Fechado"))
    AS -->|não| BUG["[Humana]<br/>vira correção no produto"] --> PR
  end
  subgraph LEG["Conformidade (P-23)"]
    N(("Mudança")) --> RG["[Automática Assíncrona]<br/>régua PSE no CI"] --> DOC["[Humana]<br/>atualiza avisos e páginas"]
  end
```

## 4. Orquestração e tolerância a falhas

`scripts/verificar.sh` reproduz o CI na mesma ordem e para no primeiro erro; migrações têm ida e
volta testadas; backup e restauração com teste de RPO (`scripts/test-restore.sh`). Limites de uso
são suaves (aviso, não corte).

## 5. Regras acionadas

Limiares de consumo com amostra mínima (D124). Sem DMN própria.

## 6. KPIs

Margem bruta e custo de IA por imobiliária (P-20); CI verde na `main` e tempo PR→produção (P-21);
chamados por imobiliária/mês (P-22); pedidos do titular no prazo e régua PSE verde (P-23).

## 7. Exceções e rastreabilidade

- P-20: `app/domain/metering.py`, `tests/unit/domain/test_metering.py`; decisão D124.
- P-21: `.github/workflows/ci.yml`, `scripts/verificar.sh`, `scripts/publicar_landing.sh`,
  `scripts/test-restore.sh`, `deploy/install.sh`, `deploy/docker-compose.yml`, `migrations/versions`.
- P-22: `docs/runbook.md`, `app/web/routes_operator.py`, `app/web/routes_cockpit.py`.
- P-23: `marketing/site/seguranca.html`, `docs/seguranca.md`, `app/domain/privacy.py`,
  `app/domain/notices.py`, `scripts/pse_gate.py`, `docs/pse/TRIAGEM-PSE.md`,
  `docs/governanca-operacional.md`, `tests/unit/test_pse_gate.py`.
- [Alvo futuro] Régua de cobrança e inadimplência (P-20): hoje manual, fora do produto.
