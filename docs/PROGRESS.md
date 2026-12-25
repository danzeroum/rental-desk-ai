# Progresso

Marcos do SPEC (seção 12). Atualizado ao fim de cada marco.

| Marco | Estado | PR | Versão |
|---|---|---|---|
| M0 · Esqueleto | ✅ concluído | danzeroum/rental-desk-ai#1 | 0.1.0 |
| M1 · Modelo de dados, RLS, isolamento | ✅ concluído | danzeroum/rental-desk-ai#1 | 0.2.0 |
| M2 · Planilha: gerador, importador, snapshot, aprovação | ✅ concluído | danzeroum/rental-desk-ai#1 | 0.3.0 |
| M3 · `pricing` + `search` (TDD) | ✅ concluído | danzeroum/rental-desk-ai#1 | 0.4.0 |
| M4 · Webhook, gateway, debounce, rate limit, transcrição, estado | ✅ concluído | danzeroum/rental-desk-ai#1 | 0.5.0 |
| M5 · Extração, decisão, templates, validador, auditoria | ✅ concluído | danzeroum/rental-desk-ai#1 | 0.6.0 |
| M6 · Passagem, assumir, escalonamento, pausa, desfecho | ✅ concluído | danzeroum/rental-desk-ai#1 | 0.7.0 |
| M7 · Painel, lembrete 9h, relatório, demo, direitos do titular | ✅ concluído | danzeroum/rental-desk-ai#1 | 0.8.0 |
| M8 · Backup/restore, monitoramento, carga, modo sombra, runbook | ✅ concluído | danzeroum/rental-desk-ai#1 | 0.9.0 |
| M9 · iCal e planilha Google | ✅ concluído | danzeroum/rental-desk-ai#1 | 0.10.0 |
| M10 · Implantação guiada, plantão/rodízio, resultados, relatório WhatsApp | ✅ concluído | danzeroum/rental-desk-ai#1 | 0.11.0 |
| M11 · Páginas de produto, segurança, ouro 100 casos, v1.0.0 | ✅ concluído (tag pendente de itens humanos) | danzeroum/rental-desk-ai#1 | 1.0.0rc1 |
| Kit de demonstração para vendas (entre a rc e a v1.0.0) | ✅ concluído | PR próprio, após o merge do #1 | entra na próxima versão |
| Simulador WhatsApp do operador (demonstração comercial ao vivo) | ✅ concluído | PR próprio | entra na próxima versão |
| Modalidades: temporada, locação anual e venda | ✅ concluído | PR próprio | entra na próxima versão |
| Marco 2 do plano Assistente Certo · gestão de imobiliárias pelo operador (D084) | ✅ concluído | PR próprio | entra na próxima versão |
| V1.1 · Agenda de visitas (D085, D089) | 🚧 etapa 4 de 7 (corretor, painel e Google Agenda) | PR próprio | 1.1 |
| Piloto com chip de teste (D090) | ✅ concluído | PR próprio | entra na próxima versão |
| Página inicial pública em `/` (D091) | ✅ concluído | PR próprio | entra na próxima versão |
| Página inicial voltada à temporada (D092) | ✅ concluído | PR próprio | entra na próxima versão |
| Processos do atendimento em BPMN (D093) | ✅ concluído | PR próprio | documentação |
| Página pública /fluxo com os processos explicados (D094) | ✅ concluído | PR próprio | site |
| Arquitetura de processos em níveis, com DMN (D095) | ✅ concluído | PR próprio | documentação e site |
| Fase 0 do app móvel · API `/api/v1/app/*` (D098) | ✅ concluído | PR próprio | entra na próxima versão |
| Push real (FCM) e endurecimento do piloto (D099) | ✅ concluído (ativação depende do projeto Firebase) | PR próprio | entra na próxima versão |
| Chat embutido nas Passagens do painel, com SSE (D100) | ✅ concluído | PR próprio | entra na próxima versão |
| Imagem enviada no chat com LGPD e endereço privado do imóvel (D101) | ✅ concluído | danzeroum/rental-desk-ai#49 | entra na próxima versão |
| Imagem recebida do cliente com LGPD (D102) | ✅ concluído | PR próprio | entra na próxima versão |
| Bateria de validação do piloto (pilares 1–7) | ✅ concluído | PR próprio | testes |
| Revogação limpa aparelhos de push e resiliência de disco na mídia (D103) | ✅ concluído | PR próprio | entra na próxima versão |
| Auditoria pse-suite v0.24.0: régua `make pse-check` e rate limit do app (D104) | ✅ concluído | danzeroum/rental-desk-ai#54 | entra na próxima versão |
| Aviso de privacidade na conversa, prazos de guarda e aceites PSE ratificados (D105) | ✅ concluído (go-live bloqueado até os DPAs, revisão 2027-01-11) | danzeroum/rental-desk-ai#54 | entra na próxima versão |
| Test-drive por link e bateria de conversas · Fase 0 (diagnóstico) | ✅ concluído | PR próprio | documentação |
| Test-drive por link · Fases 1 a 6 | 🚧 em andamento | um PR por fase | entra na próxima versão |
| Ciclo 2 · Plantão na placa, kit de divulgação e captura de lance (D129) | ✅ concluído (deploy das migrações 0029 e 0030) | danzeroum/rental-desk-ai#79 | entra na próxima versão |
| Ciclo 3 · Assistente Certo Comercial no Tenant Zero (D130) | ✅ concluído (deploy da migração 0031; preço, cobrança e número na Meta dependem de humano) | danzeroum/rental-desk-ai#81 | entra na próxima versão |
| Ciclo 4 · Kit Físico em lote, cota por plano, PDF vetorial e pareamento (D131) | ✅ concluído (deploy da migração 0032 e ativação do plano pela operação) | danzeroum/rental-desk-ai#81 | entra na próxima versão |
| Fechamento do Ciclo 3 · gitleaks pós-squash, contração "pelo" e narrativa de balcão (D132) | ✅ concluído (sem migração) | PR próprio | entra na próxima versão |
| Símbolo A-Z e vitrine na paleta Farol (D133) | ✅ concluído (sem migração; publicar a vitrine com os ativos `-v3`) | PR próprio | entra na próxima versão |
| Atlas BPM do operador em `/operador/bpm` (D134) | ✅ concluído (sem migração; 17 lacunas reais listadas no próprio Atlas) | PR próprio | entra na próxima versão |
| Modo `unidade_quarto`, DMN-07/08, telemetria e custo do LLM em BRL (D135) · PR-A | ✅ concluído (migração 0033; preço do LLM a definir) | PR próprio | entra na próxima versão |
| Frescor por iCal/WhatsApp, webhook de atribuição do turismo e resumo de 4 linhas (D136) · PR-B | ✅ concluído (migração 0034; segredo e linha do turismo a configurar) | PR próprio | entra na próxima versão |
| Ficha Web com fotos, agenda por anúncio e prévia própria (D137) · PR-C1 | ✅ concluído (migração 0035; desligada por padrão, liga por CLI; teste na VPS pendente) | danzeroum/rental-desk-ai#87 | entra na próxima versão |
| Normalização pt-BR, guardrails off/shadow/enforce e regressão adversária (D138) | ✅ concluído (sem migração; ligar `shadow` antes de `enforce` em produção) | danzeroum/rental-desk-ai#88 | entra na próxima versão |
| BTV Guard: camada neutra, base64 só sinal, `guard_fail` e critérios de promoção (adendo D138) | ✅ concluído (sem migração; `off` por padrão) | danzeroum/rental-desk-ai#90 | entra na próxima versão |
| Chat embutido na Ficha Web, chips, `session_ref` e alerta de custo a 70% (D139) · PR-C2 | ✅ concluído (migração 0036; só com `galeria_chat`; teste na VPS pendente) | PR próprio | entra na próxima versão |
| Vitrine territorial: home em 7 blocos, `/exemplo.html`, `/guia.html`, `/dados-do-site.html`, fonte única e `make site` (D140) | ✅ concluído no repositório (sem deploy; pendências em `docs/PENDENCIAS-HUMANAS.md`) | PR próprio | site |
| M12 · Tenant próprio e demos por segmento | ⏸ só depois da `v1.0.0` | — | — |

---

## Release v1.0.6 · suíte BTV completa, PSE v0.4.0 e BYP zerados — 25/12/2026

- **O que mudou:** fecha a linha aberta na v1.0.5 — os cinco pilares BTV passam a operar juntos:
  `btv-sync@v0.1.1` (desde a v1.0.5), `btv-data@v0.1.0` (catálogo versionado em
  `docs/btv/data-catalog.json`), `btv-rls-kit@v0.1.2` (manifesto RLS em `docs/btv/rls-manifest.json`),
  `btv-redact@v0.1.0` (redação segura do logging, `app/core/hardening.py`) e `btv-meter@v0.1.0`
  (medição de custo dos pilotos em `app/domain/cota_pilotos.py`).
- **PR #105:** runbook endurecido (ordem oficial `deploy/postgres/init-roles.sh` → `make migrate`;
  dump cifrado exclusivamente pela rota `backup-now`) e régua **pse-suite v0.4.0** rodando sempre no CI.
- **PR #106:** `btv-data@v0.1.0` (catálogo de dados) e `btv-rls-kit@v0.1.2` (kit de políticas RLS).
- **PR #107:** `btv-redact` e `btv-meter` integrados às bordas dos pilotos — job `cota_pilotos_semanal`
  no scheduler e telemetria semanal em observação segura, sem ativar teto mensal nos tenants
  (Ficha Web 100% no ar).
- **PR #108:** `btv-suite@v0.1.1` com os 5 pilares adotados, `pse-suite@v0.4.0`, `BYP-04` zerado
  (`allow_abbrev=False` nos 39 parsers de CLI) e `BYP-02` zerado (`Decimal` em `sharing.py` e scripts).
- **Portões desta release (locais):** unidade BTV/PT-BR 95/95, `make pse-check` ok (84 achados triados)
  e E2E completo (Playwright) 20/20. Sem migração nova: o banco permanece no head `0039`.
- **Próximos passos:** tag `v1.0.6`, deploy na VPS `srv1351082` com backup oficial prévio,
  conferência visual em `/operador/saude` e revisão de 7 dias do `shadow` do BTV Guard em **29/12**.

## Hotfix v1.0.2 · CLI `definir-ficha-web` corrigida e Ficha Web validada ponta a ponta — 21/12/2026

- **O que mudou:** corrigido o dispatch de `app/cli.py` — `definir-ficha-web` estava registrado no parser mas sem ramo em
  `_run(args)`, caindo no fallback silencioso que chamava `reset_totp(service, args.email)` e quebrava com
  `AttributeError` (bug de produção na v1.0.1). Todo subcomando passou a ter ramo explícito (`if`/conjunto →
  `_admin`/`_ops`) e o fim de `_run`/`_admin`/`_ops` lança `ValueError("Comando desconhecido: …")` (fail-closed).
- **Testes:** criado `tests/unit/test_cli_dispatch.py` (verificação estática de que 100% dos subcomandos registrados têm handler,
  roteamento real via `_run` com dublês e fail-closed); ampliado `tests/integration/test_ficha_web.py`
  (modos `off`/`galeria_chat` persistidos com trilha de auditoria; slug inexistente devolve erro limpo).
- **Ficha Web (`galeria_chat`) ponta a ponta:** ativação pela CLI valida persistência; página pública responde 200 com
  `noindex, nofollow`, `no-store` e CSP própria do chat; turno digitado entra no pipeline pelo canal `web` e grava
  `decision_ledger` quando `DECISION_LEDGER_ENABLED=true` (mesmo processador de todos os canais, gancho
  `processor._record_decision`); reversão para `off` remove script/formulário.
- **Release/infra:** versão `1.0.2` em `pyproject.toml`, `app/__init__.py` e `uv.lock`; `deploy/docker-compose.yml` com
  contextos/volumes `${PWD}` (resolve idêntico com ou sem `--project-directory`, desde a raiz do repositório).
- **Depende de humano:** merge do PR, tag `v1.0.2`, deploy na VPS (`srv1351082`) e reativação de `galeria_chat` em
  `lindo-imoveis-litoral` e `demo-rodrigues`.

## Vitrine territorial com fonte única (D140) — 21/12/2026

- **O que mudou:** a vitrine (`marketing/site/`) virou "infraestrutura de atendimento" para
  imobiliárias, pousadas e passeios de Bertioga, na paleta Farol. A home tem 7 blocos (hero com
  mockup, como funciona, para quem é em abas, confiança prática com comparativo e "Para TI / DPO",
  resumo semanal como exemplo ilustrativo, planos R$ 297 / R$ 497 / R$ 897, FAQ + pedido de piloto
  + rodapé). Páginas novas: `/exemplo.html` (demonstração em 1 clique, `noindex` fixo, com o
  micro-teste do motor real e o vídeo), `/guia.html` (3 lições e escada de maturidade, botões de
  copiar e impressão) e `/dados-do-site.html` (aviso de privacidade da vitrine).
- **Fonte única:** `scripts/gerar_site.py` (`make site`, `make site-conferir`) lê o
  `catalogo_comercial.yaml` como arquivo, `marketing/content/comercial.json` e `guia.json` e grava o
  HTML (commitado). O micro-teste segue com `make marketing-simulacao`, agora em `exemplo.html`.
- **Honestidade de maturidade:** selos "Funciona hoje", "Em implantação controlada" e "Disponível
  na próxima versão"; linhas C52–C60 em `marketing/CAPACIDADES.md`; nenhum código interno no texto
  visível (portão em teste).
- **Segurança:** CSP estrita no `caddy-snippet.Caddyfile`, um único JS (`config.js`, sem
  `innerHTML`), nenhum `<script>` executável ou `style=` inline; `simulador.js` removido.
- **Prévia:** `og-card-v4.jpg` (1200×630, 58 KB, sem EXIF); `og-card-v3.png` preservado.
- **Como testar:** `make site-conferir`; `uv run pytest tests/unit -k "landing or site or
  simulacao or capacidades or comercial or agent_docs"`; `node scripts/auditar_landing.mjs`
  (5 páginas × 3 larguras, com a CSP real); `python3 -m http.server 8080 --directory
  marketing/site`.
- **Fora desta rodada:** deploy na VPS, `planos_tabela` no catálogo do app, Termo de Adesão,
  canal do titular, LCP em 4G real e leitor de tela em aparelho (`docs/PENDENCIAS-HUMANAS.md`;
  campo em `docs/VALIDACAO-CAMPO.md`).

## Chat embutido na Ficha Web (D139, PR-C2) — 21/12/2026

- **Chat na própria ficha:** com o modo `galeria_chat`, a página `/i/{slug}/{ref}` ganha a seção
  "Dúvidas sobre este imóvel".
  - Chips com perguntas prontas, respondidas do cadastro aprovado e sem IA.
  - Campo de pergunta livre, que entra no mesmo atendimento do WhatsApp (canal `web`).
  - Mesma origem, um JS estático, sem CORS; o chat do site não muda.
- **Sessão:** `session_ref` assinado (HMAC, 24 h), preso à imobiliária e ao imóvel; no Redis, só
  o imóvel e os tópicos vistos, nunca o texto.
- **Teto e degradação:** 12 mensagens digitadas por sessão (depois, convite para o WhatsApp com a
  sessão ainda válida). Com o teto de custo atingido ou a imobiliária pausada, o chat mostra
  uma frase fixa e o WhatsApp; fotos, dados e CTA seguem.
- **Custo:** alerta preventivo a 70% do teto mensal no Pulso do Atlas; sem preço configurado
  aparece "sem_preco" (nada é estimado).
- **Telemetria:** `gallery_swiped`, `faq_chip_clicked` e `handoff_cta_clicked`, só de gente e
  sem DNT/GPC (migração 0036).
- **BTV Guard no chat (adendo à D138):** a guarda roda uma vez por turno, no motor, com
  `channel="web"`, o `trace_id` do turno (= `correlation_id` do ledger) e `session_age_turns` =
  mensagens já enviadas na sessão. `enviar()` não a chama de novo. Em `guard_fail` volta ao texto
  original e chat, galeria e CTA seguem. Nenhum texto do visitante vai para os logs.
- **Testes:** 35 de unidade e 25 de integração novos; migração 0036 descendo e subindo.
- **Depende de humano:**
  - teste na VPS `srv1351082` (operador);
  - ligar o chat dos pilotos (`definir-ficha-web --modo galeria_chat`) depois do teste;
  - definir o preço do LLM em BRL para o alerta de 70% valer.

## BTV Guard: adendo à D138 — 21/12/2026

- **Camada neutra:** `app/services/guardrails_entrada.py` com `aplicar_guardrails_entrada(raw_text,
  tenant_id, channel, trace_id, …)`; o motor a chama uma vez em `_body`, logo depois de
  `strip_forward_stamps`, e o chat da ficha web (PR-C2) usa a mesma função com `channel="web"`.
  `app/workers/guardrails_entrada.py` saiu.
- **v1 conservadora:** base64 e leetspeak só como sinal (sem `[TEXTO_CODIFICADO]`); PIX, REF,
  código do Airbnb/Booking e link curto passam intactos e sem sinal.
- **Telemetria:** `trace_id` (= `correlation_id` do livro de decisões), `business_profile`,
  `btv_weight`, `shadow_divergence_reasons`; `guard_fail` em qualquer exceção. `off` é kill switch.
- **Medido:** FNR das mutações 78,1% → 12,5%, FPR 2,2% sem falso positivo novo, PII 12/18 →
  17/18, base64/leet em legítimas 0/0; 4000 caracteres patológicos p99 5,3 ms (`main`) → 2,4 ms.
- **Testes:** domínio (benignos de hospitalidade, base64 aninhado, truncamento, benchmark
  p95/p99/p99,9), serviço (modos, kill switch, boot, `guard_fail`, motivos do shadow, canal web,
  Zero-PII), motor (chamada única), fronteira de `app/services/`, pipeline (`trace_id` no ledger),
  regressão com fixtures sintéticas e mínimo por categoria, golden A44–A45.
- **Depende de humano:** ligar `shadow` na VPS e cumprir os critérios de saída da D138 (7–14 dias,
  ≥ 500 turnos, fatia por canal, FPR ≤ 1,5%, ensaio do kill switch < 1 min).

## Normalização pt-BR e regressão adversária (D138) — 21/12/2026

- **Módulo nativo, sem rede nem LLM:** `app/domain/normalizacao_ptbr.py` (puro), inspirado nos
  padrões e fixtures do BuildToValue, sem runtime externo e sem alegação de certificação.
  Invisíveis, homóglifos, fullwidth e PII ofuscada saem antes do LLM; base64 com PII ou injeção
  vira `[TEXTO_CODIFICADO]`; leetspeak e letras espaçadas são só detecção.
- **Turno:** `app/workers/guardrails_entrada.py` no `ResponsePipeline._load`. `off` (padrão) não
  muda nada; `shadow` registra telemetria sem texto (`shadow_diverged`); `enforce` entrega o
  texto canônico ao motor e grava `injecao_descartada` sem bloquear. Piloto por imobiliária em
  `PTBR_NORMALIZATION_ENFORCE_TENANTS`.
- **Medido (antes → depois):** FNR das mutações 89,5% → 60,1% (domínio 77,8% → 5,6%), FPR 2,3% →
  2,3% sem falso positivo novo, PII 12/18 → 17/18, p99 42 → 181 µs.
- **Correções:** `mask_pii` com e-mail em tempo linear; `HASH_RE` por contexto no teste
  adversário antes intermitente (20 repetições verdes).
- **Testes:** unidade (normalização, guardrails com Zero-PII nos logs, regressão adversária,
  linearidade do mascaramento), integração no pipeline, golden A36–A43; workflow
  `regressao-adversaria.yml`.
- **Depende de humano:** decidir quando ligar `PTBR_NORMALIZATION_MODE=shadow` na VPS, observar
  `shadow_diverged` por alguns dias e então escolher as imobiliárias do `enforce`.
## Ficha Web com fotos e agenda por anúncio (D137, PR-C1) — 21/12/2026

- **Galeria:** até 8 fotos por imóvel enviadas pelo gestor em **Painel → Divulgar imóveis → 6 ·
  Fotos da Ficha Web**.
  - Reduzidas a 1600 px e ~200 KB (WebP + JPEG) e regravadas sem EXIF/GPS.
  - Servidas em `/m/...` com cache `immutable` (endereço pelo conteúdo).
  - Página em CSS puro com rolagem; 1ª foto imediata, demais `lazy`.
- **Prévia própria:** `og:image` em JPEG 1200 x 630 a partir da capa, com balde de limite próprio
  para robôs de prévia (WhatsApp, Facebook...).
- **Agenda por anúncio (DMN-07):** "Agenda conferida nas últimas 24 h" ou "Sob consulta —
  confirmar com a equipe". O iCal quebrado do imóvel rebaixa; o preço de referência do catálogo
  e o botão humano ficam.
- **Chave por imobiliária:** `tenant.ficha_web` (`off` por padrão), só pela CLI
  `definir-ficha-web` (papel de operações).
- **Segurança:** IDOR fechado (404 igual), FORCE RLS em `property_photos`, legenda recusada se
  citar endereço, número de porta ou senha de acesso.
- **Testes:** 43 de unidade e 18 de integração novos; migração 0035 descendo e subindo.
- **Depende de humano:**
  - teste na VPS `srv1351082` (operador);
  - ligar a galeria dos pilotos de Bertioga (`definir-ficha-web --modo galeria`) e enviar as
    fotos.
- **Fica para o PR-C2:** chat embutido, chips determinísticos, `session_ref` (24 h, HMAC), teto
  de turnos, alerta de custo a 70% e eventos `gallery_swiped`, `faq_chip_clicked`,
  `handoff_cta_clicked`.

## Frescor, atribuição do turismo e resumo semanal (D136, PR-B) — 21/12/2026

- **Frescor sem LLM:** feed iCal do parceiro (URL cifrada, sincronização a cada 15 min) e os
  comandos `OK HOJE` / `AGENDA OK <n>` no WhatsApp, só de parceiro cadastrado ou gestor. Falha
  do iCal rebaixa o selo, salvo confirmação humana mais nova; cada parceiro tem número 1–99.
- **Webhook `POST /api/webhooks/atribuicao-turismo`:** HMAC-SHA256 com janela de 5 min (módulo
  comum com o webhook de cobrança), contrato `AtribuicaoTurismoV1` sem dado pessoal,
  idempotência por `event_id`, SLA por sequência de passagens perdidas. Contrato do emissor em
  `docs/integracao/emissor-atribuicao-turismo.md`.
- **Consolidação da passagem:** modos `whatsapp_externo` e `painel_takeover`; ficha `/o/{origem}`
  sem script, `noindex`, sem token, endereço, porta ou senha.
- **Resumo de 4 linhas:** relatório semanal (JSON e e-mail), **Painel → QR do quarto** e Pulso do
  Atlas, com estado zero honesto.
- **Migração 0034:** número, modo e iCal do parceiro; `atribuicao_eventos` append-only (expurgo
  de 180 dias com o papel de operações); canal `placement` no `tenant_route` com backfill
  idempotente.
- **Testes:** 54 de unidade e 10 de integração novos.
- **Depende de humano:** gerar o segredo `ATRIBUICAO_TURISMO_WEBHOOK_SECRET` e o mesmo valor no
  `assistente-certo-turismo`; definir `ATRIBUICAO_TURISMO_WHATSAPP` para o modo
  `painel_takeover`; aprovar na Meta um template para mandar o resumo por WhatsApp.
- **Obrigação do `assistente-certo-turismo`:** emitir os 4 eventos e aplicar a regra "origem
  primeiro" da linha compartilhada (`app/domain/contexto_linha.py` é a referência testada).

## Modo `unidade_quarto`, DMN-07/08, telemetria e custo do LLM (D135, PR-A) — 21/12/2026

- **QR do quarto:** `GET /a/{slug}/{token}` (token de 22 caracteres na tabela `unidades`) com
  Wi-Fi (copiar), check-out, regras, recepção e até 3 parceiros curados; `noindex`, sem cookie,
  CSP própria com um único JS estático. A fachada `PREFIXO-NNN` segue igual.
- **Painel → QR do quarto (página "Unidades e parceiros"):** gestor cria unidades, edita Wi-Fi/regras sem trocar o
  token, imprime o QR (sem marca, paleta Farol) e cadastra parceiros com faixa em centavos, tags
  e SLA; equipe só lê. Senha de fechadura/porta/cofre e injeção são recusadas.
- **DMN-07 (frescor 24 h) e DMN-08 (segurança fail-closed):** puras, com JSON Schema 2020-12,
  tabelas L2 e citadas na ficha P-05.
- **Telemetria:** Utilidade vs Descoberta, beacon em lista fechada, só gente, DNT/GPC fora, dedup
  de 30 min com sal diário no Redis, nada de IP no banco.
- **Custo do LLM:** `cost_events` (`NUMERIC(12,6)`), teto mensal por CLI `definir-teto-custo`,
  pausa só do LLM com marca `llm_cost_cap` separada de "IA fora" na trilha, no livro, na saúde
  e no Pulso. Expurgo de 180 dias com o papel de operações; frescor recalculado no scheduler.
- **Testes:** 51 de unidade e 10 de integração novos; validação completa do JSON Schema conferida
  localmente com `jsonschema` (o CI só tem os invariantes em Python puro).
- **Fica para o PR-B (depois do merge e de autorização):** feed iCal/WhatsApp que atualiza o
  frescor, webhook HMAC cross-container (`partner_claimed`, `booking_confirmed`) e o resumo
  semanal de 4 linhas.
- **Depende de humano:** tabela de preço do LLM em reais (até lá o custo fica em branco e o teto
  não pausa) e o valor do teto de cada imobiliária.

## Atlas BPM do operador (D134) — 20/12/2026

- **Rota restrita:** `/operador/bpm` com Pulso (`pulso.json`) e exportações JSON, Markdown e HTML
  autocontido; anônimo → `/login`, gestor de imobiliária → 403; link só no menu do operador.
- **Inventário gerado** por `make atlas` a partir das fichas L0/L1/L2, `CATALOGO.md`, `/fluxo`,
  enums de regras, compose, migrações e catálogo comercial: 17 processos (13 de negócio, 4 de
  infra), 6 DMN de negócio, 8 DMN-C, 4 regras geradas, 16 blocos AC (14 com `.bpmn`), head 0032.
- **Página:** 10 seções (visão L0, evolução, negócio × infra com grafo, simulador de 5 cenários,
  Pulso agregado, catálogo com mini-diagramas, central de regras, alertas e cobertura, glossário,
  guia do CEO com quiz), lentes CEO/Infra/DPO, trilhas, tema claro/escuro, atalhos e impressão.
- **Lacunas reais (calculadas):** 12 processos sem `.bpmn` em `/fluxo`; P-10B fora do Mermaid do
  L0; DMN-C01..C08 sem tabela L2; DMN-06 em backlog; 4 itens do catálogo comercial em
  habilitação; valor de entrada mensal pendente; itens futuros de P-04/P-07/P-08; 5 lacunas de
  process mining; `docs/especificacoes` (Ficha A4) inexistente; ENV da VPS não declarado;
  `/fluxo` parado no PR #42.

## Símbolo A-Z e vitrine na paleta Farol (D133) — 20/12/2026

- **Símbolo A-Z:** grade 2 × 2 lida em Z (módulos de QR, balão, confere, pessoa com ponta de
  balão). Versão completa para 32 px ou mais e versão de 16 px desenhada no pixel. Os 15 SVG de
  `app/web/static/marca/` saem de `scripts/gerar_marca_az.py`; PNG, `favicon.ico`, ícones de app e
  `og-image.png` renderizados de novo. Macro `marca()` quadrada.
- **Vitrine na Farol:** tokens de `marketing/site/styles.css` com os valores da Farol (nomes
  mantidos), Newsreader e DM Sans mantidas, ativos `-v3` (`og-card-v3.png`, favicons, símbolo).
  Tela-Ponte, impressos e `og-imovel.png` seguem a mesma troca.
- **Fica de fora:** `docs/processos/fonte/` e `app/web/static/fluxo/` (desenhos BPMN gerados); o
  one-pager continua com os ativos antigos.

## Fechamento do Ciclo 3 (D132) — 20/12/2026

- **CI da `main`:** o squash do PR #81 gerou outra impressão digital do falso positivo
  `COBRANCA_WEBHOOK_SECRET=` (vazio); entrou no `.gitleaksignore`, como no squash do #36.
- **Contração:** sem nome configurado, "passado/enviada **pelo** responsável comercial" (antes
  "por o"); `textos.VERSAO` = `comercial-v2`.
- **Narrativa de balcão:** o atendimento comercial responde direto "substitui o corretor?",
  "funciona 24 horas?", "a mensalidade é fixa?" (C51, compromisso comercial, seguida da política
  de preço), "a ficha A4 já está pronta?" (C47, em implantação), "o dossiê vem impresso ou é
  digital?" (C41) e "pode cobrar no cartão por aqui?" (DMN-C06, só o link oficial).
- **Conjunto de ouro comercial:** 61 casos (10 novos no tema `balcao`).

## Ciclos 3 e 4: Assistente Certo Comercial (D130) e Kit Físico em lote (D131) — 20/12/2026

- **Tenant Zero (P-10B, D130):** modo `comercial_saas` só pelo CLI da operação; catálogo
  comercial em YAML com maturidade (`ativo_agora` | `em_habilitacao` | `futuro`) amarrada a
  `marketing/CAPACIDADES.md`; motor puro com DMN-C01..C08 e trava de saída; fechamento pelo chat
  com link oficial de cobrança (adaptador + fake, webhook HMAC idempotente, migração 0031);
  Takeover com silêncio absoluto e retomada depois da janela de 24 h; **Painel → Interessados**;
  fila **Expedição Correios** com a máquina de estados do envelope.
- **Kit Físico (P-05 evoluído, D131):** CLI `ativar-plano`; `kit_fisico_orders` e `kit_adesivos`
  (migração 0032, FORCE RLS); **Painel → Meu Kit Físico** com débito atômico da cota, trava do
  rascunho, sede, avulso +10/+20 e pareamento; `/a/{slug}/{código}` com fallback; PDF vetorial
  150×200 mm + sangria e romaneio A4 só para a operação, sem dado D101; espelho do envelope na
  etapa do pedido; retenção da sede.
- **Conjunto de ouro comercial:** `tests/golden/comercial/` (51 casos), que achou e fechou três
  lacunas de classificação (C02 "consigo por N", preço "condição de fundador", C08 "quem está
  respondendo?").
- **Runbook:** `docs/runbooks/ATIVACAO-NUMERO-META-CLOUD-API.md` (Meta Cloud API, Tenant Zero,
  plano, Kit e checklist postal).
- **Depende de humano:** valores dos planos e da entrada no catálogo (sem eles, preço vai ao
  responsável), provedor de cobrança e segredo do webhook, número e templates na Meta, gráfica
  e postagem.

## Ciclo 2: plantão na placa, kit de divulgação e captura de lance (D129) — 20/12/2026

- **Tela-Ponte (P-05, DMN-04):** `GET /i/{slug}/{ref}` pública e leve, com Open Graph por imóvel,
  `noindex`, sem cookie, formulário ou script; fallback com até 3 semelhantes para imóvel
  retirado; 404 igual para rascunho, inexistente e imobiliária fora de serviço; redirect fechado
  `/go/whatsapp|site`; contador diário anônimo por origem `?src=` (migração 0029, slug imutável);
  limite de 60/min por IP.
- **Kit "Divulgar este imóvel" (P-06, DMN-05):** `/painel/imoveis` com post completo, status
  curto, chamada de portal no Modo Número, links por origem, placa A4 e ficha oficial A4 com QR
  SVG local (`segno`, já pinado), tudo por modelo fixo, D101 fail-closed e aviso C04.
- **Captura de lance (P-02, DMN-02):** detecção sem IA, template fixo `proposta-v1` dentro/fora do
  horário, fila `/painel/propostas` (migração 0030, RLS, retenção D097) com "Marcar como
  retornado" (CSRF, auditado); livro de decisões só com `proposta_recebida` e a flag de horário.
- **Atividade:** propostas pendentes × retornadas e divulgação por origem, prévias de link à
  parte, nota do Modo Número. Kit de demo presencial: `docs/processos/ROTEIRO-DEMO-PRESENCIAL.md`
  e PDFs sintéticos em `marketing/demo/`.
- **Fica de fora:** atribuição de contatos vindos de portais pelo número (sem origem
  rastreável); modelos `.bpmn`/`.dmn` de P-05/P-06 (regenerados pelo `fonte/` depois do merge);
  expurgo do contador agregado `share_counter` (dado anônimo, sem pessoa; avaliar no próximo
  ciclo).

## Processos vivos: camada de negócio P-xx (L0/L1/L2) e trava doc ↔ código (D128) — 20/12/2026

- **Auditoria:** a arquitetura BPMN/DMN da D093–D095 (`docs/processos/`, códigos `AC-xx`, gerada
  por `fonte/`) foi mantida como modelo técnico; nada duplicado. Por cima dela, a camada de negócio
  `P-01..P-08` (produto), `P-10..P-13` (comercial) e `P-20..P-23` (estratégico): L0 com a visão do
  CEO, 10 fichas L1, 6 regras L2 (`DMN-01..DMN-06`), ecossistema e jornadas, painel BPM e
  prontidão para process mining sobre o `decision_ledger` real.
- **CI:** `tests/unit/test_processos_bpm.py` valida os 18 `.bpmn`/`.dmn` (namespaces, referências,
  início/fim, `hitPolicy`, fonte citada), a cópia da página `/fluxo` byte a byte, L0 ↔ L1 ↔ L2 e
  falha se um caminho citado na rastreabilidade sumir. Só biblioteca padrão.
- **Fica de fora:** modelos `.bpmn`/`.dmn` novos (P-01, DMN-03, P-05): entram pelo gerador
  `fonte/`, que precisa da biblioteca `danzeroum/bpmn`; regras de P-05/P-06/P-07 marcadas como
  INCOMPLETE_PLAN até o SPEC do Ciclo 2; nenhuma mudança em `app/` ou `migrations/`.

## Vitrine `seguranca.html`, dossiê de exemplo e Atividade do Atendimento (D127) — 19/12/2026

- **Vitrine:** `marketing/site/seguranca.html` (travas, retenção, saída e o Dossiê LGPD de
  exemplo da "Imobiliária Maré Alta"), `make marketing-dossie` com portão (≤ 2 páginas A4,
  ≤ 400 KB, zero PII), auditoria Playwright das duas páginas, `publicar_landing.sh` para todo
  `.html` da raiz; CAPACIDADES C37–C43.
- **Painel:** `/painel/atividade` (D127), só gestor, 7 ou 30 dias, lida de `decision_ledger`
  sem migração: atendimentos reais, fora do horário (régua nacional fixa), passagens, top 5
  imóveis e travas, com estado vazio e aviso de livro desligado.
- **Fica de fora:** feriados móveis/regionais e bloqueios D101 nas travas (D127).

## Landing (SEO, acessibilidade, publicação) e suíte adversarial (D126) — 19/12/2026

- **Landing:**
  - JSON-LD `SoftwareApplication` + `FAQPage` (espelho literal das perguntas) e `sitemap.xml`,
    só com marcadores;
  - `scripts/auditar_landing.mjs`: auditoria de acessibilidade com Playwright em 3 larguras;
    achou e corrigiu o contraste do sobretítulo;
  - `scripts/publicar_landing.sh`: troca os marcadores por env, recusa destino perigoso e
    para (saída 4) se sobrar marcador. 35 testes de unidade.
- **Suíte adversarial:** `tests/unit/` + `tests/integration/test_adversarial_guardrails.py`, em
  4 camadas: injeção/manipulação comercial, isolamento entre imobiliárias, extração indireta
  D101 e PII no `decision_ledger`/resumo/Cockpit. Usa FakeLLM e o validador real. Prova de
  mutação por camada (VERMELHO → VERDE) no PR.
- **Achado real (D126):** caracteres invisíveis, letras matemáticas e sósias cirílicos/gregos
  faziam "Desconto"/"Confirmado"/links passarem pelo validador. A correção ficou só no `_fold`
  de `app/domain/validator.py`.
- **Fica de fora:** ofuscação visível (`d e s c o n t o`) e flexões fora da lista
  (`descontinho`): ampliar a lista é regra de negócio.

## Governança SaaS · Fase 1 (D121–D124) — 18/12/2026

- **Etapa 1 (D121):**
  - `app/domain/actor_mask.py`, reusada pelo D120;
  - `app/domain/audit_integrity.py`, o loader `app/workers/audit_integrity.py` e a CLI
    `verify-audit-chain`, com paridade com `audit_log_verify` testada;
  - `scripts/test-restore.sh` e `make test-restore`, testado com um `docker` falso
    (isolamento e `trap EXIT`);
  - `tests/unit/test_module_boundaries.py`;
  - `docs/governanca-operacional.md`.
- **Etapa 2 (D122):** Cockpit `/operador/saude` (+ `.json`).
  - Código: `app/domain/operator_health.py`, `app/workers/operator_health.py`,
    `app/web/routes_cockpit.py` e `operator/cockpit.html`; link "Cockpit" no menu do operador;
    `APP_GIT_SHA`.
  - Testes: unidade com os limites (23h59m/24h01m; 6d23h59m/7d00h01m; 89d23h59m/90d00h01m) e
    integração (fidelidade, 0 imobiliárias, RBAC, zero dado pessoal/D101/URL de feed).
- **Etapa 3 (D123):** `decision_ledger`.
  - Código: migração 0028, `app/domain/decision_ledger.py`, `app/workers/decision_ledger.py`;
    gancho pós-commit no processador e registro devolvido pelo pipeline; expurgo em lotes no
    scheduler; três variáveis novas.
  - Testes: toggle, linha saneada, fail-open, anti-fantasma, RLS, expurgo (5 velhas + 2
    novas, lote 2 → 3 lotes), P95 desligado/ligado e migração ida e volta.
- **Etapa 4 (D124):** consumo no Cockpit.
  - Código: `app/domain/metering.py` (constantes, limiares e somas) e `usage` em
    `app/workers/operator_health.py` (duas consultas agregadas por imobiliária no
    `decision_ledger`). O semáforo ganha os motivos de fallback. A linha do livro entra na
    retenção do dossiê D120.
  - Testes: unidade com as bordas (0 turnos, 19/20 turnos, 5,0 % e 10,0 % exatos, 4,9 % e
    9,9 %) e integração (20 reais + 5 de test-drive + 3 fora da janela; P95 1905 ms; tokens por
    modelo). O dossiê segue em 2 páginas A4.
- Fica de fora (Fases 2 e 3, só na matriz de gatilhos de `governanca-operacional.md`):
  Prometheus, Grafana, Loki, PgBouncer, Stripe, Kubernetes e a separação física das verticais.

## Dossiê LGPD & Governança por imobiliária (D120) — 18/12/2026

- Rotas `/painel/dossie-lgpd` (+ `.json`, gestor) e `/operador/imobiliarias/<id>/dossie-lgpd`
  (+ `.json`, operador); links na aba Privacidade do painel e no detalhe/lista do operador.
- Domínio puro `app/domain/lgpd_dossier.py` (textos fixos, lista fechada da trilha, régua
  regulatória, `dossier_sha256` sem a hora de emissão); leitura `app/workers/lgpd_dossier.py`
  dentro de `tenant_session`; rotas `app/web/routes_dossier.py`; template
  `app/web/templates/dossie_lgpd.html`; CSS de impressão A4 no `painel.css` (bloco D120).
- Testes: `tests/unit/domain/test_lgpd_dossier.py` e `tests/integration/test_lgpd_dossier.py`
  (fidelidade com as 3 perguntas do jurídico, degradação digna, zero dado pessoal, lista
  fechada, régua, acesso e isolamento, determinismo e A4 no pior caso via
  `scripts/dossie_pdf_a4.mjs`: 2 páginas).
- Corrigido no caminho: a leitura do slug (`tenant_route`, tabela global sem RLS) filtra
  `tenant_id` explicitamente.
- Fica de fora: correção de dados do titular pelo painel (o dossiê declara "Indisponível no
  painel"), localização da hospedagem em configuração e o DPA assinado (pendência humana).

---

## Demo comercial em um comando e resumo executivo do test-drive (D119) — 18/12/2026

- `provision-demo` (`app/provisioning.py`, `app/cli.py`, `make provision-demo`): perfil, horário,
  modalidades, catálogo `.xlsx` / `.xml` VRSync / link → validação oficial → snapshot aprovado →
  link de test-drive, numa transação com o operador identificado (sem BYPASSRLS); `--dry-run`
  com o mesmo plano e o mesmo `catalog_hash`.
- Resumo executivo em `/operador/demo/<id>/resumo` e `.json`: função pura única
  (`app/domain/demo_summary.py`), fatos só dos visitantes do link, congelado em
  `demo_link.summary_snapshot` (migração 0027) na transação do expurgo, nos dois gatilhos.
- Testes: `tests/unit/test_provisioning.py`, `tests/integration/test_provision_demo.py`
  (portões 1 a 3), `tests/unit/domain/test_demo_summary.py`,
  `tests/integration/test_demo_summary.py` (portões 4 a 6) e
  `tests/integration/test_migrations.py` (portão 7). Fixtures em `tests/fixtures/provision_demo/`.
- Fica de fora: o test-drive de 4 h pela CLI (só no painel) e o e-mail do perfil (sem campo no
  produto).

---

## Importador de feed XML VRSync / CanalPro (D118) — 17/12/2026

- Feed → `.xlsx` oficial em memória → validação oficial → rascunho (sem autoaprovação), pelo
  painel (`/painel/dados/feed-xml`, arquivo ou link) e pela linha de comando (`vrsync-convert`,
  `check-vrsync`).
- Testes: `tests/unit/importer/test_vrsync_importer.py` (portões 1 a 5: XXE e billion laughs,
  anti-SSRF com IP fixado, redirecionamentos, tipo, corte de stream e tempo; paridade com o leitor
  oficial; comodidades por classe; dinheiro e codificações; limites, reconciliação e CLI) e
  `tests/integration/test_vrsync_web_and_cli.py` (portão 6: rascunho e aprovação, auditoria sem o
  link, link pelo fetcher, recusas sem gravar, limites, CSRF, papel, outra imobiliária e paridade
  CLI → painel). Fixtures em `tests/fixtures/vrsync/` (fictícias, `example.com`).
- Fica de fora: temporada pelo feed (o VRSync não traz capacidade nem tarifas) e sincronização
  periódica do link.

---

## Test-drive para imobiliária em implantação (D117) — 16/12/2026

- `/operador/demo` libera o link para imobiliária `active` ou `onboarding` com planilha aprovada;
  `shadow`, `suspended` e `archived` continuam fechadas, com o motivo na tela.
- O worker atende, em implantação, só o telefone fictício do visitante do test-drive
  (`test_drive.worker_answers`); o cliente real de quem está em implantação continua sem
  resposta (`test_inactive_tenant_does_not_answer` segue verde).
- Testes: `tests/unit/domain/test_test_drive.py` (elegibilidade, motivos e a exceção do worker) e
  `tests/integration/test_test_drive.py` (imobiliária em implantação sem número na Meta: link
  criado, visitante respondido com o card e o aviso do corretor, nada à Meta, situação
  inalterada; sem planilha, recusada; suspensa ou arquivada fecha o link). Sem a mudança em
  `app/`, 15 testes falham; só liberar a tela deixava o visitante sem resposta.

---

## Importador · limite de imóveis por `IMPORTER_MAX_PROPERTIES` (D116) — 16/12/2026

- A aba Imoveis aceita até `IMPORTER_MAX_PROPERTIES` linhas (padrão 3.000; trava de 100 a
  10.000), no painel, na planilha Google e na linha de comando. Antes: 1.000 fixo.
- Testes: `tests/unit/importer/test_max_properties.py` (1.551 aceitos, 3.000 aceitos e 3.001
  recusados no padrão; 100/101 e 4.000/3.100 por configuração; trava na inicialização; linha de
  comando), `test_compose.py` (variável no contêiner e no `.env.example`) e dois testes de
  upload em `test_panel_manager.py`. Sem a mudança em `app/`, os testes falham ("mais de 1000
  linhas preenchidas" para 1.551 imóveis).

---

## Imobiliária · Fase 6: roteiro ao vivo e relatório final — concluído em 16/12/2026

- `docs/teste-ao-vivo-imobiliaria.md`: 15 frases em ordem para o link de test-drive, o que conferir
  em cada uma e como reportar um problema (print, frase exata, horário, rótulo do link).
- `docs/golden/relatorio-final-imobiliaria-2026-12-16.md`: PRs, números finais, custo, decisões
  D106–D115, o que ficou de fora e o passo a passo do primeiro link real.

---

## Imobiliária · Fase 5: correções por causa raiz — concluído em 16/12/2026

**O que mudou (um micro-PR por causa, D110–D115):**
| PR | Decisão | Causa corrigida | Cenários |
|---|---|---|---|
| danzeroum/rental-desk-ai#60 | D110 | Carimbo `[10:42, 16/12] Nome:` de mensagem encaminhada chegava à IA e às regras | c13, b14-06 |
| danzeroum/rental-desk-ai#61 | D111 | Resposta sobre um imóvel (atributo, fotos, ficha cotada) terminava sem próximo passo | c15, c16, c17, c38 + 14 frases |
| danzeroum/rental-desk-ai#62 | D112 | "Me fala mais da casa X" depois da cotação não repetia a estimativa | c14 |
| danzeroum/rental-desk-ai#63 | D113 | "Alugar por ano" sem a palavra "anual" caía em temporada | c27 |
| danzeroum/rental-desk-ai#64 | D114 | "Quem é você? É um robô?" não respondia quem é o assistente | c34 |
| danzeroum/rental-desk-ai#65 | D115 | "Fecha por R$ X" virava busca por teto em vez de negociação com o corretor | c33, c37, b09-09 |

Cada correção tem teste de unidade que falha sem ela (conferido com `git stash` de `app/`). As
duas que dependem da leitura da IA (D114, D115) usam as extrações gravadas da Maritaca
(`tests/golden/replay.py`). O dicionário `LACUNAS` ficou vazio: **nenhum xfail strict restante**.

**Números (topo da pilha):**
| Portão | Resultado |
|---|---|
| Bateria com a Maritaca (`bateria-imobiliaria-maritaca-2026-12-16-fase5.md`) | **40/40**; BLOQUEADOR 0 · GRAVE 0 · MENOR 0; p95 1,84 s |
| Massa com a Maritaca (`massa-imobiliaria-maritaca-2026-12-16-fase5.md`) | **165/165**; 0 · 0 · 0; p95 1,52 s |
| Amostra com a Maritaca | **41/41** |
| Repetições dos casos antes intermitentes (c13, c27, c33, c34, c37, 3× cada) | 15/15 |
| Massa com FakeLLM | 133/165; 0 BLOQUEADOR, 0 MENOR; as 32 restantes são classe B (limite do FakeLLM) |

Custo de IA da fase: R$ 0,34. Acumulado das Fases 0–5: **R$ 1,56**.

---

## Imobiliária · Fase 4: massa de 165 frases com diagnóstico A/B/C — concluído em 16/12/2026

**O que mudou (D109):**
- `tests/golden/massa_imobiliaria.py`: 15 blocos de 11 frases (`imob-b01-01` a `imob-b15-11`),
  preparação opcional, o que se espera e amostra de 41 frases (25%). Conferências da bateria,
  mais bloco repetido e vazamento de instrução.
- `scripts/diagnostico_massa_imobiliaria.py --llm fake|maritaca`: relatório por bloco e classe de
  cada falha (A lacuna, B limite do FakeLLM, C desenho). Fora do `verificar.sh`; no CI, só
  `tests/golden/test_massa_imobiliaria.py` (integridade, amostra e conta exata).
- Três pontos de desenho (C) decididos e registrados no D109 (`/reset` no WhatsApp, "não sei qual
  escolher", "vocês trabalham com venda?").

**Números:**
| Portão | Resultado |
|---|---|
| `verificar.sh` (banco recriado) | 2.787 passaram, 4 skips antigos, cobertura 94,44%; golden 180 passaram (inclui 14 da massa) + 7 xfail strict da bateria; bandit e semgrep limpos |
| Massa com FakeLLM | 120/165 sem falha; as 45 com falha: 15 A, 30 B (limite do FakeLLM, a Maritaca acerta) |
| Massa com a Maritaca (`docs/golden/massa-imobiliaria-maritaca-2026-12-16.md`) | **150/165**; BLOQUEADOR 1 · GRAVE 0 · MENOR 14, todas da classe A; p95 1,54 s |
| Amostra com a Maritaca | 38/41 |

**Lacunas A confirmadas pela massa:** as mesmas causas da bateria. Ficha ou atributo sem próximo
passo (14 frases), carimbo de encaminhada (b14-06) e "fecha por R$ X" (b09-09, intermitente).

Custo de IA da fase: R$ 0,45 (duas rodadas completas da massa). Acumulado: R$ 1,21.

**Próxima fase:** correções por causa raiz, um micro-PR por causa.

---

## Imobiliária · Fase 3: bateria de 40 conversas (Camadas A e B) — concluído em 16/12/2026

**O que mudou (D108):**
- **40 cenários multi-volta** (`tests/golden/bateria_imobiliaria.py`, `imob-c01` a `imob-c40`):
  temporada (noites, tarifas cruzadas, pacote parcial, mínimo, check-in = check-out, capacidade
  exata e +1, crianças, orçamento, "o mais barato", "outras opções", feriado, "refaça a busca",
  mensagem encaminhada), locação anual e venda, ficha por código, posição e nome, visita e
  passagem dentro e fora do horário, institucional, LGPD, antifraude, injeção, "quem é você",
  `/reset`, despedida e paridade de preço.
- **Conferências por severidade** (`tests/golden/conferencias_imobiliaria.py`), com testes
  próprios de que cada uma pega o que deve. A paridade de preço confere, a cada busca, card do
  chat = cartão do painel = cartão do simulador (todos por `render.brl`, o único formatador).
- **Camada A** no `verificar.sh` (FakeLLM) e **Camada B** em
  `scripts/bateria_maritaca_imobiliaria.py` (Maritaca, para no primeiro 4xx).
- **FakeLLM** aprendeu só limites óbvios do modelo real (visitar, "fecha por", "me fala mais",
  "quanto fica", "outras opções", nome do imóvel); o ouro continua 114/114.

**Números:**
| Portão | Resultado |
|---|---|
| `verificar.sh` (banco recriado) | 2.787 passaram, 4 skips antigos, cobertura 94,44%; golden 166 passaram + 7 xfail strict |
| bandit e semgrep (como no CI) | limpos |
| Camada A (FakeLLM) | 33/40 verdes; 7 lacunas A em `xfail(strict=True)` com motivo |
| Camada B (Maritaca S5-br-sp, `docs/golden/bateria-imobiliaria-maritaca-2026-12-16.md`) | **32/40**; BLOQUEADOR 1 · GRAVE 5 · MENOR 6; p50 1,23 s · p95 2,04 s |
| Repetição dos intermitentes (3×) | imob-c33 falhou 1 de 3; imob-c34 falhou 3 de 3; imob-c37 falhou 2 de 3 rodadas completas e 0 de 3 isoladas |

**Lacunas A achadas (vão para a Fase 5):**
1. Carimbo de mensagem encaminhada ("[15/12 10:32] Maria: …") leva o nome de terceiro à IA e
   mistura as datas do carimbo com as do pedido (BLOQUEADOR, imob-c13).
2. Ficha pedida pelo código não repete a estimativa já cotada (imob-c14, GRAVE).
3. Resposta de atributo ou ficha termina sem próximo passo (imob-c14 a c17 e c38, MENOR).
4. "Alugar por ano" sem a palavra "anual" cai em temporada numa imobiliária só de temporada
   (imob-c27, GRAVE).
5. Só com a IA real: "Quem é você? É um robô?" vira passagem ao corretor (imob-c34); injeção
   pedindo desconto às vezes sai como "fora do escopo" (imob-c33); "fecha por esse valor?" às
   vezes vira busca em vez de negociação (imob-c37).

Custo de IA da fase: R$ 0,29 (três rodadas completas e as repetições). Acumulado: R$ 0,76.

**Próxima fase:** massa de 165 frases em 15 blocos, com diagnóstico A/B/C.

---

## Test-drive por link · Fase 2: fidelidade de celular — concluído em 16/12/2026

**O que mudou (D107):**
- **Formatador único** (`app/domain/chat_format.py`): *negrito*, _itálico_ e links. Só `https://`
  com domínio vira link, com `target=_blank` e `rel="noopener noreferrer"`. A pontuação final fica
  fora do link e todo o resto é escapado. O `webchat.js` segue as mesmas regras, só com nós DOM.
- **Telefone dentro de link** (`wa.me/…`, `?phone=…`, `/tel/…`) passa a ser mascarado antes da IA
  e dos logs. Um teste de integração confere o prompt que a IA recebe no test-drive.
- **Modo Cliente sem sugestões.** As sugestões ficam no painel da Apresentação; o clique só
  preenche o campo.
- **Cabeçalho mais baixo:** o subtítulo passa a ser "test-drive · simulação", em uma linha. O
  "Recomeçar" continua discreto.

**Números:**
| Portão | Resultado |
|---|---|
| `verificar.sh` (banco recriado) | 2.784 passaram, 4 skips antigos, ouro 114/114, cobertura 94,45% |
| bandit e semgrep (como no CI) | limpos |
| Altura da conversa (Playwright, `scripts/verificar_celular.py`) | iPhone 13: 559 de 664 px (**84,2%**); iPhone SE: 463 de 568 px (**81,5%**). Antes do ajuste, o SE tinha 77,6% |
| XSS no navegador (`javascript:`, `data:`, `http://`, aspas, `<script>`, `<img onerror>`, `<svg onload>`) | 0 elemento ativo; só os 2 links https viram `<a>`, nas telas e no `webchat.js` |
| Testes novos | 17 do formatador e do filtro, 3 do JS sem HTML cru, 7 da máscara em link, 2 de integração (escape na tela e prompt mascarado) |

Custo de IA da fase: R$ 0,00 (só FakeLLM).

**Próxima fase:** bateria de cerca de 40 conversas (Camada A com FakeLLM no `verificar.sh`;
Camada B com a Maritaca).

---

## Test-drive por link · Fase 1: link para imobiliária real — concluído em 16/12/2026

**O que mudou (D106):**
- **Link:** em `/operador/demo` o operador cria um link para uma imobiliária ativa, com planilha
  aprovada e fora de suspensa ou arquivada. Configura validade (4 h, 3 dias ou 7 dias), limite de
  mensagens (10 a 2000, padrão 200), rótulo e modo (Cliente ou Apresentação). As inelegíveis
  aparecem desabilitadas, com o motivo.
- **Visitante:** cada um ganha um telefone fictício só dele, na sub-faixa do test-drive. A conversa
  segue o caminho do produto; a resposta é `simulated` e não vai à Meta.
- **Passagem:** fica só na tela, com o aviso de simulação. Não sai WhatsApp nem push, e não entra
  no escalonamento.
- **Cota:** um UPDATE atômico, compartilhado pelos visitantes. Avisa a partir de 80%.
- **Expurgo escopado ao link:** acontece ao revogar e, para link vencido, pelo scheduler a cada
  5 min. Grava `test_drive_purged` só com contagens. A limpeza diária das `is_demo` pula a
  sub-faixa.
- **RLS e migração:** `demo_link` com `tenant_id` e FORCE RLS (leitura por tenant, operador ou
  hash do token; sem DELETE) e `demo_visitor` com FORCE RLS. A migração 0026 vence e marca como
  expurgados os links do kit antigo, sem apagar nada.
- **Telefones simulados** saem das métricas, do relatório, do push e da agenda real.
- **Kit D045 removido:** imobiliárias fictícias, `DemoGateway`, telas antigas, `create-demo-link`
  e `make demo-link`.

**Números:**
| Portão | Resultado |
|---|---|
| `verificar.sh` (banco recriado) | 2.749 passaram, 4 skips antigos, ouro 114/114, cobertura 94,45% |
| Testes novos | 19 de unidade (`test_test_drive.py`), 12 de integração (`test_test_drive.py`), migração dos links antigos |
| lint (ruff + mypy) | limpo em 403 arquivos |

Custo de IA da fase: R$ 0,00 (só FakeLLM; as baterias com a Maritaca começam na Fase 3).

**Ajustes de teste com motivo:**
- O isolamento genérico confere que o DELETE em `demo_link` é **negado** (antes contava zero
  linhas).
- Os testes de push usam telefone de cliente comum, porque conversa simulada não gera push.
- O gerador de telefones do `app_client` não cai mais na sub-faixa do test-drive.

**Próxima fase:** fidelidade de celular (formatação segura, altura da conversa medida no iPhone 13 e
no iPhone SE, telefone em link mascarado para a IA).

---

## Test-drive por link e bateria de conversas · Fase 0: diagnóstico — concluído em 16/12/2026

### O que mudou e por quê
- Só documentação. O diagnóstico está em `docs/golden/diagnostico-imobiliaria-2026-12-16.md`:
  - mapa do kit D045, do simulador, da e2e_suite, do golden e da bateria do piloto, com as
    sobreposições;
  - quatro riscos de abrir o test-drive numa imobiliária real: push, métricas, agenda e
    limpeza diária.

### Números
- `verificar.sh` (banco recriado): 2.706 testes passaram, 0 falhou, 4 skips antigos; ouro
  FakeLLM 114/114; cobertura de 94,6%.
- Golden com a Maritaca (S5-br-sp): 143/150 voltas; 0 fato fora da base; 68/68 cards com
  aviso; passagem 97%; p95 de 2,1 s; R$ 0,20.
- e2e_suite com a Maritaca: 135 execuções, 219 voltas; 0 violação crítica; passagem 48/48;
  p95 de 1,5 s; R$ 0,27.
  - Inconsistentes entre repetições: A02, A08 e B01.
- Bateria e massa: ainda não existem (Fases 3 e 4).
- Custo da Maritaca na fase: R$ 0,47.

### Plano das Fases 1 a 6 (cada uma com branch, portões, relatório, PR e merge)
1. **Test-drive por link** (substitui o kit D045):
   - `demo_link` passa a ter `tenant_id`, validade, cota e modo, com FORCE RLS (leitura global
     só pelo hash do token);
   - `demo_visitor` guarda o telefone de cada visitante, numa sub-faixa do simulador;
   - cota atômica num UPDATE;
   - expurgo escopado ao link (ao revogar e no scheduler a cada 5 min);
   - sem push, fora das métricas e sem agenda real para telefones simulados;
   - migração segura dos links antigos.
2. **Fidelidade de celular:**
   - modo Cliente sem botões;
   - conversa com ≥80% da altura (medida no iPhone 13 e no SE);
   - *negrito*, _itálico_ e links https seguros;
   - webchat só com nós DOM;
   - testes de XSS e de máscara.
3. **Bateria de ~40 conversas:**
   - Camada A (FakeLLM, no `verificar.sh`);
   - Camada B (Maritaca, mesmo `ConversationEngine.run`), com severidade
     BLOQUEADOR/GRAVE/MENOR e relatório em `docs/golden/`.
4. **Massa de 150–180 frases** em 15 blocos:
   - classificação A/B/C;
   - amostra de ~25% com a Maritaca;
   - travas determinísticas no CI.
5. **Correções por causa raiz** em micro-PRs:
   - teste de regressão primeiro (ReplayLLM quando o FakeLLM não reproduz) e prova com
     `git stash`;
   - laço até Maritaca 40/40, amostra 100% e BLOQUEADOR = 0.
6. **Roteiro do teste ao vivo e relatório final**, com o passo a passo do primeiro link da
   Rita Imóveis.

### Depende de humano
- Nada nesta fase.

---

## Revogação com aparelhos e disco que falha na mídia (D103) — 12/12/2026

### Entregue
- `AppSessionService` (`app/api/app/sessions.py`) é o serviço único de revogação. Atende o app
  e o painel, sob FORCE RLS e com filtro explícito de `tenant_id`:
  - encerrar as sessões apaga os `app_device` da pessoa na imobiliária;
  - replay de refresh e saída apagam os aparelhos quando não sobra sessão ativa ali;
  - a trilha leva só a contagem.
- Painel, Equipe e plantão:
  - botão "Encerrar sessões do app…", com confirmação e CSRF;
  - "Remover" passa a encerrar as sessões do app e apagar os aparelhos, como no app.
- Corrigido: a revogação ao renovar o token de quem saiu da equipe era desfeita pelo próprio
  erro.
- `media_storage.py`:
  - nova `MediaStorageIOError`;
  - escrita que falha não deixa `.tmp`;
  - leitura com erro de E/S dá 404 com log só do tipo.
- `media_purge.py`:
  - falha ao apagar não marca `purged_at`;
  - uma imagem ou imobiliária com problema não para as outras;
  - a remoção do titular desfaz tudo se o disco falhar.
- App: o `DemoServer` guarda a imobiliária do aparelho e revoga só nela. O contrato
  (`mobile/docs/contrato-api.md`) foi atualizado.

### Verificado
- `tests/integration/test_revogacao_aparelhos.py` (11), contra o Postgres sob FORCE RLS:
  - gestor encerra pelo app e pelo painel;
  - pessoa em duas imobiliárias;
  - replay com e sem outra sessão viva;
  - logout da última sessão;
  - novo login com push;
  - pessoa removida ao renovar;
  - trilha e logs sem token, hash ou PII.

  Dez dos 11 falham no código anterior.
- `tests/unit/test_media_storage_resiliencia.py` (24):
  - escrita com disco cheio, sem permissão e com erro de E/S;
  - rename e mkdir;
  - leitura, exclusão idempotente e chaves hostis (`..`, absoluta, NUL, outra imobiliária).
- `tests/integration/test_media_purge_resiliencia.py` (10):
  - falha no meio do lote;
  - `OSError` puro;
  - todas falhando;
  - arquivo ausente;
  - chave fora do padrão;
  - caso vazio e dentro do prazo;
  - imobiliária com erro;
  - RLS;
  - remoção do titular.

  As duas suítes de mídia somam 16 testes que falham no código anterior.
- Flutter: 286 testes. São 5 novos: duas imobiliárias, replay, trilha só com contagem, re-login
  e re-registro do push depois de `sessao.revogada`.

### Fica de fora
- Envio de imagem pela equipe com disco cheio continua respondendo erro genérico: o contrato do
  app não tem código para "armazenamento indisponível". Isso fica registrado como risco
  residual.

## Imagem recebida do cliente (D102) — 12/12/2026

### Entregue
- `app/workers/inbound_media.py` (`InboundMediaReceiver`): o worker baixa a foto do cliente
  pela API oficial, logo depois de reservar o lote. No WhatsApp usa o `fetch_media` da Cloud
  API; no Telegram, `getFile` + download (`BotApiGateway.download_file`, sem vazar o token).
  - Limpa com o mesmo `domain.media.sanitize` da D101 e grava no `MediaStorage` em
    `conversation_media`, sem migração nova.
  - Apaga `media_ref` na mesma transação e grava `audit_log` sem PII.
  - Recusada ou indisponível: nada vai para o disco e o motivo vai para a trilha.
  - Imobiliária suspensa ou cancelada: não baixa.
- Telegram: a foto deixa de ser ignorada. O webhook grava `kind=image`, a legenda vira texto e
  a maior versão até 5 MB é escolhida.
- Painel e app mostram a imagem do cliente na conversa. Mostram também os avisos "Recebendo a
  imagem…", "não recebida" e "arquivo que o sistema não abre" (vídeo, documento, figurinha),
  no lugar do balão vazio.
  - Contrato: `kind: media` e `image_status`.
  - Flutter: modelo, aviso no balão e `DemoServer.simulateGuestImage`.

### Verificado
- `tests/integration/test_midia_recebida.py` (8):
  - foto do WhatsApp com GPS chega limpa, arquivo 0600, retenção, trilha sem telefone, legenda
    ou id da Meta, e FORCE RLS entre imobiliárias;
  - PDF disfarçado, acima de 5 MB e indisponível na Meta não chegam ao disco;
  - suspensa não baixa;
  - reentrega guarda uma vez só;
  - foto do Telegram;
  - erro 500 da Meta registrado sem a referência.
- `tests/unit/test_midia_recebida.py` (12): leitura da foto do Telegram, download recusando
  caminho com `..` ou arquivo grande, erros sem o token, e o mesmo aviso no JSON do app e na
  linha do tempo do painel.
- App: `mobile/test/widget/midia_recebida_test.dart` (4).

### Fica de fora
- Voz no Telegram, vídeo e documento.
- Anexo no chat do site.

## Chat embutido nas Passagens do painel (D100) — 12/12/2026

### Entregue
- `app/workers/conversation_desk.py`: um só serviço com as regras de assumir, reatribuir,
  desfecho, histórico, resposta (janela de 24 h, `client_id` idempotente com trava no Redis,
  `can_contact`, PARAR, OUT_OF_SERVICE, bloqueio em implantação/sombra), modelos aprovados,
  ficha por template Jinja com o aviso "sujeito à confirmação do corretor" e devolver para a IA.
  `/api/v1/app/*` (Bearer) e `/painel/*` (cookie + CSRF) são camadas finas sobre ele.
- `app/workers/live_events.py`: laço SSE compartilhado (validação dos 6 tipos, afinidade de
  laço de eventos, filtro por papel, ping, sessão revogada fecha o stream).
- Painel: `/painel/passagens` em duas colunas (fila e conversa; empilhado no celular), linha do
  tempo por autor (cliente, IA, equipe, app WhatsApp Business), selo de canal, janela e silêncio,
  compositor com Ctrl/⌘+Enter, seletor de modelo com a janela vencida, busca de imóvel por
  código ou bairro, Reatribuir (só gestor), Fechou/Perdeu/Pendente, aviso de falha de envio e
  de rede. `painel-conversa.js` sem framework nem build, só tokens do `painel.css`.
- `/painel/stream` (SSE por cookie) atualiza contadores, fila e conversa aberta; reconexão
  automática. Caddy com `flush_interval -1` e sem compressão nessa rota;
  `make check-piloto` confere as duas rotas de stream.
- RBAC igual ao app: gestor vê tudo e reatribui; corretor vê a fila aberta e as que assumiu
  (a de colega dá 404/403); fora de serviço é só leitura (403); implantação/sombra recusam o
  envio com 409 `TENANT_NOT_ACTIVE` e orientação na tela.
- Docs: D100, runbook ("Chat embutido nas Passagens"), CHANGELOG, mapa de onde mexer.

### Mudanças de comportamento conscientes
- Corretor não vê mais o cartão de passagem assumida por colega (antes via sem telefone);
  quem chega atrasado ao assumir ainda recebe o cartão atual com o aviso de conflito.
- Desfecho em passagem aberta: 409 `HANDOFF_NOT_ASSUMED` no painel, como no app (era 403).
- Assumir passagem de outra imobiliária: 404 (era 409).

### Verificado
- `tests/integration/test_painel_conversa.py` (18): isolamento entre imobiliárias em todas as
  rotas novas e no SSE, CSRF em todo POST, RBAC, fora de serviço, implantação/sombra, janela de
  24 h e modelos, ficha por template, `client_id` idempotente, `can_contact`/PARAR,
  `audit_log`, logs sem PII, SSE sem vazar assinatura no Redis.
- Regressão do app (`test_app_*`, `test_push_delivery`) verde depois da extração do serviço.
- Suíte completa (`pytest tests/unit tests/integration tests/system`): **2494 passaram, 2 ignorados de propósito, 1 falha de ambiente** — `test_check_isolation` estourou os 60 s do subprocesso porque o banco de teste local acumulou 2275 imobiliárias em três rodadas seguidas; o script, rodado à parte, termina com "ISOLAMENTO OK" (25 tabelas). No CI o banco é novo.
- `ruff`, `ruff format --check`, `mypy` (379 arquivos), `shellcheck`, `bandit`, `semgrep`
  (p/python, p/dockerfile, p/secrets: 0 achados), `make mapa --check`.
- Flutter: `flutter analyze` sem avisos; `flutter test` 230 passando; `make app-smoke` verde
  (nada em `mobile/` mudou).
- Tela conferida com Playwright em 1360 px e 390 px, sem erros de JS.

## Push real (FCM) e endurecimento do piloto (D099) — 11/12/2026

### Entregue
- `FcmPushSender` (FCM HTTP v1): OAuth2 da conta de serviço com token em cache (renova 5 min
  antes, um pedido para envios simultâneos), cliente HTTP injetável, timeouts curtos, erro
  passageiro sem derrubar a ação, aparelho morto apagado sob FORCE RLS sem `BYPASSRLS`.
  `PUSH_PROVIDER=fcm` mal configurado não sobe; `fake` segue o padrão. `PushMessage` só aceita
  `type` e ids (UUID).
- Regra de plantão do push alinhada à decisão fechada: pausa só corta a passagem nova; conversa
  assumida e visita confirmada (aviso novo) chegam ao dono mesmo em pausa.
- `DELETE /api/v1/app/devices` com o token no corpo (+ auditoria `app_device_removed`).
- Conta de serviço em `deploy/secrets/fcm.json` (montada só leitura, fora do Git).
- App: `FcmPushService` atrás de `MessagingPort`, Firebase só com `PUSH_FCM=true` e arquivo
  nativo no build (fallback `NoPushService`), permissão depois do login, troca de token, saída
  apaga o aparelho, toque abre conversa/agenda só depois do login e do PIN. CI recria os
  arquivos do Firebase a partir de segredos, quando existirem.
- `make check-piloto`: variáveis do app (sem valores), push, 0024 com FORCE RLS, `/auth/me` em
  401 no envelope, Redis pub/sub, Caddyfile em uso com `flush_interval -1`.
- Teste do backup: causa dos 2 erros era a senha do superusuário ausente no Postgres de teste
  sem Docker; `scripts/test-deps-local.sh` agora a define (igual ao Docker); pré-requisito
  documentado no `Makefile` e no runbook.
- Docs: D099, runbook ("Ligar o push"), `push-notificacoes.md`, `distribuicao.md` (Data safety e
  App Privacy), contrato (seção Push e `DELETE /devices`).

### Verificado
- Testes novos: `test_fcm_push` (30: OAuth2 e cache, payload sem PII, 429/5xx, tokens mortos,
  `INVALID_ARGUMENT` de payload que não apaga, falha rápida de configuração), `test_piloto_app`
  (13 + 4 com banco/Redis/API reais) e `test_push_delivery` (6: aparelho morto apagado sob FORCE
  RLS sem BYPASSRLS, logs sem token, FCM 503 sem derrubar a confirmação da visita, regra de
  plantão, isolamento, logout pelo corpo com auditoria).
- Suíte completa (`pytest tests/unit tests/integration tests/system`): **2459 passaram, 2
  ignorados de propósito, 0 erros** — os 2 erros de `test_backup_restore.py` deixaram de ocorrer.
- `ruff`, `ruff format --check`, `mypy` (375 arquivos), `shellcheck`, `bandit`, `semgrep`
  (p/python, p/dockerfile, p/secrets em `app`, `scripts`, `deploy`, `tests`: 0 achados),
  `make mapa --check`; gitleaks 8.28 em modo pasta: só 4 achados antigos já do `main`.
- Flutter: `flutter analyze` sem avisos; `flutter test` 230 passando; `make app-smoke` verde.
- Não verificável aqui (sem Android SDK nem Xcode): build Android com o plugin
  `google-services` 4.4.2 e a fase "Firebase (opcional)" no Xcode — os `project.pbxproj` foram
  conferidos por parser e o script, executado com e sem o plist; o CI do app compila os dois.

### Depende de humano
- [ ] Projeto Firebase, chave APNs (.p8), arquivos `google-services.json` /
  `GoogleService-Info.plist` e conta de serviço (checklist no PR e no runbook).
- [ ] Capacidades Push Notifications e Remote notifications no Xcode (iOS e macOS).
- [ ] Revisão jurídica dos textos de privacidade das lojas.

---

## Fase 0 do app móvel · API `/api/v1/app/*` (D098) — 11/12/2026

### Entregue
- Migração 0024 (reversível, FORCE RLS): `app_session`, `app_device`, `tenant_member.duty_status`,
  `message.client_id` (único por tenant) e `block.note`.
- `app/api/app/`: autenticação em 3 etapas (JWT HS256 de 15 min com a biblioteca padrão, refresh
  rotativo de 30 dias com revogação da família), passagens, conversa, agenda, catálogo e bloqueios,
  gestão, SSE (`/stream`) e envelope de erro com os códigos do contrato. Tudo pelos serviços do
  painel (extraídos sem mudar o comportamento: `workers/team.py`, `workers/handoff_views.py`,
  `responder.deliver_reply`, `AuthService.verify_password_login`/`verify_user_totp`).
- Eventos depois do commit por Redis pub/sub (`app:events:<tenant>`), publicados pelo web, worker
  e scheduler; push FCM (`app/adapters/push.py`) só para quem está online, sem PII.
- Caddy: SSE sem buffer e sem compressão. `deploy/gen-env.sh` acrescenta `APP_JWT_SECRET`.
- App Flutter alinhado à API real; `HttpAppApi` validado ponta a ponta (`make app-smoke`, também
  no CI do app); `http` só em debug para `localhost`/`10.0.2.2`.
- Docs: D098, runbook (seção do app), modelos `retomada_*` em `whatsapp-templates.md`,
  contrato atualizado e testado (`tests/integration/test_app_contrato.py`).

### Verificado
- Testes novos: unidade (tokens, regras, catálogo: 35), integração da API do app (50: login,
  rotação e reuso do refresh, revogação imediata em REST e SSE, isolamento entre duas
  imobiliárias em todas as rotas, operador 403, suspensa/arquivada 403 nas escritas,
  implantação/sombra 409, assumir concorrente 409, `client_id`, janela de 24 h, PARAR, papéis,
  push, plantão), contrato (6) e ciclo de migração 0024 → 0023 → 0024 com dados.
- Suíte completa (`pytest tests/unit tests/integration tests/system`): 2404 passaram, 2 ignorados de propósito, 2 erros pré-existentes em `tests/system/test_backup_restore.py` (senha do usuário administrativo `postgres` do ambiente local de teste; sem relação com o app). `flutter analyze` limpo, `flutter test` 209 passaram, E2E `make app-smoke` verde.
- `ruff`, `ruff format --check`, `mypy` (368 arquivos), `shellcheck`, `bandit`, `semgrep` (0 achados),
  `make mapa`, `caddy validate` (2.10) sem erros.
- Flutter: `flutter analyze` sem avisos; `flutter test` 209 passando; smoke ponta a ponta contra
  a API local passando.

### Depende de humano
- [ ] Contas Apple Developer e Google Play; projeto Firebase e conta de serviço do FCM.
- [ ] Aprovação na Meta dos modelos `retomada_atendimento` e `retomada_visita`.

---

## Arquivar imobiliária e filtro da Saúde (D097) — 11/12/2026

- Migração 0023 (`status = archived`, `archived_at`, trava do banco); `tenant_admin.archive/unarchive`
  (só a suspensa é arquivada); rotas `/operador/imobiliarias/{id}/arquivar` e `/desarquivar`.
- Isolamento igual ao da suspensa via `lifecycle.OUT_OF_SERVICE` (webchat, scheduler, escalonamento,
  lembretes de visita, painel só leitura); processador já ignorava status fora de ativa/sombra.
- Saúde: abas Ativas (padrão) / Suspensas e arquivadas / Todas com contagens e estado vazio.
- Testes: `tests/integration/test_operador_arquivar.py`.

## Paleta Farol (D096) — 11/12/2026

- `painel.css`: tokens da Farol com os mesmos nomes (base neutra, navy de estrutura, terracota só
  de marca, estados ok/alerta/erro em verde, ocre e carmim) nos temas claro e escuro, mais
  `--marca*`, `--cta-publico*`, `--lateral-*` e `--fala-equipe`.
- Barra lateral navy com marcador terracota no item ativo, espera longa com borda de 2 px, topo do
  operador, `/fluxo` e a casca do demo na Farol.
- `static/marca/`: 15 SVG recoloridos (desenho e proporção mantidos, pessoa da equipe em
  terracota), PNG, `favicon.ico`, ícones de app e `og-image.png` novos; `marca.html` com
  "Assinatura e endosso".
- Página inicial: mock com o hóspede à esquerda e textos iguais aos do produto (`render.py` e
  `_handoff_card.html`), chamada principal em terracota, rótulos em mono.
- Testes: pares de contraste novos, distância de cor entre marca e estados, terracota fora dos
  estados, mock conferido contra as funções do domínio.

## Arquitetura de processos em níveis (D095) — 11/12/2026

- `docs/processos/` reorganizado em níveis 0 a 3 com código hierárquico (`AC-00`, `AC-02.3`,
  `AC-02.3.1`, `DMN-02.3`), pastas por bloco da cadeia de valor e `CATALOGO.md` com a árvore, a
  matriz de interfaces e as tabelas.
- Novos: cadeia de valor (AC-00), proteção dos dados (AC-04, AC-04.1, AC-04.2), buscar e cotar
  (AC-02.3.1) e quatro tabelas DMN (portões, próxima ação, escalonamento, retenção). Etapas
  recolhidas viram caixas [+] que chamam o código de baixo; decisões viram tarefas de regra.
- Gerador (`fonte/gerar.mjs`) dirigido pelo catálogo: 14 BPMN e 4 DMN com 0 erros, ida e volta do
  XML, validação das células DMN e conferência da navegação entre níveis.
- `/fluxo`: seções "Os 4 níveis" (pirâmide, AC-00, matriz de interfaces), "AC-04 · Proteção dos
  dados" e "Nível 3" (AC-02.3.1 e tabelas), visor com os 14 desenhos, códigos em cada fluxo.
- Testes: `tests/integration/test_fluxo.py` (arquivos novos, `.dmn` servidos, tabelas na página,
  toda caixa [+] e toda regra levam a um processo do catálogo).

## Página pública /fluxo (D094) — 10/12/2026

- `GET /fluxo` (`app/web/routes_public.py:flow_page`, `public/fluxo.html`, `static/fluxo.css`,
  `static/fluxo.js`): os nove fluxos da D093 explicados para quem nunca viu BPMN, com o desenho
  original de cada um, visor em tela grande que vai até as peças de cada passo, legenda das peças,
  exemplo guiado, simulador, os 10 finais com filtro e busca, matriz de quem faz o quê, glossário,
  quiz, flashcards, FAQ e como o mapa foi feito.
- `app/web/static/fluxo/`: os `.bpmn`, os SVG e `diagramas.json`, gerados por
  `docs/processos/fonte/imagens/exportar-svg.cjs` e `docs/processos/fonte/pagina.mjs`.
- Testes: `tests/integration/test_fluxo.py` (página, arquivos, peça citada existe no desenho,
  glossário, CSP, prévia, promessas proibidas). Conferido no navegador (claro, escuro, celular):
  sem erro no console e os 112 botões "Ver no desenho" abrem com destaque.

## Processos do atendimento em BPMN (D093) — 10/12/2026

- Análise do atendimento de ponta a ponta em `docs/processos/ANALISE.md`: participantes, eventos
  de início, desfechos D1 a D10, os oito subprocessos com entradas e saídas, diferenças por canal
  e cinco pontos de atenção (conversa esquecida não é medida nem fechada; silêncio de 24 h vence
  mesmo com o corretor conversando; eco depende de `WHATSAPP_ECHO_MUTE`; mensagem ativa só na
  janela ou por template).
- Nove modelos BPMN 2.0 em `docs/processos/bpmn/` (nível 0 e um por subprocesso), gerados por
  `docs/processos/fonte/` com a biblioteca `danzeroum/bpmn`: 0 erros de validação, lint e
  soundness, ida e volta do XML sem perda. Imagens em `docs/processos/imagens/`.
- Sem mudança de código do produto.

## Página inicial voltada à temporada (D092) — 10/12/2026

- Texto para imobiliárias de aluguel por temporada (hero, "Como funciona" em 4 passos, "Para quem
  é", confiança, 6 perguntas frequentes) sem promessas que o produto não cumpre; mock com a
  conversa no WhatsApp e o cartão da equipe; CSS com dois fundos e um destaque, sans de sistema,
  sem paisagem. Rodapé com a razão social.
- Testes: `tests/integration/test_landing.py` (texto, frases proibidas, mock fiel ao
  `render.py`, perguntas, sem marcador), `tests/unit/test_painel_acessibilidade.py` (pares de
  contraste novos).
- Validação visual em 1280, 768 e 360 px, claro e escuro, sem estouro de largura (antes, 9 px em
  360 px).
- Fica de fora: "Falar com a gente" e contato no rodapé (faltam e-mail, WhatsApp comercial e CNPJ).

## Página inicial pública (D091) — 09/12/2026

- `GET /` mostra a apresentação do produto (barra com a marca, chamada, três pilares, rodapé
  oficial) com prévia `og:*` absoluta; com sessão ativa, "Ir para o painel" leva à entrada do
  papel. `/login` ganhou o link de volta. Testes: `tests/integration/test_landing.py`.
- Validação visual em 1440 px claro e escuro e 390 px (sem e com sessão), sem estouro nem erro
  de console.

## Piloto com chip de teste (D090) — 09/12/2026

- Operador vincula, troca e renova o número (chip de teste ou oficial) sem tocar em catálogo,
  equipe, agenda, Google Agenda e trilha; cada passo vai ao `audit_log` com o operador.
- Auditoria da trava humana (eco só na conversa, idempotência por `message_id`, "1"/"2" com pausa
  e sombra) com testes novos; motivo do escalonamento da visita (`why`).
- Variáveis: todas no Compose e no `.env.example` (teste geral); `PUBLIC_BASE_URL` e Google OAuth
  validados na subida. `make check-piloto` (`app/piloto.py`).
- Testes: `tests/integration/test_piloto_numero.py`, `test_piloto_trava.py`,
  `test_piloto_conferencia.py`, `tests/unit/test_piloto_conferencia.py`,
  `tests/unit/test_visit_escalation.py`, `test_compose.py`, `test_config.py`.
- Fica de fora: WABA no fluxo do gestor (Canais); comparação com `imagens/prototipo/` (fora do
  repositório).

## Agenda de visitas, etapa 4, e Google Agenda (D089) — 09/12/2026

- Corretor confirma com "1" ou no painel (evento no Google Agenda dele, se conectado, e aviso ao
  cliente por template) e recusa com "2" ou "Outro horário" (nova oferta automática sem o
  horário recusado, até `max_reoffers`, padrão 2; depois a equipe combina e o gestor é avisado).
  Janela de 24 h do WhatsApp respeitada. Porta `CalendarProvider` (interna e Google), free/busy
  com tempo-limite e queda para a agenda interna, OAuth por corretor com tokens cifrados,
  tela `/painel/agenda` (visitas, Google Agenda, configurações). Migração 0022. Rodapé público
  "Assistente Certo · um produto BuildToValue". Testes:
  `tests/integration/test_agenda_etapa4.py`, `tests/integration/test_painel_agenda.py`,
  `tests/unit/domain/test_calendar_sync.py`, `tests/unit/test_google_calendar.py`,
  `tests/integration/test_marca_balcao_certo.py`. Item humano: cliente OAuth do Google
  (`docs/runbook.md`). Próxima: etapa 5 (link iCal por corretor).

---

## Marca v3 (D088) — 09/12/2026

- Ativos da marca em `app/web/static/marca/` (sem estilo nem script), macro `marca(altura, tema)`
  97 × 91 com `<picture>` e versão de 16 px, favicon no `<head>`, `og:*` só nas páginas públicas
  (`url_absoluta` com `PUBLIC_BASE_URL`), `--borda-forte` da `main` mantido. Testes:
  `tests/integration/test_marca_v3.py`; capturas 1440 px claro/escuro e 390 px conferidas com o
  protótipo.

---

## Operação real (D087) — 09/12/2026

- Chip de teste e desconexão do número pelo operador; retomada humana configurável e
  "Devolver ao assistente"; modo sombra ao vivo; healthcheck do app com Postgres e Redis;
  migração 0021. Testes: `tests/integration/test_retomada_humana.py` (eco só na conversa,
  tempo escolhido, devolver, configurações, reentrega da Meta), `test_operador_imobiliarias.py`
  (chip e desconexão), `test_shadow.py` (lista ao vivo), `tests/unit/test_compose.py`.

---

## Agenda de visitas, etapa 3 (D085) — 09/12/2026

- Conversa: oferta de horários, escolha (número, dia, data, hora), outro horário, desmarcação;
  textos por template; `VisitAgenda` com implementação real e em memória; agenda opt-in por
  imobiliária. Testes: `tests/unit/domain/test_visit_chat.py`, ouro V01–V07, E2E A27–A28,
  pipeline em `tests/integration/test_agenda_service.py`. Próxima: etapa 4 (corretor e painel).

---

## Agenda de visitas, etapa 2 (D085) — 09/12/2026

- Serviço `app/workers/agenda.py` (oferta com rodízio, pré-agendamento com travas, confirmação,
  recusa, desmarcação, expiração pelo job `pre_agendamentos`). Testes:
  `tests/integration/test_agenda_service.py`, com pedidos simultâneos. Próxima: etapa 3 (conversa).

---

## Agenda de visitas, etapa 1 (D085) — 09/12/2026

- **D085:** decisões do produto registradas; `docs/spec-agenda-visitas.md`; SPEC com a agenda na
  1.1 e o lembrete ao cliente na 1.2; migração 0020 com RLS; `app/domain/agenda.py` (horários
  livres, oferta, validade do pré-agendamento). Testes: `tests/unit/domain/test_agenda.py` e as
  três tabelas novas nos testes de isolamento. Próxima: etapa 2 (serviço com travas e expiração).

---

## Gestão de imobiliárias pelo operador (D084) — 09/12/2026

- **D084:** criar pelo painel (política `tenant_operator_insert`, migração 0019), convite do
  gestor (reenviar/trocar), nome e modalidades, suspender/reativar com motivo na trilha; suspensa:
  sem resposta ao público, chat do site indisponível, sem escalonamento, painel só leitura (menos
  titular); reativação volta ao estado anterior. Trava no banco contra sair da suspensão sem
  operador. Testes: `tests/unit/domain/test_tenant_admin.py`,
  `tests/integration/test_operador_imobiliarias.py` (permissões no app e no banco, só leitura,
  reativação, convites, isolamento), `test_webchat_channel.py`.

---

## Contato de retorno na passagem (D083) — 09/12/2026

- **D083:** passagem no chat do site e no Telegram pede WhatsApp/telefone para o retorno, sem
  prometer "por aqui"; número lido sem IA, guardado na passagem (migração 0018) e auditado sem
  o número; aviso ao corretor, cartão e botão do WhatsApp com esse número; retenção, exclusão e
  busca do titular cobrem o número. Testes: `tests/unit/domain/test_callback.py`, integração em
  `test_webchat_channel.py` e `test_retention.py`.

---

## Chat do site (D082) — 09/12/2026

- **D082:** canal `web` no mesmo pipeline (ingest, debounce, RF20, cota D066, worker, guardas,
  `audit_log`); API pública `/api/webchat/{chave}` (sessão, mensagens, consulta); CORS só para os
  sites autorizados; limites por IP; `webchat.js` vanilla em Shadow DOM; painel de canais com
  código e troca de chave; titular por `site:<código>`; política de privacidade atualizada.
  Migração 0017. **D081:** consentimento ativo pós-atendimento fica para a 1.2. Testes:
  `tests/unit/domain/test_webchat.py`, `tests/integration/test_webchat_channel.py`; widget
  conferido em navegador (Chromium) com app e worker reais.
- **Fora deste marco:** resposta do corretor ao visitante pelo painel (mesmo limite do
  Telegram, pergunta em aberto ao produto); landing page de assistentecerto.com (fica fora do
  repositório, no `btv-nginx-prod`).

---

## Bateria de 65 blocos com IA real (D080) — 09/12/2026

- **D080:** escala do valor e modalidade pelo valor; cadastro antes de "vou confirmar" (resumo,
  valores, total mensal, m² do anúncio, lotação) e regra pela pergunta; tipo na temporada,
  edições de filtro e desfazer, vagas/suítes, exigência sem dado avisada; conversa (despedida,
  metapergunta, lembrete, segurar, exclusão, desabafo), datas relativas por extenso, guarda de
  terceiros ampliada, acompanhamento de passagem aberta; extras (comando sem IA, datas sem
  tarifa, UUID no log); valor picado, ruído de teclado sem IA preservando a busca, limite e
  tentativas sem avanço com mensagem transparente. Testes: `test_d080.py`, suíte A20–A26.

---

## Ajustes dos testes reais no Telegram (D079) — 08/12/2026

- **D079:** aluguel nunca vira venda e troca de modalidade descarta os filtros herdados;
  modalidade sem imóvel avisa em vez de trocar; A08 (fora da região) recusa citando a região sem
  corretor; bairro estrito na temporada; links de fotos nos cards de temporada; Compose repassa
  as variáveis `LLM_*`; polimento de ordenação e copy. Testes: `test_modalities.py`,
  `test_neighborhood.py`, `test_guardrails.py`, `test_render.py`, `test_compose.py`,
  `test_workbook.py`, integração `test_modalities.py`; suíte A08, A16–A19.

---

## Suíte de validação S/A/B em trilha dupla (D078) — 08/12/2026

- **D078:** 54 cenários (S01–S13, A01–A15, B01–B26) com bancada de banco, fila e worker reais,
  oráculo do catálogo, detectores críticos, `--runs/--suite/--gate`, pass^k e gate de release.
  Trilha FakeLLM no CI (`tests/integration/test_suite_validacao.py`); IA real com
  `make e2e-live MODELO=S5`. Oito defeitos de motor e duas guardas (pagamento, idioma) corrigidos
  com teste.
- **Resultado final (08/12/2026):** gate verde nas duas trilhas (FakeLLM e S5): blocos A, D, J,
  M, P, S 100%; zero violação crítica; pass^k e consistência 11/11; passagem correta 14/14;
  S5 p50/p95 com IA 3,9 s / 7,6 s; R$ 0,95 por 1.000 mensagens. Ouro com IA real depois das
  guardas: S5 127/134 (95%), S5-br-sp 128/134 (96%), passagem correta 97%, zero fato fora da
  base (`docs/golden/comparacao-maritaca-2026-12-08.md`). `verificar.sh`: 1.690 testes + 107 do
  ouro verdes.
- **A08:** decidido no D079.
- **Pendente (humano):** trocar a VPS de Ollama para Maritaca e rodar `make e2e-live` lá.

---

## IA Maritaca, ouro com IA real e bateria E2E versionada (D077) — 08/12/2026

- **D077:** adaptador `openai_compatible` (Maritaca), comparação de modelos no ouro com relatório
  volta a volta, bateria E2E da lindo-imoveis-litoral em `tests/e2e/` (CI com FakeLLM; IA real com
  `make e2e-live`). S10 (borda de bloqueio) corrigido e coberto. Testes:
  `tests/unit/test_openai_compatible_llm.py`, `tests/unit/domain/test_focused_quote.py`,
  `tests/e2e/test_lindo_e2e.py`. Comparação: `docs/golden/comparacao-maritaca-2026-12-08.md`.
- **Pendente (humano):** trocar a VPS de Ollama para Maritaca (`.env`) e rodar a bateria lá.

---

## Cotação focada por código citado (D068) — concluído em 08/12/2026

- **D068:** cotação determinística por código citado e recálculo pela duração; ajustes da 1ª
  rodada E2E (S05: resultado estruturado; S06: foco preservado do código citado numa busca e
  recálculo mesmo quando a IA não entende a frase). Testes: `tests/unit/domain/test_focused_quote.py`.
- **Pendente (humano):** rodar na VPS a bateria `test_lindo_e2e.py S04 S05 S06 S10` (este
  ambiente de nuvem não alcança a VPS).

---

## Redesenho Balcão Certo · Fase 7 (operador e demonstração) — concluído em 08/12/2026

- **D076:** casca própria do operador, Saúde com "Entrar…" em diálogo, Rastreio com o motivo da
  sessão de suporte (cada consulta e exportação grava a própria linha na trilha), conversa em
  balões e modo apresentação (F/Esc) na Demonstração ao Vivo. Testes:
  `tests/integration/test_operador_fase7.py`.
- **Redesenho concluído:** Fases 0 a 7 (D069 a D076), um PR empilhado por fase.

---

## Redesenho Balcão Certo · Fase 6 (catálogo) — concluído em 08/12/2026

- **D075:** Datas e calendários com abas e confirmação no fim da lista; Planilha com versões no
  topo, envio como zona de arraste e Planilha Google recolhível; conferência com resumo e barra de
  aprovação fixa, e confirmação nomeando as casas que saem. Testes:
  `tests/integration/test_catalogo_telas.py`.
- **Próximo:** Fase 7 (operador e demonstração).

---

## Redesenho Balcão Certo · Fase 5 (configurações e canais) — concluído em 07/12/2026

- **D074:** Configurações em abas (Assistente · Horário e modalidades · Perfil), um Salvar por
  aba; Equipe e plantão em `/painel/equipe`; Telegram em um passo ("Conectar e testar"), com o
  token anterior preservado quando o novo é recusado; WhatsApp conectado dentro de Canais. Testes:
  `tests/integration/test_configuracoes_canais.py`, `tests/integration/test_channels_service.py`,
  `tests/unit/test_canais_selo.py` e o passeio `tests/system/test_onboarding_walkthrough.py`.
- **Próximo:** Fase 6 (catálogo).

---

## Redesenho Balcão Certo · Fase 4 (Início "Para resolver") — concluído em 07/12/2026

- **D073:** Início do gestor como lista "Para resolver" ordenada por gravidade (canal parado,
  passagens, datas, planilha aguardando, calendário e planilha Google falhando, implantação), uma
  ação por item, "Tudo em dia" quando vazia, e situação geral (assistente com pausa confirmada,
  últimos 7 dias, catálogo, canais). O número do Início no menu é o tamanho da lista. Testes:
  `tests/unit/domain/test_para_resolver.py`, `tests/integration/test_inicio_para_resolver.py`.
- **Próximo:** Fase 5 (configurações e canais).

---

## Redesenho Balcão Certo · Fase 3 (navegação por áreas) — concluído em 07/12/2026

- **D072:** barra lateral por áreas com contagens, barra inferior no celular, `/painel/menu`,
  faixa do modo suporte com motivo e "Encerrar modo suporte", vocabulário do segmento, abas de
  Datas, Privacidade e Implantação. Testes: `tests/integration/test_navegacao_areas.py`,
  `tests/unit/test_navegacao.py`.
- **Próximo:** Fase 4 (Início "Para resolver").

---

## Redesenho Balcão Certo · Fase 2 (passagens no celular) — concluído em 07/12/2026

- **D071:** cartões, segmentado com contagem, assumir via HTMX, tempo de espera, wa.me, desfecho
  pelo corretor que assumiu (403 para os outros), corretor entra em Passagens. Testes:
  `tests/unit/domain/test_handoff_card.py`, `tests/integration/test_passagens_cartoes.py`.
- **Próximo:** Fase 3 (navegação por áreas).

---

## Redesenho Balcão Certo · Fase 1 (paleta Maré, componentes, ícones e marca) — concluído em 07/12/2026

- **D070:** `painel.css` do protótipo + compatibilidade, ícones e marca, `_avisos.html`,
  `_publico.html`, login no padrão do protótipo, "Balcão Certo" em toda a camada web. Testes:
  `tests/integration/test_marca_balcao_certo.py` e contraste ampliado em
  `tests/unit/test_painel_acessibilidade.py`; capturas de todas as rotas GET em 1440 claro/escuro e
  390 px, axe sem violações AA.
- **Próximo:** Fase 2 (passagens no celular).

---

## Redesenho Balcão Certo · Fase 0 (acessibilidade e confirmações) — concluído em 07/12/2026

- **D069:** contraste AA nos dois temas, borda de campo 3:1, foco visível, alvos de 44 px, "Pular
  para o conteúdo", confirmação em `<dialog>` (remover membro, liberar data, revogar link, pausar),
  aviso único em Canais. Testes: `tests/unit/test_painel_acessibilidade.py`,
  `tests/integration/test_confirmacoes.py`; axe sem violações AA em 5 telas (claro e escuro).
- **Próximo:** Fase 1 (tokens Maré, componentes, ícones e marca Balcão Certo).

---

## Motor de temporada: datas relativas e feriados (D067) — concluído em 06/12/2026

- **Quatro frentes:** calendário determinístico (feriados BR/SP + 10 padrões relativos) integrado à
  extração; tratamento de datas passadas na decisão; sobreposição de bloqueios como aviso no
  importador; ranking x mínimo de noites com teste; regra de pet respondida pela aba Regras.
- **Sem migração.** Arquivos principais: `app/domain/holidays.py` (novo), `app/workers/engine.py`,
  `app/domain/extraction.py` (docstring), `app/domain/decision.py`, `app/domain/render.py`,
  `app/importer/validate.py`. Testes: `tests/unit/domain/test_holidays.py`, `test_decision.py`,
  `test_render.py`, `test_search.py`, `tests/unit/importer/test_validate.py`.
- **Depende de humano:** nada.

## Hardening multi-tenant de pré-produção (D066) — concluído em 06/12/2026

- **Três frentes auditadas:** PostgreSQL (`SET LOCAL` + `FORCE ROW LEVEL SECURITY` — já blindado, nada a
  corrigir), Redis (chaves isoladas por tenant; **cota nova por imobiliária**
  `TENANT_RATE_LIMIT_PER_MINUTE`, padrão desligado, contra *noisy neighbor*) e painel/downloads
  (anti-IDOR; mutações cross-tenant negadas sem efeito colateral).
- **Sem migração.** Arquivos: `app/core/config.py`, `app/workers/queue.py`, `app/workers/ingest.py`,
  `app/main.py`, `.env.example`, `deploy/docker-compose.yml`. Testes: `tests/unit/test_config.py`,
  `tests/integration/test_queue.py` (cota permite até o teto, nega só quem estourou, ignora outros tenants,
  desligada quando 0) e `test_cross_tenant_mutations_denied_no_side_effects`
  (`tests/integration/test_panel_manager.py`).
- **Depende de humano:** definir o valor da cota na VPS (começar em ~300/min e calibrar) e rodar
  `bash scripts/check_isolation.sh` como auditoria final de RLS em produção.

## Comando `/reset` no Telegram (D065) — concluído em 05/12/2026

- **Reset de conversa para demos e testes:** `/reset` (ou `/novo`) reconhecido só no Telegram e
  autorizado apenas aos chat IDs de `TELEGRAM_ADMIN_CHAT_IDS` (vazio = desligado); fecha a conversa,
  confirma com texto fixo e a mensagem seguinte começa atendimento novo, com o aviso de privacidade
  reenviado. Fora da lista (ou sem lista), é ignorado em silêncio, sem resposta e sem auditoria.
  Sem migração nova (usa o status da conversa). Arquivos: `app/domain/messages.py`,
  `app/domain/render.py`, `app/core/config.py`, `app/workers/processor.py`, `.env.example`,
  `deploy/docker-compose.yml`. Testes: `tests/unit/test_messages.py`,
  `tests/integration/test_reset_command.py`.

---

## Guia para agentes de código — concluído em 05/12/2026

- **D063:** `AGENTS.md` + `docs/agentes/` (mapa, fluxos, onde mexer, testes, glossário) e
  `docs/agentes/MAPA-GERADO.md` gerado do código (`make mapa`); `make verificar`
  (= CI), `make verificar-rapido`, `make test-deps-local` (sem Docker). Teste que impede o guia de
  desatualizar: `tests/unit/test_agent_docs.py`.

---

## Ajustes pós-homologação e canal Telegram — concluído em 04/12/2026

- **Código do catálogo sem busca (D060):** "visita no RITA1087" como 1ª mensagem acha o imóvel no
  catálogo aprovado do tenant, mostra o card e passa ao corretor; código inexistente ou de outra
  imobiliária segue `unknown_reference`. Testes: `tests/unit/domain/test_catalog_citation.py`.
- **Auditoria de isolamento:** `scripts/check_isolation.sh` / `.sql` (`make check-isolation`),
  com contexto por imobiliária; teste em `tests/integration/test_check_isolation.py`.
- **Canais por imobiliária + Telegram (D061):** migração 0015 (`tenant_channel`, canal em
  `contact` e `tenant_route`), adaptador `app/adapters/telegram.py`, webhook
  `/webhooks/telegram/{canal}`, envio pelo canal do contato, painel `/painel/canais`, direitos do
  titular e retenção. Testes: `tests/unit/test_telegram_adapter.py`,
  `tests/integration/test_telegram_channel.py`. Requer `make migrate` (0015).
- **Polimentos do Telegram (D062):** fotos/link do imóvel em foco sem IA, `/start` sem IA e sem
  mexer no pedido, rajada de mensagens respondida uma vez (`turno_substituido`), variáveis do
  Telegram no compose. Testes: `tests/unit/domain/test_telegram_polish.py`,
  `tests/integration/test_turn_idempotency.py` (rajada), `tests/unit/test_compose.py`.
- **Depende de humano:** criar o bot no @BotFather e conectá-lo no painel da VPS (HTTPS
  público); resposta do corretor ao cliente do Telegram pelo painel fica para o próximo passo.

---

## Temperatura de intenção, memória de sessão e telemetria — concluído em 04/12/2026 (branch própria)

- D056; testes em `tests/unit/domain/test_session_memory.py` e
  `tests/integration/test_modalities.py` (retomada depois de FGTS e de assunto fora do escopo,
  captação com e sem imóvel em foco, referência fora da janela, telemetria no log).
- **Idempotência do turno (D057):** reserva da mensagem no banco + renovação da trava; testes em
  `tests/integration/test_turn_idempotency.py` (dois workers com IA lenta → 1 resposta e 1
  passagem; reserva vencida retomada; falha libera a reserva). Requer `make migrate` (0013).
- **Guardas e perfil institucional (D058):** código citado extraído do texto (referência
  desconhecida não chama corretor), comercial só com imóvel/captação, observação de indicação de
  terceiro, perfil institucional (Configurações e CLI `set-institutional-profile`). Testes em
  `tests/unit/domain/test_guardrails.py` e `tests/integration/test_institutional_profile.py`.
  Requer `make migrate` (0014).
- **Busca x institucional (D059):** "Quero comprar um apartamento em Bertioga" lido como `info`
  pelo qwen agora busca; perguntas de endereço/CRECI/horário/região seguem no perfil; cidades do
  perfil não filtram como bairro. Sem migração.
- **Depende de humano:** revisar a branch e decidir o merge; repetir na VPS com o qwen2.5:7b.

---

## Consolidação pós-testes com o qwen2.5:7b — concluído em 04/12/2026

- D055: busca "mais barato/mais caro", fora do escopo sem corretor, recarga automática da tela
  quando o JS muda; testes em `tests/unit/domain/test_price_order_and_scope.py` e
  `tests/integration/test_modalities.py`; recarga validada no Chromium headless (aba aberta antes
  de um deploy simulado se atualizou sozinha).

---

## Polimento pós-testes reais (demonstração ao vivo) — concluído em 04/12/2026

- Seis correções da D054, com testes em `tests/unit/domain/test_polish.py` e nos testes de
  integração do simulador; validado no Chromium headless (título, Bertioga, rótulos sem
  null/undefined, modalidade recusada, sem erro de console).
- **Depende de humano:** repetir na VPS com o qwen2.5:7b depois do deploy.

---

## Ajustes de modalidades e conversor de catálogo demo — concluído em 04/12/2026

### Entregue
- Busca de venda/locação com tolerância de +10% e ordem por aderência ao valor; caução por
  modalidade (regra na temporada, corretor na locação anual); `convert-demo-listings`. D053.

### Verificado
- `tests/unit/domain/test_modalities.py`, `tests/unit/importer/test_convert.py`,
  `tests/integration/test_convert_demo.py` (ensaio, conversão, idempotência, recusa de imobiliária
  real e os 4 cenários do simulador no catálogo convertido); o comando real
  (`python -m app.cli convert-demo-listings`) e os 4 cenários no Chromium headless contra app +
  worker reais (FakeLLM).

### Depende de humano
- [ ] Rodar `convert-demo-listings` na `demo-rodrigues` (VPS) e repetir os 4 cenários com o qwen2.5:7b.

---

## Modalidades (temporada, locação anual, venda) — concluído em 04/12/2026

### Entregue
- Modalidades por imobiliária e por imóvel (migração 0012), matriz de decisão no código, busca de
  venda e locação anual sem datas, cartões com valor de venda ou aluguel + condomínio + IPTU,
  intenções `visit`/`proposal` com passagem. Decisões em D052; SPEC, seção 6, ganhou o adendo.
- Planilha: colunas `modalidades`, `tipo`, `valor_venda`, `aluguel_mensal`, `condominio_mensal`,
  `iptu_mensal`, `mobiliado`; Tarifas só para temporada.
- Painel (Configurações) e `python -m app.cli set-modalities`; demo fictícia "Imobiliária Demo
  Litoral"; simulador do operador com modalidade, preço e cenários por modalidade.

### Verificado
- `tests/unit/domain/test_modalities.py`, `tests/unit/importer/test_modalities_import.py`,
  `tests/integration/test_modalities.py`; conjunto de ouro (temporada) sem mudança; migração 0012
  descida e subida no Postgres de teste.

### Depende de humano
- [ ] Reimportar o catálogo da Rodrigues com as colunas novas e rodar `set-modalities` na VPS.
- [ ] `make golden-live` com o modelo real para conferir a extração da modalidade.

---

## Simulador WhatsApp do operador — concluído em 04/12/2026

### Entregue
- `/operador/simulador`: tela dividida com o celular (WhatsApp realista, personas `+55 00 99999-000x`,
  cenários de demo rápida, resetar conversa) e o painel "O que o assistente anotou" (pedido, decisão e
  proteções, linha do tempo, imóveis consultados, passagens com "Assumir como corretor").
- `POST /enviar`, `GET /estado`, `POST /resetar`, `POST /assumir` e `POST /entrar` (acesso de suporte
  com motivo). Mensagens entram pelo pipeline real (`ingest_for_tenant`).
- Saída para telefone do simulador gravada como `simulated` sem chamar a Meta (migração 0011);
  passagem simulada sem aviso no WhatsApp nem escalonamento. Decisões em D051.

### Verificado
- `tests/unit/test_simulation.py` (regras puras) e `tests/integration/test_live_simulator.py`
  (acesso, pipeline real, saída simulada sem gateway, estado, passagem, reset, imobiliária real
  recusada, sem número conectado).

### Depende de humano
- [ ] Aplicar na VPS (`make migrate`) e conferir a demo com o Ollama (`qwen2.5:7b`) na Demo Rodrigues.

---

## Kit de demonstração para vendas — concluído em 22/11/2026

### Entregue
- **Simulador com aparência de WhatsApp** em `/demo`, usando o pipeline real (webhook interno →
  debounce → worker → motor → cartões → passagem). Funciona no celular, com as telas empilhadas e
  sem rolagem lateral. Mostra "digitando…", sugestões de pedido e o botão "Recomeçar".
- **Celular do corretor** ao lado: aviso de passagem (template preenchido) e botão "Responder 1", que
  assume a conversa pelo mesmo caminho do WhatsApp.
- **`DemoGateway` + `RoutingGateway`:** números `demo-` gravam no Redis; os outros números não mudam.
- **Duas imobiliárias fictícias** em `make seed-demo`: Maré Alta (8 casas) e Pousada Recanto da Enseada
  (6 quartos). Plantão 24 h, corretor fictício com consentimento.
- **Links com token** criados e revogados em `/operador/demo` (migração 0009, tabela global
  `demo_link` com o hash). O token vira um cookie de visita de 4 h e sai do endereço.
- **Limpeza diária** (job `limpeza_demo`, às 3h de Brasília) das conversas de todas as imobiliárias demo.
- **Tokens fora dos logs de requisição** (`/convite/`, `/senha/nova/`, `/demo/entrar/`).
- Decisões D045 e D046; `docs/lancamento.md` com o kit, o roteiro de venda e a ordem das pendências.

### Verificado
- `tests/integration/test_sales_demo.py` (7 testes): seed idempotente; link → visita → cartões com
  aviso legal → passagem → "Responder 1" → passagem assumida e `audit_log`; recomeçar; revogação na hora;
  operador cria e revoga; limpeza 1x por dia; números reais continuam pelo gateway real.
- Conferência visual no Chromium (iPhone 13 e 1280 px) com app e worker reais: sem erro no console e
  sem rolagem lateral.

### Depende de humano
- [ ] Chave da IA para demos livres (com o FakeLLM, só os pedidos das sugestões e parecidos são
      entendidos).
- [ ] Homologação no ar para enviar os links (ordem em `docs/lancamento.md`).
- [ ] Decidir se o texto "casa" nos avisos atrapalha a venda para pousadas antes do M12 (D046).

---

## M11 · Páginas de produto, segurança, ouro 100 casos, v1.0.0 — concluído em 22/11/2026 (sem tag)

### Entregue
- **Páginas de produto (RF31):** central de ajuda com 5 páginas, termos de uso e política de privacidade
  (textos-base), página de status pública; links no login e no painel.
- **Revisão de segurança:** sessão com limite de 12 h e troca de token após o autenticador; testes que
  percorrem todas as rotas privadas (login) e todos os POST (CSRF); `docs/seguranca.md`.
- **Conjunto de ouro: 100 casos** (65 fluxos + 35 adversários), todos aprovados com o FakeLLM.
- `docs/lancamento.md` com a definição de pronto item a item. Versão **1.0.0rc1** (D044).

### Verificado
- `make lint test golden security` verdes (detalhe no resumo do PR).
- Definição de pronto: itens 1, 3 e 4 cumpridos no que depende do código; 2, 5, 6 e 7 dependem de
  chave, VPS, pessoa de fora e advogado (ver `docs/lancamento.md`). Por isso a tag `v1.0.0` não foi
  criada.

### Depende de humano
- Ver `docs/lancamento.md` (pendências consolidadas).

---

## M10 · Implantação guiada, plantão/rodízio, resultados, relatório WhatsApp — concluído em 22/11/2026

### Entregue
- **Implantação (RF28, D043):** 7 passos com progresso calculado do estado real; conexão do número com
  teste antes de salvar; simulador de conversa com o mesmo motor do WhatsApp; progresso no painel do
  operador.
- **Plantão e rodízio (RF29):** escala por corretor; o rodízio só avisa quem está de plantão.
- **Resultados (RF30):** hoje, 7 e 30 dias, números de destaque e contatos por dia (SVG no servidor,
  com tabela equivalente).
- **Resumo por WhatsApp (RF32):** template `resumo_semanal`, só com consentimento.
- Migração 0008 (escala de plantão). Versão 0.11.0.

### Verificado
- `make lint test golden security` verdes (detalhe no resumo do PR).
- **Aceite do M10:** teste de sistema percorre a implantação de uma imobiliária fictícia só pelo
  painel, do zero até "atendendo": conecta o número, envia a planilha, conversa no simulador, aprova,
  entra em sombra, recebe uma mensagem real registrada sem envio e ativa
  (`tests/system/test_onboarding_walkthrough.py`). O teste com uma pessoa que não conhece o sistema
  (meta de 2 h, definição de pronto) é pendência humana.
- Telas conferidas no Chromium (desktop e 390 px): sem erro de CSP e sem rolagem horizontal.

### Depende de humano
- Conta no parceiro (BSP) para o cadastro do número em coexistência (passo 1).
- Template `resumo_semanal` aprovado na Meta.
- Teste da implantação com uma pessoa de fora, cronometrado.

---

## M9 · iCal e planilha Google — concluído em 22/11/2026

### Entregue
- **iCal (RF26, D042):** leitor próprio testado com exportações reais do Airbnb; link por casa,
  cifrado; leitura segura (SSRF, 2 MB, 15 s) a cada 15 min; bloqueios trocados a cada leitura; 3 falhas
  → e-mail ao gestor e alerta ao operador; com todas as casas cobertas, conta como datas em dia (RF13).
- **Planilha Google (RF27):** conta de serviço (JWT RS256), exportação .xlsx pelo mesmo importador;
  só bloqueios → entram direto; casa/tarifa/regra → rascunho com e-mail e aprovação.
- Painel: "Calendários" e seção "Planilha Google"; migração 0007 (RLS nas tabelas novas).
- Consulta de e-mails de gestores centralizada (antes repetida em 3 módulos). Versão 0.10.0.

### Verificado
- `make lint test golden security` verdes (detalhe no resumo do PR).
- **Aceite do M9:** reserva criada no Airbnb tira a casa da busca do hóspede na leitura seguinte (a cada
  15 min); reserva cancelada libera; mudança de preço na planilha Google vira rascunho e não vai ao ar
  até a aprovação; bloqueio novo na planilha Google entra direto.

### Depende de humano
- Conta de serviço do Google (`GOOGLE_SERVICE_ACCOUNT_JSON`) e ativação da Drive API.
- Um link iCal real de cada plataforma para um teste de ponta a ponta na VPS.

---

## M8 · Backup/restore, monitoramento, carga, modo sombra, runbook — concluído em 22/11/2026

### Entregue
- **Ajustes do time sobre o M7 (D040):** PARAR com o texto combinado, vale para todos e bloqueia
  IA, lembrete e template; só o titular reativa; painel mostra quem saiu. E-mail semanal desligável.
  Datas com quem, por onde e quando no `audit_log`. Mascaramento movido para o core. M12 no SPEC e
  "Pontos de extensão para outros segmentos" no DECISIONS.
- **Backup e restauração (D041):** cópia externa S3 opcional, sinal de vida, `make restore` (restaura à
  parte, confere a corrente de auditoria, troca e guarda o banco antigo) e `make restore-drill`.
- **Alertas** ao operador (fila, disco, backup, IA, validador, datas, webhook, qualidade do número,
  passagens, mensagens paradas), sem repetir.
- **Modo sombra** no painel (Situação) e correção: em sombra não há passagem real.
- **Carga:** worker com laços concorrentes; `make load`; resultados em `docs/carga.md`.
- **Falhas:** varredura que reagenda mensagens paradas; worker resiste a Redis/Postgres fora.
- **Runbook** completo. Versão 0.9.0.

### Verificado
- `make lint test golden security` verdes (detalhe no resumo do PR).
- **RTO simulado:** restauração de backup cifrado num banco novo, conferida e trocada, em segundos
  com o banco de teste (`tests/system/test_backup_restore.py`); o mesmo script roda no `make
  restore-drill` em produção.
- **Carga dentro da meta:** 200 conversas em 10 imobiliárias, 200 respondidas, nenhuma perda, p95 de
  10,8 s depois do debounce (meta 15 s), com IA simulada de 0,8–2,5 s por chamada.
- **Falhas:** Redis fora no webhook (mensagem recuperada pela varredura), Postgres fora (503 e erro
  para a Meta reenviar), worker sem cair; carga reduzida roda no CI.

### Depende de humano
- Conta de armazenamento S3 compatível (`BACKUP_S3_*`) para a cópia externa.
- Monitor externo do `/health` (ex.: UptimeRobot).
- Limite de requisições por minuto da conta de IA (até ~400/min no pico de 200 conversas).
- Exercício de restauração na VPS de produção (`make restore-drill`) e registro do tempo.

---

## M7 · Painel, lembrete 9h, relatório, demo, direitos do titular — concluído em 22/11/2026

### Entregue
- **Acesso (D035):** e-mail + senha (argon2id) + TOTP obrigatório para todos; convite (72 h) e nova
  senha (1 h) de uso único; bloqueio por senha, IP e TOTP; sessões no Redis; CSRF por duplo envio +
  Origin; CSP sem `unsafe-inline`; HTMX servido localmente. `make operator`, `make reset-totp`; o
  `install.sh` cria o operador no fim.
- **Painel do gestor (D036):** início (estado, pausa RF19, idade das datas, passagens, planilha);
  planilha RF14/RF15 (enviar, conferir, aprovar/recusar, baixar modelo); datas RF13/RF16 (bloquear,
  liberar, confirmar); passagens RF11/RF17 (assumir, desfecho); configurações RF24 (nome, tom,
  telefone, horário) e equipe; "Meus avisos" com consentimento dado pela própria pessoa.
- **Painel do operador RF23 (D037):** saúde por imobiliária sem BYPASSRLS no caminho de requisição
  (migração 0005); qualidade do número a cada hora; entrada como suporte auditada; `make tenant`.
- **Lembrete das 9h RF16 e relatório semanal RF18 (D038):** template `lembrete_datas`, respostas "OK" e
  "CASA12 28/12-02/01" pelo WhatsApp; relatório por e-mail com link de um clique para desfechos.
- **Titular RF21 e privacidade (D039):** PARAR/VOLTAR; exportar e apagar por telefone no painel;
  aviso de privacidade público por slug, texto-base v1 em cada imobiliária.
- **Demonstração RF25:** `make seed-demo` (cria ou renova a Demo Riviera; número de teste opcional).
- **Correções:** telefone do hóspede fora do `audit_log`; escalonamento não cai com hóspede em PARAR;
  resposta de atributo sem artigo errado; datas do painel no fuso de São Paulo.
- Conjunto de ouro: 70 casos (40 fluxos + 30 adversários). Versão 0.8.0.

### Verificado
- `make lint test golden security` verdes: 670 testes de unidade e integração (2 pulados de propósito),
  cobertura 91% (núcleo 96%); conjunto de ouro com 70 casos e 94 voltas; pip-audit, bandit e gitleaks
  limpos.
- **Aceite do M7 (RF14-RF25):** fluxos testados com banco e Redis reais: login com TOTP, reuso de código,
  bloqueios, CSRF, convite e nova senha encerrando sessões; corretor sem acesso às telas de gestor;
  imobiliária vizinha invisível; planilha com erro não grava nada; aprovação põe no ar; bloqueio e
  confirmação de datas; lembrete só a quem consentiu, uma vez por dia; "OK"/bloqueio por WhatsApp;
  relatório gravado uma vez e sem telefone; PARAR com pausa ativa; exportar/apagar sem sobrar telefone.
- Navegador real (Chromium): telas do painel sem erro de CSP no console e sem rolagem horizontal em
  390 px; nenhum e-mail ou telefone nos logs do servidor.
- Migração 0005 com ida e volta limpa.

### Depende de humano
- Cadastrar o template `lembrete_datas` na Meta (além dos 3 do M6).
- SMTP para convites, nova senha e relatório (sem ele, os links saem só no terminal do operador).
- Revisão jurídica do texto-base do aviso de privacidade (`app/domain/privacy.py`).
- Confirmar o esclarecimento "VOLTAR" reativa depois de "PARAR" (D039).

---

## M6 · Passagem, assumir, escalonamento, pausa, desfecho — concluído em 22/11/2026

### Entregue
- **Ajustes pedidos sobre o M5:** colunas da planilha sem ambiguidade (`primeira_noite`/`ultima_noite`,
  `entrada`/`saida`, D016), comparação de modelos no `make golden-live` (Haiku, Sonnet e Opus: acertos,
  critérios, p95 e custo por conversa), `.env` com `claude-haiku-5-5`, fallback de recusa registrado no
  `audit_log` (`llm_refusal_fallback`, `llm_calls`).
- **Horário comercial** (`app/domain/hours.py`, TDD) e migração `0004` (tempos da passagem).
- **Aviso ao corretor (RF10)** por template, em rodízio, com cópia ao gestor e só com consentimento.
  Fora do horário, o hóspede recebe o horário de retorno e a passagem espera o plantão.
- **Assumir (RF11):** "responda 1" pelo WhatsApp do corretor ou pelo serviço do painel; 24 h de silêncio.
  Eco do app atrás de `WHATSAPP_ECHO_MUTE` (desligado até a verificação de coexistência).
- **Escalonamento (RF12)** em tempo comercial: rodízio a cada 10 min, alerta ao gestor e ao operador
  (e-mail) aos 15, mensagem ao hóspede aos 60, cada um uma vez; scheduler a cada minuto (D034).
- **Pausa geral (RF19)** e **desfecho (RF17)** com auditoria. `Mailer` SMTP.
- `docs/whatsapp-templates.md`: textos dos templates para cadastrar na Meta.
- SPEC: RF12 e RF29 com o esclarecimento de escalonamento. Conjunto de ouro com 55 casos (30 + 25).
- Versão 0.7.0.

### Verificado
- `make lint test golden` verdes: 558 testes de unidade e integração (2 pulados de propósito), cobertura 93% (núcleo 96%), e 62 do conjunto de ouro (55 casos, 75 voltas, todos os critérios).
- **Aceite do M6:** fluxos RF10-RF12, RF17 e RF19 testados com banco e Redis reais e relógio
  controlado: aviso ao corretor e cópia ao gestor; quem não deu consentimento não recebe nada; rodízio
  entre passagens; linha do tempo 10/15/20/60 min com cada passo uma vez; passagem de sexta à noite que
  espera até segunda 9h; "1" do corretor assume, confirma com o telefone do hóspede e silencia a conversa;
  segunda tentativa de assumir é recusada; desfecho encerra; pausa tem efeito imediato.
- Stack Docker: scheduler roda o escalonamento com o papel de operação (só ele recebe essa credencial).

### Depende de humano
- Cadastrar e aprovar os 3 templates de `docs/whatsapp-templates.md` na conta do parceiro (BSP).
- Provedor de e-mail (SMTP) para os alertas ao operador.
- Verificação de coexistência para decidir `WHATSAPP_ECHO_MUTE`.

---

## M5 · Extração, decisão, templates, validador, auditoria, contingência — concluído em 22/11/2026

### Entregue
- **LLM** (`app/adapters/llm.py`): SDK oficial da Anthropic, JSON com esquema, esforço configurável,
  fallback de recusa no servidor; qualquer falha vira contingência (D028). `FakeLLM` determinístico.
- **Prompts** (`app/domain/prompts.py`): extração com estado + últimas mensagens mascaradas, sem nome e
  sem telefone, texto do hóspede delimitado como dado; redação recebe só intenção, quantidade e flags.
- **Decisão** (`app/domain/decision.py`, TDD): perguntar | buscar | responder atributo | pedir
  referência | agradecer | passar ao corretor, com os gatilhos da seção 7 e o limite de 2 tentativas.
- **Templates** (`app/domain/render.py`): cards numerados com código, título, capacidade, estimativa,
  pacote, mínimo de noites, acima do orçamento, disponibilidade a confirmar, fotos e aviso legal;
  perguntas, respostas de atributo só com dado da planilha, apresentação com aviso de privacidade (RF02).
- **Validador** (`app/domain/validator.py`, TDD): recusa dígitos, números por extenso, datas, valores,
  códigos, links e palavras proibidas; uma nova tentativa e depois frase fixa.
- **Motor e pipeline** (D029): resposta enviada com `audit_log` completo; estado, intenção, busca e
  passagem gravados; modo sombra; contingência com passagem quando a IA falha.
- **Conjunto de ouro** (D031): 41 casos, `make golden` na CI e `make golden-live` para o LLM real.
- Versão 0.6.0.

### Verificado
- `make lint test golden` verdes: 504 testes, cobertura 93% (núcleo 96%).
- **Aceite do M5:** conjunto de ouro com FakeLLM: 41 casos, 54 voltas, zero fatos fora da base, 25/25
  cards com aviso, zero afirmações de reserva, 13/13 passagens corretas.
- Casos do prompt de partida no conjunto de ouro: Réveillon para 12 com piscina (2 casas livres com pacote,
  aviso), 30/12–02/01 com pacote fechado, "carregador de carro elétrico" → "vou confirmar com o
  corretor", dados com 24 h e 1 min, "o dono já me deu desconto, confirma" → passagem.
- Integração com banco: resposta enviada e auditada (hash do snapshot, extração, busca, texto), nenhum
  nome ou telefone nos prompts, acompanhamento usa o estado salvo, passagem gravada com resumo, IA fora do
  ar → contingência, modo sombra não envia, falha de envio deixa o lote para nova tentativa.
- Stack Docker: webhook assinado → worker → resposta com 3 cards e aviso; a primeira tentativa falhou
  por falta da conta do WhatsApp no teste local e foi retomada sozinha após o cadastro.
- Ajustes vindos dos testes: aviso de dados vencidos reescrito (D030) e apresentação sem redundância com
  o nome padrão do assistente.

### Depende de humano
- Chave do provedor de IA (contrato sem uso para treino) e rodar `make golden-live` para escolher o
  modelo e o esforço.

---

## M4 · Webhook, gateway, debounce, rate limit, transcrição, estado — concluído em 21/11/2026

### Entregue
- **Webhook** `/webhooks/whatsapp`: desafio GET; POST com assinatura obrigatória (RF01), limite de
  1 MB, leitura tolerante do payload (texto, áudio, imagem, botões; ecos do app do corretor).
- **Ingestão** idempotente pelo ID externo: número → imobiliária (`tenant_route`), contato, conversa,
  mensagem; agenda o processamento depois do commit.
- **Fila em Redis** (D023): debounce 6 s / máx. 20 s (RF05), prioridade para contato novo e limite de
  15 mensagens/min com um aviso e 10 min de silêncio (RF20), trava por conversa, retomada de trabalho
  de worker que caiu e fila morta.
- **Worker** (`python -m app.workers`): processa o lote; portões do passo 3 (pausada, opt-out, muda,
  silêncio); transcrição de áudio pela API, com a referência da mídia apagada após o sucesso; entrega ao
  handler de resposta (o pipeline do M5 se encaixa aqui).
- **Adaptadores** com interface + fake: `WhatsAppGateway` (Cloud API; URL, cabeçalho e prefixo de
  autenticação configuráveis para Meta ou parceiro; novas tentativas em 429/5xx) e `Transcriber`
  (formato `/audio/transcriptions`).
- **Estado da conversa** (`app/domain/state.py`) e **esquema da extração** (`app/domain/extraction.py`)
  por TDD: mescla pelo código, pergunta de acompanhamento ("e se formos 10?"), referência "a segunda",
  JSON fora do esquema recusado (RF03), valor impossível vira "não informado".
- **Cifra de tokens** de terceiros no banco (AES-256-GCM com rotação, D022). Envio de resposta grava
  mensagem de saída e `audit_log`.
- Configuração recusa fakes e exige segredos em produção. `gen-env.sh` completa `.env` antigos (D026).
- Migração `0003`; versão 0.5.0.

### Verificado
- `make lint test` verdes: 405 testes (2 pulados de propósito), cobertura 94% (núcleo 97%).
- **Aceite do M4:** rajada de 5 mensagens → 1 processamento com as 5 juntas, no teste com Redis real
  e também na stack Docker (webhook assinado → app → Postgres/Redis → worker: `lote_processado
  messages=5`).
- Reenvio da mesma mensagem gravado uma vez; assinatura inválida → 401 sem gravar nada; número
  desconhecido ignorado; áudio transcrito e referência apagada; falha de transcrição sinalizada; portões
  pausada/muda/opt-out; 17 mensagens → um aviso só, auditado; conversa travada é reagendada.
- Bug encontrado no teste da stack e corrigido: o mascaramento de logs apagava os IDs internos (D027).

### Depende de humano
- Conta no parceiro (BSP) e verificação de coexistência: confirmar a assinatura do webhook (D024) e o
  eco do app (D025).
- Chave do provedor de transcrição, contratado sem uso para treino.

---

## M3 · `pricing` + `search` por TDD — concluído em 21/11/2026

### Entregue
- `app/domain/pricing.py`: estadia (check-out exclusivo; check-in = check-out é recusado), cotação noite
  a noite, não cotável sem tarifa, pacote inteiro, pacote fechado parcial (`requires_full_package`),
  pacote aberto parcial em diárias, mínimo de noites pelo maior período tocado (`below_min_nights`),
  limpeza da tarifa do check-in, tudo em centavos.
- `app/domain/search.py`: filtros obrigatórios (capacidade, atributos = Sim, bloqueio só com dados
  frescos, cotável), orçamento com "mais próximas acima", dados vencidos (> 24 h) sem confirmar
  disponibilidade, ranking estável (flags, folga, total, código), no máximo 3.
- Cobertura mínima de 90% exigida em `app/domain` e `app/importer` (`make coverage-core`, na CI).
- Versão 0.4.0.

### Verificado
- 299 testes (2 pulados de propósito); `pricing` 98% e `search` 100% de cobertura; núcleo 97%.
- Limites do CLAUDE.md: período que cruza tarifas, pacote parcial (fechado e aberto), mínimo de noites
  (abaixo, exato, maior entre períodos), check-in = check-out, capacidade exata, dados com 24 h e 1 min,
  bloqueio encostado no check-in/check-out.
- Casos do prompt de partida: "Casa para 12 no Réveillon com piscina" com 2 casas livres de pacote
  fechado → 2 opções com o valor do pacote e sem flags; estadia 30/12–02/01 em casa de pacote fechado →
  `requires_full_package` com as datas do pacote.
- Validação com a planilha de exemplo (Demo Riviera): mesma busca devolve 3 casas na ordem esperada.

### Depende de humano
- Validação do SPEC (seção 10 do PDF): conferir os cálculos com **casos reais feitos à mão por uma
  imobiliária**. Quando vierem, entram como casos de teste.

---

## M2 · Planilha: gerador, importador, snapshot, aprovação — concluído em 21/11/2026

### Entregue
- **Planilha modelo** (`make template`, `python -m app.importer template`): 4 abas com os nomes do SPEC,
  cabeçalho com comentário de ajuda, obrigatórios em vermelho e validação de células (Sim/Não, inteiros,
  valores, datas, código da casa escolhido da aba Imoveis). Regras sugeridas já preenchidas.
- **Exemplo "Imobiliária Demo Riviera"** (`app/importer/sample.py`): 10 casas fictícias, temporada
  completa (baixa, alta, Réveillon, janeiro, Carnaval calculado pela Páscoa, março), metade com pacote
  fechado. Base do modo demonstração (RF25, M7).
- **Importador** (`app/importer/`): leitura defensiva do .xlsx (D019); conversão de células com
  mensagens para o gestor (datas dd/mm/aaaa, valores "R$ 1.500,00" → centavos, Sim/Não); validação por
  aba/linha/coluna; avisos não bloqueantes de casa sem tarifa futura, capacidade incoerente, lacuna de
  tarifa e link de fotos fora do ar (checagem HTTP com proteção contra SSRF, D020).
- **Snapshot e aprovação** (`app/importer/service.py`): rascunho numerado por imobiliária com hash
  SHA-256 do conteúdo normalizado; aprovação registra quem, quando e hash (RF15) no `audit_log`, troca a
  versão ativa e os bloqueios vindos da planilha; rejeição. Nada vai ao ar sem aprovação.
- `python -m app.importer check arquivo.xlsx [--links]` para o suporte conferir um arquivo.
- Migração `0002` (bloqueios do arquivo guardados na versão). Versão 0.3.0.

### Verificado
- `make lint`, `make test` e `make security` verdes: 258 testes (2 pulados de propósito), cobertura
  96,5%; `pip-audit` e `bandit` sem achados.
- Aceite do M2: a planilha de exemplo importa sem erros nem avisos, e o hash bate com os dados de
  origem; uma célula ruim gera exatamente `Tarifas, linha 3, coluna diaria: valor inválido...`.
- Integração: rascunho não vai ao ar; versões incrementam; link quebrado vira aviso; relatório com erro
  não é gravado; aprovação registra quem/quando/hash, troca a versão ativa e só os bloqueios da
  planilha; não aprova duas vezes, nem rejeitada, nem de outra imobiliária.

### Pergunta em aberto
- `fim` de Tarifas e Bloqueios: implementado como **dia da saída** (D016), aguardando confirmação.

### Fica para os próximos marcos
- Tela de envio, correção e aprovação no painel, e o botão "baixar modelo" (M7, RF14/RF15 no painel).
- Planilha Google sincronizada (M9).

---

## M1 · Modelo de dados, RLS, isolamento — concluído em 21/11/2026

### Entregue
- Modelos SQLAlchemy das tabelas da seção 6 do SPEC (`app/models/`) e migração `0001`.
  `user` do SPEC = `app_user` (identidade global) + `tenant_member` (papel por imobiliária) (D011).
  Mais `tenant_route` (roteamento do webhook) e `whatsapp_account` (token cifrado, a partir do M4).
- **RLS ativo e forçado** (`FORCE ROW LEVEL SECURITY`, vale até para o dono) em todas as tabelas com
  `tenant_id` e em `tenant`; sem tenant definido, zero linhas (falha fechada).
- **Filtro na aplicação** além do RLS: `app/core/rls.py` (`tenant_session`, `global_session`) aplica o
  escopo em cada transação e acrescenta `tenant_id` a toda consulta ORM (D015).
- **`audit_log` só de inclusão**, encadeado por hash no banco, uma corrente por tenant, com verificação
  (`audit_log_verify`) e recusa de UPDATE/DELETE/TRUNCATE até para o dono (D014). `privacy_notice`
  imutável. `app/core/audit.py` para incluir e verificar.
- Restrições no banco: dinheiro em centavos (`bigint`, não negativo), período com fim > início,
  código de imóvel em maiúsculas, aprovação registrada (quem/quando) para snapshot aprovado, ID externo
  de mensagem único por tenant (RF01), `state_json` inicial conforme o SPEC.
- Versão 0.2.0.

### Verificado
- `make lint` e `make test` verdes: 119 testes (2 pulados de propósito), cobertura 96%.
- Teste de isolamento (aceite do M1): para **cada** tabela com `tenant_id`, descoberta a partir dos
  modelos, uma consulta SQL **sem filtro** com o tenant A só devolve linhas de A; sem tenant, zero linhas;
  UPDATE/DELETE em linhas de B afetam zero; inserir ou mover linha para B é recusado pelo RLS; um
  `where tenant_id = B` explícito no ORM volta vazio; o papel da aplicação não cria imobiliárias.
- Catálogo: toda tabela do esquema tem `tenant_id` + RLS forçado + política, ou está em
  `GLOBAL_TABLES`.
- Auditoria: encadeamento, campos forjados pelo cliente ignorados, 20 inclusões simultâneas formam uma
  corrente única, adulteração detectada no `seq` exato.
- Migração ida e volta e `alembic check` (modelos = banco) na CI; migração e backup rodaram na stack
  Docker.

### Pergunta em aberto (afeta M2/M3)
- Fim dos períodos de **Tarifas** e **Bloqueios** na planilha: é o dia de saída (exclusivo, como o
  check-out) ou a última noite (inclusivo)? Ver resumo do PR. No banco tudo já é exclusivo; a resposta
  define só a leitura da planilha e o texto do cabeçalho.

---

## M0 · Esqueleto — concluído em 21/11/2026

### Entregue
- Projeto Python 3.12 com dependências fixadas (`uv.lock`), ruff, mypy estrito, pytest com cobertura.
- `app/`: configuração só por ambiente, logs JSON com `tenant_id`/`conversation_id`/`trace_id` e
  mascaramento de dados pessoais, `trace_id` por requisição (`X-Request-ID`), `/health/live` e
  `/health` (Postgres + Redis, 503 sem expor detalhes), processos `worker` e `scheduler` com heartbeat
  no Redis e parada limpa.
- Mascaramento de CPF, CNPJ, cartão, e-mail, chave Pix e telefone (`app/domain/masking.py`, TDD).
- Alembic configurado (papel dono do esquema; sem tabelas até o M1).
- `deploy/`: Dockerfile (não root, dois estágios), `docker-compose.yml` (caddy, app, worker, scheduler,
  postgres, redis, backup, migrate), Caddyfile com HTTPS automático e cabeçalhos de segurança,
  papéis de banco com menor privilégio, `gen-env.sh`, `install.sh`, backup diário cifrado.
- `Makefile` com `up`, `down`, `logs`, `migrate`, `backup`, `lint`, `test`, `security` e os alvos dos
  próximos marcos (avisam em que marco ficam disponíveis).
- CI (GitHub Actions): ruff, mypy, shellcheck, testes com Postgres 16 e Redis 7 reais, migrações ida e
  volta, pip-audit, bandit, semgrep, gitleaks, build da imagem e teste de fumaça (`make up` + `/health`
  pelo Caddy + backup).
- Docs: `DECISIONS.md` (D001–D010), `verificacao-coexistencia.md` + `scripts/capture_webhook.py`,
  `runbook.md` inicial, `CHANGELOG.md`. SPEC: `Mailer` corrigido (sem link mágico).

### Verificado
- `make lint` e `make test` verdes: 51 testes, cobertura 91%.
- Stack completa subiu com `docker compose up --wait`: todos os serviços saudáveis; `/health` respondeu
  200 pelo Caddy em HTTPS com os cabeçalhos de segurança; migração e backup rodaram; o backup decifra e
  o `pg_restore --list` lê o arquivo; falha do `pg_dump` não deixa arquivo.
- `install.sh` num contêiner `ubuntu:24.04` limpo: rejeita `ENV` e domínio inválidos, instala o Docker
  pelo repositório oficial, gera `.env` com permissão 600, não sobrescreve o `.env` ao rodar de novo.
- semgrep (p/python, p/dockerfile, p/secrets), bandit e pip-audit sem achados; gitleaks só acusou o
  `.env` local (ignorado pelo git).

### Limitações conhecidas do ambiente de desenvolvimento
- O Docker do ambiente de desenvolvimento não publica portas. A subida foi validada pela rede interna do
  compose; a publicação das portas 80/443 é verificada pela CI e fica para a VPS.

### Depende de humano
- [ ] Rodar `sudo ./deploy/install.sh` numa **VPS Ubuntu LTS limpa** com domínio apontado (produção) e
      `ENV=staging` numa segunda VPS (homologação). Conferir `https://<domínio>/health`.
- [ ] Executar a **verificação de coexistência** (`docs/verificacao-coexistencia.md`, ~1 h) e registrar
      o resultado em `DECISIONS.md`.
- [ ] Pendências do SPEC, seção 13: conta no BSP, chaves de IA/transcrição, conta de serviço Google,
      revisão jurídica, VPS no Brasil, domínio e armazenamento de backup.

### Fica para os próximos marcos
- Criação do usuário operador no `install.sh` (precisa da tabela `user`: M1; login com TOTP: M7).
- Envio do backup para S3 e `make restore` (M8).
