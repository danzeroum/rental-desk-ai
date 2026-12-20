# P-02 · Atendimento 24h no WhatsApp, triagem travada e passagem ao corretor

## 1. Cabeçalho

**Status real:** `em_producao` · subfluxo de lance/proposta estruturada: **Status real:**
`em_producao` · **Departamento:** produto (motor) · **Gatilho:** mensagem do interessado
(WhatsApp oficial, Telegram ou chat do site) · **Saída:** resposta em segundos, com valores só por
template, ou passagem ao corretor com resumo.

## 2. Atores

Interessado · Sistema (webhook, worker, motor, validador) · Corretor/gestor · Externo (Meta Cloud
API, provedor de LLM só para extrair intenção e escrever frases sem números).

## 3. Fluxo

```mermaid
flowchart LR
  subgraph I["Interessado"]
    M(("Mensagem"))
  end
  subgraph S["Sistema"]
    W["[Automática Síncrona]<br/>webhook: assinatura + grava 1 vez"] --> Q["[Automática Assíncrona]<br/>fila com debounce"]
    Q --> P{"[Regra DMN]<br/>DMN-02.2: responder?"}
    P -->|não| G(("Só grava"))
    P -->|sim| X["[Automática Assíncrona]<br/>IA extrai intenção"] --> D{"[Regra DMN]<br/>DMN-02: próxima ação"}
    D -->|"buscar/cotar"| T["[Automática Assíncrona]<br/>busca + preço + template"]
    D -->|"passagem"| H["[Automática Assíncrona]<br/>abre passagem"]
    T --> V{"[Regra DMN]<br/>validador da frase"}
    V -->|aprovada| E["[Automática Assíncrona]<br/>envia + trilha"]
    V -->|"recusada 2x"| FB["Frases fixas"] --> E
    E --> F(("Respondido"))
  end
  subgraph C["Corretor"]
    H --> A["[Humana]<br/>assume e atende"] --> F2(("Desfecho"))
  end
  M --> W
```

## 4. Orquestração e tolerância a falhas

- Webhook confere a assinatura e grava a mensagem uma vez só (AC-02.1); o resto é worker.
- IA fora do ar ou recusada: frases fixas (`fallback`) ou passagem `llm_unavailable`; nunca valor
  inventado. Escalonamento da passagem sem resposta a cada minuto (DMN-02.5).
- Livro de decisões gravado depois do commit e *fail-open*: falha no livro não derruba a resposta.

## 5. Regras acionadas

[DMN-02](../L2/DMN-02-politica-resposta-travas-lance.md) · [DMN-03](../L2/DMN-03-horario-comercial-brt-notificacao.md)
· tabelas geradas DMN-02.2, DMN-02.3 e DMN-02.5 (`docs/processos/CATALOGO.md`).

## 6. KPIs

Turnos com trava acionada (`validator_outcome` em `rejected`/`fallback`); passagens por motivo;
latência por turno. Hipótese: trava alta num imóvel aponta ficha incompleta (P-07).

## 7. Exceções e rastreabilidade

- Exceções: PARAR, imobiliária pausada/sombra, equipe na conversa (DMN-02.2); pedido de endereço
  exato recebe a política de endereço (D101); desconto e "fecha por R$ X" vão ao corretor (D115).
- Código: `app/api/webhook.py`, `app/workers/ingest.py`, `app/workers/queue.py`,
  `app/workers/processor.py`, `app/workers/engine.py`, `app/workers/pipeline.py`,
  `app/workers/responder.py`, `app/workers/handoffs.py`, `app/domain/decision.py`,
  `app/domain/extraction.py`, `app/domain/validator.py`, `app/domain/render.py`.
- Testes: `tests/golden/cases/fluxos.yaml`, `tests/golden/cases/adversarios.yaml`,
  `tests/unit/test_adversarial_guardrails.py`, `tests/unit/domain/test_decision.py`,
  `tests/unit/domain/test_negociacao_por_texto.py`.
- Modelos: `docs/processos/02-atender-o-hospede/AC-02-atendimento-ponta-a-ponta.bpmn` e AC-02.1 a AC-02.8.
- Lance/proposta estruturada (DMN-02, D129): detecção sem IA, template fixo `proposta-v1` dentro e
  fora do horário, Ficha da Proposta na fila do painel com "Marcar como retornado"; no livro de
  decisões só o evento anônimo `proposta_recebida`. Código: `app/domain/proposal.py`,
  `app/models/proposal.py`, `app/workers/proposals.py`, `app/web/routes_proposals.py`,
  `migrations/versions/20261221_0030_fila_de_propostas.py`. Testes: `tests/unit/test_proposal.py`,
  `tests/integration/test_propostas.py`.
