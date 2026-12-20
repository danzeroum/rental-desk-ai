# P-08 · Extensão multicanal

## 1. Cabeçalho

**Status real:** `congelado` (vitrine regional opt-in) · **Gatilho:** — · **Saída:** —

> Correção da taxonomia: o **chat do site já existe** (D082, canal no mesmo pipeline, **Status
> real:** `em_producao`), assim como o Telegram. O que está congelado é a vitrine regional
> opt-in (catálogo de várias imobiliárias numa página só).

## 2. Atores

Interessado · Sistema · Imobiliária (opt-in).

## 3. Fluxo

```mermaid
flowchart LR
  W(("Mensagem no chat do site")) --> A["[Automática Síncrona]<br/>API do widget grava"] --> P02(("Mesmo pipeline do P-02"))
  V(("Vitrine regional")) -.->|congelado| X(("—"))
```

## 4. Orquestração e tolerância a falhas

O chat do site entra na mesma fila, portões e motor do WhatsApp; imobiliária suspensa ou
arquivada devolve 503 (D097).

## 5. Regras acionadas

As mesmas do P-02.

## 6. KPIs

Conversas por canal (o livro ainda não marca o canal; ver `PROCESS-MINING-READINESS.md`).

## 7. Exceções e rastreabilidade

- Código do chat do site: `app/api/webchat.py`, `app/domain/webchat.py`,
  `app/web/static/webchat.js`; Telegram: `app/api/telegram_webhook.py`.
- Decisão: D082 em `docs/DECISIONS.md`.
- [Congelado] Vitrine regional opt-in: sem SPEC, sem código.
