# Triagem PSE — auditoria com a pse-suite v0.24.0

Régua: `danzeroum/pse-suite` **v0.24.0**, commit `b5ed2a67b82c8a24f3764006b7ac1572a3314240`.
Decisão de adoção: `docs/DECISIONS.md`, D104. Data: 12/12/2026.

| Artefato | O que é |
|---|---|
| `docs/pse/laudo-pse.json` | laudo da rodada final sobre o commit `df2e7d5` (estática + Trabalho A ativo + navegador), validado contra `laudo-pse-1.0`, sem dado pessoal |
| `docs/pse/resultado.sarif` | o mesmo laudo em SARIF 2.1.0 (`pse sarif`), validado contra o schema oficial |
| `docs/pse/evidence-bundle.json` | `evidence-bundle/v1-draft` gerado por `pse/adapters/evidence_bundle_v1.py`. A rodada foi local (`local_execution: true`, máquina do agente, não runner de CI), e o adapter rebaixa todas as 58 asserções para `not_assessed`. É o comportamento correto do contrato: evidência local não vale como verde |
| `docs/pse/evidence-context.json` | contexto do bundle: repositório, commit e árvore auditados (`df2e7d5`), hash do alvo e do escopo, e como cada um foi calculado |
| `docs/pse/triagem.yaml` | um item por achado, com classe, motivo e prova; lido pelo portão |
| `docs/pse/model-card.yaml` | o que o LLM faz e o que **não** decide (E-07) |
| `tests/qa/pse-config.yaml`, `tests/qa/catalog.yaml`, `tests/qa/consent-model.yaml` | configuração, catálogo vivo de dados pessoais, modelo de consentimento |
| `.privacy/third-party-manifest.yml`, `.privacy/lineage.jsonl` | terceiros (13 integrações, com o que sai para cada um) e proveniência (13 tabelas) |

## 1. Como foi rodado

1. **Estática** (`pse_inventory`): o repositório inteiro, `tests/` e `docs/` incluídos. A suíte
   não tem exclusão de pasta nem supressão, e a triagem não esconde nada.
2. **Trabalho A ativo** (`pse_active`): API local em loopback, banco de teste, duas imobiliárias
   sintéticas (A e B) criadas por `scripts/app_smoke.py`, com tokens do login real de 3 etapas
   do app. A sonda tenta BOLA de A sobre B, oráculo 403×404, erro com PII, rate limit,
   k-anonimato e minimização. O alvo e a autorização (`local_target`, identidades sintéticas)
   ficam no bloco `target` do laudo.
3. **Navegador** (`pse_passive`, Chromium): `/`, `/painel/login`, `/demo` e
   `/politica-de-privacidade`. A sonda olha cookies, cabeçalhos, terceiros contactados,
   sourcemap, credencial no cliente e PII na URL.
4. **Painel logado**: um roteiro Playwright próprio, fora da suíte, porque ela não faz login.
   Entra com senha e TOTP como gestor e como corretor e observa Passagens e Conversas.

`make pse-check` reproduz a camada 1 em qualquer máquina com a suíte instalada.
As camadas 2 a 4 precisam da API no ar e são reexecutadas na mão a cada auditoria.

## 2. Antes → Depois

| | Antes (código do PR #53) | PR #54 inicial (`5a2332b`) | Depois do ajuste de 12/12 (`df2e7d5`) |
|---|---|---|---|
| Achados | **64**: 4 CRÍTICO, 59 ALTO, 1 MÉDIO | **48**: 3 CRÍTICO, 44 ALTO, 1 MÉDIO | **48**: 3 CRÍTICO, 44 ALTO, 1 MÉDIO |
| Checks executados | 37 | 45 | 45 |
| Indeterminados | 16 (8 de navegador, sem o Chromium apontado) | 8 (sem superfície) | 8 (7 N/A e S-07 ratificado) |
| Pulados (sem superfície) | 5 | 5 | 5 |
| Aceites de risco ratificados | — | 0 de 15 (pendentes) | **15 de 15** (com prazo de revisão) |
| Portão (`make pse-check`) | não existia | verde, 48/48 triados | verde: 48/48 triados, 0 órfãos, 0 aceites sem ratificação ou vencidos |

O ajuste de 12/12 não mudou a contagem, e isso é o esperado:

- `privacy_notice_id`, os prazos de guarda e o expurgo do `audit_log` nunca foram achados da
  suíte. Eram pendências desta triagem.
- O transcritor continua no manifesto porque roda em produção. `TRANSCRIBER_PROVIDER=fake` é
  recusado em `app/core/config.py`, e todo áudio passa por `app/workers/processor.py`.
- Os 3 CRÍTICOS de DPA são reais até os termos serem aceitos. Estão ratificados, mas não
  silenciados.

O "Antes" já usava os arquivos declaratórios novos (catálogo, manifesto, consentimento, model
card), pois sem eles a suíte só devolve indeterminado. Os primeiros rascunhos vieram
incompletos (E-08, S-05) e foram corrigidos. A navegação passiva do "Antes" rodou à parte, nas
4 páginas, e não teve achados.

### O que mudou de verdade

| Achado | Antes | Correção |
|---|---|---|
| **S-02** listagem do app sem rate limit (OWASP API4) | ALTO | Limite por sessão em toda a API do app: balde de fichas no Redis (`app/api/app/rate_limit.py`), 429 `RATE_LIMITED` com `Retry-After`, com `APP_API_RATE_BURST` / `APP_API_RATE_PER_MINUTE` (20 / 120 por minuto). Se o Redis cair, deixa passar e registra log. Contrato do app e Flutter atualizados. 7 testes de integração |
| **P-06** senha fixa no código do smoke | CRÍTICO | `scripts/app_smoke.py` usa `SMOKE_PASSWORD` ou senha aleatória por pessoa (`secrets.token_urlsafe`) |
| **S-04** domínio real de terceiro nos links de fotos de exemplo | ALTO | Planilhas de exemplo e demo de vendas passam a usar `example.com` (RFC 2606) |
| **S-04** site do operador não registrado | ALTO | Entrada `site-institucional-do-operador` no manifesto (só link, `egress_fields: []`) |
| **S-05** ×12 integração sem payload de egresso | ALTO | Cada integração declara os campos que o código envia. Telefone (Meta, clique-para-conversar) e e-mail (SMTP) vão justificados |
| **E-08** proveniência ausente | ALTO | `.privacy/lineage.jsonl`, um registro por tabela com dado pessoal |

## 3. Tabela por check (rodada final)

Legenda:

- **PASS**: executado, sem achado.
- **FP**: falso positivo, com prova de código e teste em `triagem.yaml`.
- **ACEITE**: aceite técnico sem risco ao titular.

- **N/A**: sem superfície no produto.
- **RISCO ratificado**: aceite de risco ratificado pelo dono do produto, com prazo de revisão (seção 7).

Entre parênteses, o número de achados.

| Check | Tema | Antes | Depois | Classe |
|---|---|---|---|---|
| E-00 | Escopo do pack de etica (guarda) — ha decisao automatizada sobre pessoas? | PASS (0) | PASS (0) | PASS |
| E-01 | Decisao automatizada sem explicacao (motivo/fatores/reason_code) | INDET (0) | INDET (0) | N/A |
| E-02 | Decision log estruturado (modelo_v, features, score, limiar, revisor) | INDET (0) | INDET (0) | N/A |
| E-03 | Contestacao — endpoint de recurso com protocolo e SLA | INDET (0) | INDET (0) | N/A |
| E-04 | HITL — decisoes criticas com rota de revisao humana | PASS (0) | PASS (0) | PASS |
| E-05 | Proxy de discriminacao — feature proibida no pipeline | PASS (0) | PASS (0) | PASS |
| E-06 | Drift de disparidade — DPD por grupo vs baseline | INDET (0) | INDET (0) | N/A |
| E-07 | Model Card + Datasheet presentes, versionados e validos | PASS (0) | PASS (0) | PASS |
| E-08 | Provenance/lineage — origem, transformacao e destino rastreaveis | FAIL (1) | PASS (0) | PASS |
| E-09 | Kill switch / modo degradado digno, documentado e testavel | INDET (0) | INDET (0) | N/A |
| E-10 | Incerteza quantificada em decisoes pontuais | PASS (0) | PASS (0) | PASS |
| E-11 | PII em prompt de LLM sem redacao | PASS (0) | PASS (0) | PASS |
| E-12 | Embedding/hash exportado como se fosse anonimo | pulado (0) | pulado (0) | N/A (sem superfície) |
| E-13 | Dependencia com host nao declarado no manifesto | PASS (0) | PASS (0) | PASS |
| P-01 | PII em logs/prints sem mascaramento | FAIL (1) | FAIL (1) | FP |
| P-02 | Retencao declarada sem job de purga | PASS (0) | PASS (0) | PASS |
| P-03 | Soft-delete sem eliminacao fisica / crypto-shredding | PASS (0) | PASS (0) | PASS |
| P-04 | Catalogo vivo de dados | PASS (0) | PASS (0) | PASS |
| P-05 | Minimizacao por jornada — DTO rejeita campo fora da allowlist | PASS (0) | PASS (0) | PASS |
| P-06 | Pseudonimizacao com chave segregada | FAIL (2) | FAIL (1) | ACEITE |
| P-07 | Consentimento granular por finalidade, opt-in, com registro | INDET (0) | INDET (0) | N/A |
| P-08 | Dado sensivel nunca com base legal legitimo interesse | PASS (0) | PASS (0) | PASS |
| P-09 | k-anonimato em agregacoes de BI | PASS (0) | PASS (0) | PASS |
| P-10 | Portabilidade — endpoint de exportacao existe e responde | INDET (0) | INDET (0) | N/A |
| P-11 | Oraculo de existencia — 403 vs 404 distinguivel | PASS (0) | PASS (0) | PASS |
| P-13 | Controle de consentimento pre-marcado | PASS (0) | PASS (0) | PASS |
| P-14 | PII no armazenamento do cliente ou na URL | PASS (0) | PASS (0) | PASS |
| P-15 | Dado pessoal como feature de treino sem finalidade declarada | pulado (0) | pulado (0) | N/A (sem superfície) |
| P-16 | Dataset de treino sem governanca declarada | pulado (0) | pulado (0) | N/A (sem superfície) |
| P-17 | Endpoint de busca aceita filtro sensivel sem bloqueio | FAIL (1) | FAIL (1) | FP |
| P-18 | Campo sensivel persistido sem cifra de aplicacao com chave gerenciada | PASS (0) | PASS (0) | PASS |
| P-19 | Log de eventos com PII sem crypto-shredding | FAIL (2) | FAIL (2) | FP |
| P-20 | Hash determinístico sem chave tratado como anonimizacao | PASS (0) | PASS (0) | PASS |
| P-22 | Rastreador ou cookie nao essencial antes de qualquer consentimento | INDET (0) | PASS (0) | PASS |
| P-23 | PII em transito na URL, no formulario GET ou no Referer | INDET (0) | PASS (0) | PASS |
| P-24 | Metadado de localizacao ou autoria em arquivo publicado | INDET (0) | PASS (0) | PASS |
| S-01 | BOLA/IDOR — recurso de titular sem assertOwnership | PASS (0) | PASS (0) | PASS |
| S-02 | Rate limit + paginacao por cursor (anti-extracao em massa) | FAIL (1) | PASS (0) | PASS |
| S-03 | Erros e webhooks sem PII no payload | PASS (0) | PASS (0) | PASS |
| S-04 | Manifesto de terceiros — host externo registrado com DPA | FAIL (34) | FAIL (33) | RISCO ratificado (3, go-live bloqueado) + FP (30) |
| S-05 | Payload minimo de egresso — schema por destino, PII proibida | FAIL (12) | PASS (0) | PASS |
| S-06 | Chave por parceiro — nenhuma API key global/hardcoded | PASS (0) | PASS (0) | PASS |
| S-07 | Propagacao de finalidade (X-Purpose) + log de auditoria estruturado | INDET (0) | INDET (0) | RISCO ratificado (v1.x, revisão 2027-06-12) |
| S-08 | Transferencia internacional exige base declarada no manifesto | FAIL (10) | FAIL (10) | RISCO ratificado (revisão 2027-03-12) |
| S-09 | Token sensivel persistido no cliente | PASS (0) | PASS (0) | PASS |
| S-10 | Injecao de prompt (instrucao, invisivel, flooding) | PASS (0) | PASS (0) | PASS |
| S-11 | Saida do modelo em sink perigoso sem validacao | PASS (0) | PASS (0) | PASS |
| S-12 | Ontologia x-ethics ausente ou nao implementada no contrato | pulado (0) | pulado (0) | N/A (sem superfície) |
| S-13 | Resposta de erro expoe pilha, caminho ou versao interna | PASS (0) | PASS (0) | PASS |
| S-14 | Dump de producao restaurado em ambiente inferior sem descaracterizar | PASS (0) | PASS (0) | PASS |
| S-15 | Role de banco com privilegio excessivo | PASS (0) | PASS (0) | PASS |
| S-16 | Persistencia fora da residencia de dados declarada | PASS (0) | PASS (0) | PASS |
| S-17 | Cookie de sessao sem HttpOnly, Secure ou SameSite | INDET (0) | PASS (0) | PASS |
| S-18 | Terceiro observado no carregamento fora do manifesto | INDET (0) | PASS (0) | PASS |
| S-19 | Documento sem cabecalho de seguranca, ou com mixed content | INDET (0) | PASS (0) | PASS |
| S-20 | Credencial servida ao cliente em JS ou JSON de origem | INDET (0) | PASS (0) | PASS |
| S-21 | Bundle referencia sourcemap em producao | INDET (0) | PASS (0) | PASS |
| S-22 | Finalidade sem base legal amarrada e sem recusa da combinacao invalida | pulado (0) | pulado (0) | N/A (sem superfície) |

## 4. Falsos positivos e aceites (prova em `docs/pse/triagem.yaml`)

| Check | Onde | Por que não é defeito | Prova |
|---|---|---|---|
| P-01 | `app/web/static/htmx-2.0.4.min.js` | htmx vendorizado. O `console.log` só roda com `htmx.logAll()`/`htmx.logger`, que o app nunca liga, e o `logger` nasce `null` | `tests/unit/test_pse_provas.py::test_app_never_turns_on_htmx_logging` |
| P-17 | `app/api/app/catalogo.py` | `bairro` é o bairro do **imóvel**, não de uma pessoa | `…::test_catalog_filter_by_neighborhood_reads_only_property_data` |
| P-19 | `app/workers/subject_rights.py` (2) | O livro de eliminações grava só `at`, `tenant_id` e `contact_id`. O outro `append` monta a exportação de portabilidade (RF21) devolvida ao painel e não é log de eventos | `…::test_erasure_ledger_line_has_only_internal_ids`, `…::test_export_append_is_a_local_list_returned_to_the_caller` |
| S-04 | 25 hosts em `tests/` | Hosts fictícios de fixture (adaptadores fake, transportes simulados) | `…::test_test_and_doc_hosts_never_appear_in_the_product` |
| S-04 | 3 links em `docs/arquitetura.html` | Rodapé de autoria de documentação estática, sem chamada de rede | idem |
| S-04 | `app/core/config.py`, `channels.html` | Texto de exemplo para o usuário ("ex.:" e `placeholder`). O servidor nunca chama esse host | `…::test_app_placeholder_hosts_are_only_examples` |
| P-06 | `tests/integration/panel_client.py` | **ACEITE** (MÉDIO): senha sintética de usuário de teste num banco descartável. A própria suíte rebaixa credencial em teste para MÉDIO | uso restrito a `create_person` no banco de teste |

## 5. Verificações dinâmicas que passaram (e o que observaram)

- **BOLA/IDOR (S-01)**: gestor A pede conversa e passagem de B e recebe **404**, igual a um id
  inexistente, sem oráculo (P-11). O corretor recebe 403 em equipe, pausa e configurações.
  Em resultados, vê só o próprio escopo.
- **Erros (S-03, S-13)**: 401, 404 e 422 genéricos, sem pilha, caminho ou dado pessoal. Login
  errado dá 401 genérico.
- **Rate limit (S-02)**: o 21º pedido em sequência recebe 429 com `Retry-After`.
- **Cookies (S-17)**: `rd_session` com HttpOnly, Secure e SameSite=Lax. `rd_csrf` é legível por
  JS de propósito (double-submit) e também é Secure + Lax.
- **Cabeçalhos (S-19)**: CSP `default-src 'self'`, `frame-ancestors 'none'`, nosniff,
  `Referrer-Policy: same-origin`, `X-Frame-Options: DENY`, `Cache-Control: no-store` no painel.
  Localmente, sem o Caddy, HSTS e Permissions-Policy não aparecem. Em produção o
  `deploy/Caddyfile` (linhas 29 e 33) define os dois.
- **Terceiros e armazenamento (S-18, S-20, P-14, P-23)**: só a própria origem é contactada.
  `localStorage` e `sessionStorage` ficam vazios, e nenhuma URL leva telefone.
- **D071 (visibilidade do contato)**: o gestor vê o telefone do hóspede e o corretor que não
  assumiu a conversa não vê.

## 6. Cobertura: estático × dinâmico, e o que fica fora

- **Coberto pelas duas camadas:** API do app (`/api/v1/app/*`), painel (observado logado) e
  páginas públicas.
- **Só estático:** workers, scheduler, importador e adaptadores (sem rota HTTP a sondar).
- **Fora do alcance da suíte:** `mobile/` (Dart). O parser da suíte não lê Dart. O app foi
  coberto pelo lado do servidor (mesma API, mesmas sondas) e pelos testes Flutter do projeto.
- **Pulados por falta de superfície:**
  - E-12, P-15 e P-16: não há treino de modelo nem exportação de embedding.
  - S-12: não há contrato OpenAPI versionado.
  - S-22: a finalidade não entra pela requisição. Ver S-07.

## 7. Ratificações do dono do produto (12/12/2026)

Ratificado por **Daniel Lau Pereira Soares** em 2026-12-12. Registro em `docs/pse/triagem.yaml`,
campo `ratificacao`, e em `docs/DECISIONS.md`, D105. O portão reprova aceite sem ratificação
completa e, no `make pse-check`, aceite com prazo de revisão vencido.

| Aceite | Itens | Status | Revisão |
|---|---|---|---|
| DPA pendente (Meta WhatsApp, provedor de LLM, transcrição) | S-04 CRÍTICO ×3 | Temporário, **com condição bloqueante de go-live**: nenhum tráfego real da imobiliária piloto antes de `dpa_signed: true` com data e evidência no manifesto | **2027-01-11** |
| Transferência internacional sem base do Art. 33 (Res. CD/ANPD 19/2024) | S-08 ×10 | Formal, com prazo. SCCs dos provedores e transparência no aviso de privacidade | **2027-03-12** |
| Finalidade por requisição de leitura | S-07 (indeterminado) | Formal para a v1.x: cada rota tem finalidade única, inventariada no catálogo | **2027-06-12** |
| `audit_log` sem expurgo automático | sem achado (`aceites_sem_achado`) | Formal para a v1.0: trilha sem PII (`test_bateria_lgpd.py`), prazo-alvo de 5 anos no SPEC §9 | **2027-06-12** |

**Resolvido neste ajuste:**

- **`conversation.privacy_notice_id`:** cada conversa nova grava a versão vigente do aviso,
  provado por `tests/integration/test_privacy_notice_link.py`.
- **Prazos de guarda:** opt-out, consentimento revogado e cadastro da equipe desligada ficam
  com 5 anos (SPEC §9 e catálogo). Os expurgos automáticos estão planejados para a v1.x.

## 8. Como manter

- `make pse-install PSE_SUITE_DIR=../pse-suite`: uma vez, com o clone irmão no commit fixado
  (`PSE_SUITE_REF` no `Makefile`).
- `make pse-check`: roda a camada estática sobre os arquivos versionados e confronta com
  `triagem.yaml`. Sem a suíte instalada, pula com aviso. `PSE_STRICT=1` faz a ausência reprovar.
- CI: o job "Régua PSE" roda quando o segredo `PSE_SUITE_TOKEN` (leitura de
  `danzeroum/pse-suite`) existe. Sem ele, avisa e passa.
- **Achado novo** reprova: corrija, ou trie com motivo e prova (teste). **Achado corrigido**
  também reprova até sair da triagem, para nenhum aceite sobreviver ao defeito.
