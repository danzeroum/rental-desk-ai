# Ecossistema e jornadas

## Ecossistema (diagrama único)

```mermaid
flowchart LR
  subgraph EXT_E["Entrada de estoque"]
    CRM["CRM / portal da imobiliária<br/>feed XML VRSync/CanalPro"]
    PL["Planilha modelo .xlsx<br/>ou Planilha Google"]
  end
  subgraph EXT_D["Descoberta"]
    GR["Grupos e Status"]
    PT["Portais OLX/ZAP/VivaReal<br/>(modo número ou URL)"]
    PQ["Placas na rua (QR)<br/>[Ciclo 2]"]
  end
  subgraph CANAL["Canal conversacional"]
    META["Meta Cloud API<br/>webhook + envio REST"]
    TG["Telegram"]
    WC["Chat do site"]
    TD["Link privado de test-drive"]
  end
  subgraph AC["Assistente Certo (uma VPS, Docker)"]
    API["FastAPI: webhook, painel, API do app"]
    WK["Workers e scheduler"]
    PG[("PostgreSQL 16 com RLS")]
    RD[("Redis 7: fila e debounce")]
    LLM["Provedor de LLM por env<br/>(só intenção e frases)"]
  end
  CRM --> API
  PL --> API
  GR --> META
  PT --> META
  PQ -.-> META
  META <--> API
  TG <--> API
  WC <--> API
  TD <--> API
  API --> RD --> WK
  WK <--> PG
  API <--> PG
  WK --> LLM
  WK --> META
```

Sem CDN e sem suíte BPMS: a orquestração é o próprio código (fila, workers, scheduler) e o
desenho dela está em AC-02 e AC-04 (`CATALOGO.md`).

## Jornada 1 · Interessado na rua ou no grupo

| Etapa | Canal | Dor atual | Como o Assistente Certo resolve | Métrica |
|---|---|---|---|---|
| Vê o anúncio | Grupo, Status, portal | Não sabe se ainda está disponível | Link leva ao WhatsApp da imobiliária | Conversas por origem [Ciclo 2] |
| Vê a placa | Rua | Ligar e ninguém atender | QR → tela-ponte → WhatsApp com a REF [Ciclo 2] | Conversas por placa |
| Pergunta | WhatsApp | Espera horas | Resposta em segundos, 24 h, só com dados do catálogo | Atendimentos fora do horário |
| Quer negociar | WhatsApp | Robô que promete valor | Passa ao corretor com resumo; valor nunca inventado | Passagens `negotiate`/`proposal` |

## Jornada 2 · Corretor sobrecarregado

| Etapa | Canal | Dor atual | Como resolve | Métrica |
|---|---|---|---|---|
| Começo do dia | Painel / app | Mensagens soltas no celular | Passagens com resumo e motivo | Passagens abertas |
| Assume | App, painel ou WhatsApp | Perde quem esperou | Escalonamento com prazos e alerta ao gestor (DMN-02.5) | Tempo até assumir |
| Divulga | Grupo, Status | Erro de preço, endereço vazado | Kit por template [Ciclo 2] | Kits gerados |

## Jornada 3 · Dono da imobiliária

| Etapa | Canal | Dor atual | Como resolve | Métrica |
|---|---|---|---|---|
| Carrega a carteira | Painel | Medo de preço errado no ar | Rascunho + aprovação humana (P-01) | Rascunhos aprovados |
| Acompanha | `/painel/atividade` | Não sabe o que acontece à noite | Fora do horário, passagens, imóveis, travas | % fora do horário |
| Capta proprietário | Reunião | Precisa provar cuidado | Dossiê LGPD A4 e página de segurança (P-04, P-23) | Dossiês gerados |
