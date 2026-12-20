# Prontidão para process mining (sem minerar antes da hora)

Volume ainda inicial: **nenhuma ferramenta de process mining agora**. Este documento confere o que
o banco já grava contra os quatro campos mínimos de um event log (padrão XES/OCEL, conceitual) e
lista as lacunas, sempre com **zero dado pessoal no `decision_ledger`** (D123).

## As fontes reais

| Tabela | O que é | Campos úteis |
|---|---|---|
| `decision_ledger` (migração 0028, D123) | uma linha por turno respondido, só categorias | `correlation_id`, `created_at`, `intent`, `rule_applied`, `validator_outcome`, `handoff_reason`, `property_codes`, `is_test_drive`, `latency_ms` |
| `audit_log` | trilha append-only, encadeada por hash | `seq`, `conversation_id`, `event_type` (ex.: `handoff_notified`, `handoff_assumed`, `handoff_outcome`, `snapshot_approved`), `created_at` |
| `handoff` | ciclo de vida da passagem | `created_at`, `notified_at`, `manager_alerted_at`, `assumed_at`, `assumed_via`, `outcome`, `outcome_at` |

## Os quatro campos mínimos

| Campo | Hoje | Avaliação |
|---|---|---|
| `case_id` sem dado pessoal | livro: `correlation_id` é **novo a cada turno** (não liga turnos); trilha e passagem: `conversation_id` (UUID, sem PII, mas liga ao contato via banco) | parcial |
| `activity` padronizada | livro: `rule_applied` e `intent` de vocabulário fechado (`app/domain/decision_ledger.py`); trilha: `event_type` estável | ok |
| `timestamp` consistente | `created_at` com fuso (UTC) em todas; leitura em America/Sao_Paulo | ok |
| `outcome` / tipo de ator | livro: `validator_outcome`, `handoff_reason`; ator implícito (sempre sistema); passagem: `assumed_via`, `outcome` | parcial |

## (a) O que já funciona

- Reconstruir **o ciclo da passagem** (aberta → avisada → alertada → assumida → desfecho) por
  `handoff` + `audit_log`, comparando com AC-02.5 e AC-02.7.
- Medir **onde o motor decide** (distribuição de `rule_applied`, travas, latência) pelo livro, sem
  tocar em texto nem contato (é o que `/painel/atividade` faz, D127).

## (b) Lacunas (5 pontos)

1. O livro não liga turnos da mesma conversa (`correlation_id` por turno).
2. Atividades humanas (assumir, devolver, desfecho) estão na trilha e na passagem, não no livro:
   não há uma visão única de eventos.
3. Sem `actor_type` explícito (`sistema` × `humano`) num mesmo lugar.
4. Sem canal nem origem no livro (WhatsApp, Telegram, chat do site; `?src=` do Ciclo 2).
5. Vocabulário de `activity` sem versão própria: renomear uma `Action` quebra séries históricas.

## (c) Como fechar, sem dado pessoal no livro

1. Coluna `case_key` = HMAC do `conversation_id` com chave própria do livro (fora do banco),
   expurgada junto com a linha: liga turnos sem permitir voltar ao contato só com o livro.
2. Uma *view* somente leitura de eventos (livro ∪ trilha ∪ passagem) com `case_key`,
   `activity`, `created_at`, `actor_type`, sem `payload`, sem `notes`, sem telefone.
3. `actor_type` derivado na *view* (`sistema` no livro; `humano` quando `assumed_by`/`outcome_by`).
4. `channel` e `source` como categorias fechadas (mesma validação de `clean_label`).
5. Constante de versão do vocabulário gravada por linha (como `prompt_version`).

Cada item é mudança de schema ou do motor: entra como marco próprio, com decisão no
`docs/DECISIONS.md`, migração reversível e teste de "zero dado pessoal" como o de D127.
