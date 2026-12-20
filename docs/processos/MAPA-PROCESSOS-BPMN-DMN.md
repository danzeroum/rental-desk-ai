# Mapa de processos e regras (P-01..P-07, DMN-01..DMN-05)

Índice de uma página para quem vende, implanta ou audita. Cada linha aponta para a ficha da
camada de negócio (D128), onde estão o fluxo, os atores, as exceções e os caminhos do código e
dos testes. Os modelos técnicos `AC-xx` (`.bpmn`/`.dmn`) saem do gerador `fonte/` e não são
editados à mão. Status conferido em 20/12/2026, depois do Ciclo 2 (D129).

## Processos (L1)

| Código | Em uma frase | Status | Regras | Onde mexer |
|---|---|---|---|---|
| [P-01](L1/P-01-governanca-estoque-carteira.md) | Catálogo entra por planilha ou XML, vira rascunho e só vai ao ar com aprovação humana | `em_producao` | DMN-01 | `app/importer/` |
| [P-02](L1/P-02-atendimento-24h-whatsapp-lance.md) | Atende 24 h no WhatsApp com fatos só do catálogo; lance vira Ficha da Proposta sem a IA negociar | `em_producao` | DMN-02, DMN-03 | `app/workers/engine.py`, `app/domain/proposal.py` |
| [P-03](L1/P-03-acompanhamento-plantao-atividade.md) | Gestor acompanha fora do horário, passagens, propostas e divulgação por origem | `em_producao` | DMN-03 | `app/web/routes_activity.py`, `app/workers/proposals.py` |
| [P-04](L1/P-04-governanca-auditoria-dossie-lgpd.md) | Trilha encadeada, livro de decisões sem dado pessoal, dossiê LGPD e retenção | `em_producao` | — | `app/core/audit.py`, `app/workers/retention.py` |
| [P-05](L1/P-05-plantao-na-placa-tela-ponte.md) | QR da placa e link curto abrem a tela-ponte do imóvel e o WhatsApp com o código | `em_producao` | DMN-04 | `app/web/routes_share.py`, `app/domain/sharing.py` |
| [P-06](L1/P-06-kit-divulgacao-um-clique.md) | Placa A4, posts, chamada de portal e ficha A4 por modelo fixo, em um clique | `em_producao` | DMN-05 | `app/web/routes_divulgacao.py`, `app/domain/divulgacao.py` |
| [P-07](L1/P-07-raio-x-carteira.md) | Raio-X da carteira: fichas com campo faltante | `backlog` | DMN-06 | — |

## Regras (L2)

| Código | Pergunta que a regra responde | Status | Fonte da verdade |
|---|---|---|---|
| [DMN-01](L2/DMN-01-elegibilidade-ficha.md) | Esta linha da planilha pode entrar no catálogo? | `em_producao` | `app/importer/` |
| [DMN-02](L2/DMN-02-politica-resposta-travas-lance.md) | A frase da IA pode sair? Isto é lance, desconto ou passagem? | `em_producao` | `app/domain/validator.py`, `app/domain/proposal.py` |
| [DMN-03](L2/DMN-03-horario-comercial-brt-notificacao.md) | Este instante está dentro do horário comercial (BRT)? | `em_producao` | `app/domain/activity.py` |
| [DMN-04](L2/DMN-04-roteamento-link-placa-fallback.md) | O link da placa mostra o imóvel, semelhantes ou 404? | `em_producao` | `app/domain/sharing.py` (`decide_listing`) |
| [DMN-05](L2/DMN-05-conformidade-kit-divulgacao.md) | Este texto de divulgação pode ser publicado? | `em_producao` | `app/domain/divulgacao.py` |

## Ligações que importam na venda

- **Placa → atendimento:** P-06 imprime o QR (`?src=placa`) → P-05 decide pela DMN-04 → P-02
  atende com o código já na conversa → lance vira ficha (DMN-02) → P-03 mostra o retorno.
- **O que não existe:** atribuição automática de contatos vindos de portais pelo número; a IA
  nunca aceita, recusa nem comenta valor; nenhuma mensagem ativa sem consentimento registrado.
