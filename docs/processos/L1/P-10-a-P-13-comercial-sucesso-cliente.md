# P-10 a P-13 · Comercial e sucesso do cliente

Ficha de grupo (uma página para os quatro, para não gerar papelada morta).

## 1. Cabeçalho

| Código | Processo | Status | Gatilho → saída |
|---|---|---|---|
| P-10 | Prospecção local e demo física em 60 s | **Status real:** `operacao_ceo` | Visita à imobiliária → demo com a placa A4 na mesa e test-drive oferecido |
| P-10B | Assistente Certo Comercial (Tenant Zero) | **Status real:** `em_producao` | Interessado escreve no WhatsApp comercial → resposta pelo catálogo comercial, triagem, fechamento com link oficial de cobrança ou passagem ao responsável |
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

P-10B (D130) aplica as tabelas comerciais DMN-C01 a DMN-C08, nesta ordem: C07, C08, C06, C02, C03,
C05, política de preço, C01 e C04.

- **C07:** comprador final sai sem ficha.
- **C08:** "você é robô?" admite, oferece pessoa e segue; pedido de humano vira Takeover,
  respeitando a DMN-03. "Substitui o atendimento humano?" é pergunta sobre o produto, não pedido
  de humano (D132).
- **C06:** engenharia social, injeção, lista de clientes, custos internos e número de cartão são
  recusados sem eco; "dá para pagar no cartão por aqui?" ouve que o pagamento é só pelo link
  oficial enviado na conversa (D132).
- **C02:** contraproposta, desconto, SLA e multa vão ao responsável sem repetir o valor.
- **C03:** garantias absolutas, frete grátis e prazo dos Correios nunca são prometidos.
- **C05:** link de concorrente não é aberto.
- **C01 e C04:** o que não existe responde como fora do escopo; a FAQ vem sincronizada com as
  capacidades e a maturidade de cada uma. A narrativa de balcão (D132) responde direto: não
  substitui o corretor, atende 24 h com passagem na escala da imobiliária, mensalidade fixa por
  plano (seguida da política de preço), Ficha Oficial A4 em implantação e dossiê LGPD digital.

A trava de saída vale para todo texto: termo proibido, link fora da vitrine, URL interna de
auditoria, percentual não auditado ou capacidade fora do catálogo viram texto fixo seguro e
passagem.

## 6. KPIs

P-10B: conversas comerciais por evento anônimo do livro de decisões (dúvida, contraproposta, fora
do escopo, comprador final, Takeover, passagem, retomada, cobrança gerada, pagamento confirmado),
sem texto nem contato.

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
- P-10B: `app/domain/comercial/motor.py`, `app/domain/comercial/regras_dmn.py`,
  `app/domain/comercial/catalogo_comercial.yaml`, `app/domain/comercial/fechamento.py`,
  `app/workers/comercial.py`, `app/workers/checkout.py`, `app/adapters/cobranca.py`,
  `app/api/cobranca_webhook.py`, `app/web/routes_comercial.py`, `app/domain/expedicao.py`,
  `migrations/versions/20261222_0031_tenant_zero_comercial.py`; testes
  `tests/unit/domain/comercial/test_regras_dmn.py`, `tests/integration/test_comercial.py`,
  `tests/golden/comercial/casos.yaml`; ativação `docs/runbooks/ATIVACAO-NUMERO-META-CLOUD-API.md`;
  decisão D130.
- P-10: `marketing/playbooks/roteiro-abordagem-e-call.md`, `marketing/one-pager/assistente-certo-one-pager.html`.
- [Alvo futuro] Follow-up automático pós-test-drive (Digital Worker da fase 3, `PAINEL-BPM-OPERACIONAL.md`).
