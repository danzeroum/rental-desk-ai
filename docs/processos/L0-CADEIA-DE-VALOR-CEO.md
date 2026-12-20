# L0 · Cadeia de valor e visão do CEO

Uma página: os processos do negócio inteiro, do ecossistema externo ao caixa. Os códigos `P-xx`
são a **camada de negócio** (D128); os desenhos BPMN/DMN gerados (`AC-xx`, `DMN-xx.x`, D095)
continuam sendo o detalhe técnico e cada ficha L1 aponta para eles. Status:
`em_producao` · `planejado_ciclo_2` · `backlog` · `congelado` · `operacao_ceo`.

```mermaid
flowchart LR
  E(["Ecossistema<br/>Meta Cloud API · CRMs e feeds VRSync<br/>portais · grupos e Status · placas"])
  subgraph COM["Comercial e sucesso (CEO)"]
    P10["P-10 Prospecção e demo física"] --> P11["P-11 Test-drive privado"] --> P12["P-12 Fechamento e ativação"] --> P13["P-13 Retenção e expansão"]
  end
  subgraph PROD["Produção do serviço (produto)"]
    P01["P-01 Estoque e carteira"] --> P02["P-02 Atendimento 24h"] --> P03["P-03 Retorno do plantão"]
    P05["P-05 Plantão na placa"] -.-> P02
    P06["P-06 Kit de divulgação"] -.-> P02
    P07["P-07 Raio-X da carteira"] -.-> P01
    P08["P-08 Multicanal"] -.-> P02
    P04["P-04 Trilha, dossiê LGPD e encerramento"]
  end
  subgraph EST["Estratégico e interno (CEO)"]
    P20["P-20 Preço e caixa"]
    P21["P-21 Engenharia e deploy"]
    P22["P-22 Suporte enxuto"]
    P23["P-23 Conformidade"]
  end
  E --> COM --> PROD --> EST
  P03 -->|"dados do plantão"| P13
  P04 -.-> P23
  P21 -.-> PROD
```

## Tabela mestre

| Código | Processo | Camada | Status real | Regra (L2) | Modelo técnico | KPI principal |
|---|---|---|---|---|---|---|
| P-01 | Governança de estoque e carteira | Produto | `em_producao` | DMN-01 | AC-01 (sem desenho) | Rascunhos aprovados / enviados |
| P-02 | Atendimento 24h no WhatsApp e passagem | Produto | `em_producao` (lance: `em_producao`) | DMN-02, DMN-03 | AC-02, AC-02.1 a AC-02.8 | Turnos com trava acionada (%) |
| P-03 | Acompanhamento do plantão e retorno | Produto | `em_producao` (expansão: `em_producao`) | DMN-03 | AC-02.5, AC-02.7, AC-03 | Atendimentos fora do horário (%) |
| P-04 | Trilha auditável, dossiê LGPD e encerramento | Produto | `em_producao` | — (livro de decisões) | AC-04, AC-04.1, AC-04.2 | Corrente da trilha íntegra (sim/não) |
| P-05 | Plantão na placa (com o Kit Físico em lote, D131) | Produto | `em_producao` | DMN-04 | — | Visitas e cliques por origem de placa |
| P-06 | Kit de divulgação em 1 clique | Produto | `em_producao` | DMN-05 | — | Visitas e cliques por origem do kit |
| P-07 | Raio-X da carteira | Produto | `backlog` | DMN-06 | — | Fichas com campo faltante |
| P-08 | Extensão multicanal | Produto | `congelado` | — | AC-02.1 (canais) | — |
| P-10 | Prospecção local e demo física | Comercial | `operacao_ceo` | — | — | Demos por semana |
| P-10B | Assistente Certo Comercial no WhatsApp (Tenant Zero, D130) | Comercial | `em_producao` | DMN-C01 a DMN-C08, DMN-03 | — | Conversas com passagem ao responsável |
| P-11 | Test-drive privado | Comercial | `em_producao` | — | — | Test-drives com resumo gerado |
| P-12 | Fechamento, onboarding e ativação | Comercial | `operacao_ceo` | DMN-01 | AC-01 (sem desenho) | Dias até "atendendo" |
| P-13 | Retenção, sucesso e expansão | Comercial | `operacao_ceo` | — | AC-03 (sem desenho) | Imobiliárias com uso semanal |
| P-20 | Precificação, unit economics e caixa | Estratégico | `operacao_ceo` | — | — | Margem bruta |
| P-21 | Engenharia, qualidade e deploy | Estratégico | `em_producao` | — | — | CI verde na `main` |
| P-22 | Suporte enxuto e prevenção de retrabalho | Estratégico | `operacao_ceo` | — | — | Chamados por imobiliária/mês |
| P-23 | Conformidade jurídica e regulatória | Estratégico | `em_producao` | — | AC-04 | Pedidos do titular atendidos no prazo |

## Quadro executivo

- **Alavancas de receita (+):** assinatura mensal previsível por porte (escada Básico,
  Carro-Chefe e Escala; os valores vigentes ficam no controle do CEO, fora do repositório); CAC
  baixo pela demo física local (P-10) e pelo test-drive com o catálogo real (P-11); infraestrutura
  enxuta (Docker em uma VPS, tokens medidos no livro de decisões, D124); expansão orgânica de
  plano conforme o uso cresce (P-13).
- **Ralos de perda (–):** churn nos meses 1 a 3 por falta de uso (P-13); suporte manual por
  integração frágil de terceiros (P-22); custo de API sem repasse (P-20, D124); inadimplência sem
  régua (P-20, ainda manual); erro de preço ou vazamento de endereço (bloqueado por desenho em
  P-02: valores só por template, validador D126, endereço só para a equipe D101).
- **Flywheel:** dados do plantão (`decision_ledger`, `/painel/atividade`) → calibrar as regras
  (L2) → novos artefatos sobre o mesmo catálogo aprovado (P-05, P-06) → mais uso diário e menos
  churn → mais assinaturas financiando o produto.
