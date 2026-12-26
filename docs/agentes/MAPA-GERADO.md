# Mapa gerado do repositório

> Gerado por `scripts/mapa_do_repositorio.py` (`make mapa`). **Não edite à mão**: o teste
> `tests/unit/test_agent_docs.py` falha quando este arquivo não bate com o código.
> O guia de leitura, com o porquê de cada parte, é `docs/agentes/01-mapa.md`.

## Módulos da aplicação (`app/`)


### `app/`

| Arquivo | O que é (docstring) |
|---|---|
| `app/__init__.py` | rental-desk-ai: central de reservas com IA no WhatsApp. |

### `app/adapters/`

| Arquivo | O que é (docstring) |
|---|---|
| `app/adapters/cobranca.py` | Cobrança oficial do Tenant Zero (D130): interface + implementação fake. |
| `app/adapters/factory.py` | Monta os adaptadores a partir da configuração (provedor por variável de ambiente). |
| `app/adapters/fake_llm.py` | LLM determinístico por regras, para o conjunto de ouro (`make golden`) e desenvolvimento. |
| `app/adapters/feed_fetch.py` | Leitura do feed XML VRSync por URL (D118), com as travas de um link que vem do gestor. |
| `app/adapters/ficha_storage.py` | Onde ficam as fotos da Ficha Web (D137): interface `FichaFotoStorage` + disco local. |
| `app/adapters/google_calendar.py` | Google Agenda (D089): OAuth 2.0 por corretor, free/busy e eventos da visita confirmada. |
| `app/adapters/google_sheet.py` | Planilha Google sincronizada (RF27): exporta a planilha modelo como .xlsx. |
| `app/adapters/http_fetch.py` | Leitura de conteúdo de endereço público (calendários iCal, RF26), com limites. |
| `app/adapters/link_checker.py` | Checagem dos links de fotos (aviso não bloqueante do RF14). |
| `app/adapters/llm.py` | Cliente de LLM (SPEC, seção 3): só "complete em JSON neste esquema". |
| `app/adapters/llm_orcamento.py` | Disjuntor do teto mensal de custo do LLM (D135), por turno e sem estado global mutável. |
| `app/adapters/mailer.py` | E-mail (SPEC, seção 3): convite de usuário, recuperação de senha, relatório e alertas. |
| `app/adapters/media_storage.py` | Onde ficam as imagens do chat (D101): interface `MediaStorage` + disco local. |
| `app/adapters/ollama_llm.py` | Cliente de LLM para Ollama local (endpoint nativo /api/chat). |
| `app/adapters/openai_compatible_llm.py` | Cliente de LLM para provedores com API compatível com a da OpenAI (D077). |
| `app/adapters/push.py` | Push do app móvel (D098, D099): Firebase Cloud Messaging HTTP v1, ou o fake que só registra. |
| `app/adapters/telegram.py` | Canal Telegram (Bot API oficial) — entrada pelo webhook, saída por `sendMessage` (D061). |
| `app/adapters/transcriber.py` | Transcrição de áudio por API (SPEC, seção 0b). O áudio só existe em memória. |
| `app/adapters/whatsapp.py` | Gateway do WhatsApp no formato da Cloud API (SPEC, seção 3). |
| `app/adapters/whatsapp_webhook.py` | Webhook da Cloud API: assinatura (RF01) e leitura do payload. |

### `app/api/app/`

| Arquivo | O que é (docstring) |
|---|---|
| `app/api/app/__init__.py` | API do app móvel da equipe: `/api/v1/app/*` (D098, contrato em `mobile/docs/contrato-api.md`). |
| `app/api/app/agenda.py` | Agenda de visitas no app móvel (D098): lista do dia/semana, confirmar e recusar. |
| `app/api/app/auth.py` | Login do app móvel em três etapas (D098), sessões e aparelhos de push. |
| `app/api/app/catalogo.py` | Catálogo, disponibilidade e bloqueios no app móvel (D098). |
| `app/api/app/context.py` | Dependência das rotas autenticadas do app móvel (D098). |
| `app/api/app/errors.py` | Envelope de erro do app móvel (D098): `{"error": {"code", "message"}}`. |
| `app/api/app/gestao.py` | Resultados, equipe, plantão e configurações no app móvel (D098). |
| `app/api/app/passagens.py` | Passagens e conversa no app móvel (D098): a porta Bearer da mesa de conversa. |
| `app/api/app/rate_limit.py` | Limite de ritmo da API do app móvel (pse-suite S-02, OWASP API4). |
| `app/api/app/sessions.py` | Sessões do app móvel (D098): abrir, renovar com rotação, conferir e revogar. |
| `app/api/app/stream.py` | Tempo real do app móvel (D098): `GET /stream` (Server-Sent Events). |
| `app/api/app/views.py` | Formatos JSON do app móvel (D098), iguais a `mobile/lib/data/models.dart`. |

### `app/api/`

| Arquivo | O que é (docstring) |
|---|---|
| `app/api/atribuicao_webhook.py` | Webhook assinado da ponte com o `assistente-certo-turismo` (D136). |
| `app/api/cobranca_webhook.py` | Webhook de pagamento da cobrança oficial do Tenant Zero (D130). |
| `app/api/health.py` | Health checks: `/health/live` (processo de pé) e `/health` (dependências). |
| `app/api/media_http.py` | HTTP das imagens do chat (D101), igual no app (Bearer) e no painel (cookie). |
| `app/api/middleware.py` | Middleware de rastreio: um `trace_id` por requisição, propagado nos logs. |
| `app/api/telegram_webhook.py` | Webhook do Telegram (Bot API oficial, D061). |
| `app/api/webchat.py` | API pública do chat do site (D082), chamada pelo `webchat.js` embutido no site da imobiliária. |
| `app/api/webhook.py` | Webhook oficial do WhatsApp (RF01). |

### `app/`

| Arquivo | O que é (docstring) |
|---|---|
| `app/cli.py` | Comandos de administração (rodam dentro do contêiner `app`). |

### `app/core/`

| Arquivo | O que é (docstring) |
|---|---|
| `app/core/app_events.py` | Eventos de tempo real do app móvel (D098): Redis pub/sub em `app:events:<tenant_id>`. |
| `app/core/app_tokens.py` | Tokens do app móvel da equipe (D098). |
| `app/core/audit.py` | Trilha de auditoria (SPEC, seção 7, item 9). |
| `app/core/config.py` | Configuração da aplicação, lida só do ambiente (12-Factor). |
| `app/core/crypto.py` | Cifra de segredos guardados no banco (tokens de terceiros, segredo TOTP). |
| `app/core/db.py` | Engine assíncrona do banco (papel da aplicação, sem BYPASSRLS). |
| `app/core/erasure_ledger.py` | Livro de eliminações: as exclusões pedidas por titulares, fora do banco. |
| `app/core/hardening.py` | Borda Never-Echo reforçada com btv-redact (PR B, pilares BTV). |
| `app/core/healthcheck.py` | Teste de saúde leve dos processos `worker` e `scheduler` (usado pelo Docker). |
| `app/core/logging.py` | Logs em JSON, um evento por linha, sem dados pessoais (SPEC, seção 5). |
| `app/core/masking.py` | Mascaramento de dados pessoais em texto livre (SPEC, seção 7, item 8). |
| `app/core/redis.py` | Cliente Redis compartilhado (fila, debounce, rate limit, locks). |
| `app/core/rls.py` | Sessões de banco com escopo de tenant (RLS + filtro na aplicação). |
| `app/core/security.py` | Senha, TOTP e tokens do painel (SPEC, seção 5: e-mail + senha + TOTP para todos). |
| `app/core/service.py` | Laço de processo de longa duração (worker, scheduler) com heartbeat e parada limpa. |
| `app/core/webhook_hmac.py` | Assinatura HMAC-SHA256 dos webhooks de entrada (cobrança D130, atribuição D136). |

### `app/`

| Arquivo | O que é (docstring) |
|---|---|
| `app/demo.py` | Modo demonstração (RF25): "Imobiliária Demo Riviera" com 10 casas fictícias. |

### `app/domain/`

| Arquivo | O que é (docstring) |
|---|---|
| `app/domain/access.py` | Motivo do acesso do suporte a dados de uma imobiliária (revisão LGPD, Risco-004). Puro. |
| `app/domain/activity.py` | Atividade do Atendimento (D127): horário comercial fixo e indicadores do livro de decisões. |
| `app/domain/actor_mask.py` | Máscara única de quem fez uma ação (D121): só três rótulos, nunca nome nem e-mail. |
| `app/domain/agenda.py` | Agenda de visitas (D085): cálculo de horários livres. Puro, sem I/O. |
| `app/domain/app_catalog.py` | Catálogo no app móvel (D098), sem I/O: rótulo de preço, destaques e filtro da busca. |
| `app/domain/app_rules.py` | Regras da equipe sobre conversas (D098, D100), sem I/O: quem vê, quem responde, janela de 24 h. |
| `app/domain/atlas_bpm.py` | Inventário do Atlas BPM do operador (D134): lê os textos reais dos processos e monta o modelo. |
| `app/domain/atlas_bpm_roteiro.py` | Roteiro didático do Atlas BPM (D134): textos de estudo que amarram as fontes reais. |
| `app/domain/atribuicao.py` | Contrato `AtribuicaoTurismoV1` da ponte cross-container (D136). Puro, sem I/O. |
| `app/domain/audit_integrity.py` | Verificação da corrente de hash do `audit_log` fora do banco (D121). Puro: sem I/O. |
| `app/domain/budget.py` | Escala do valor dito pelo cliente (D080). Puro, sem I/O. |
| `app/domain/calendar_sync.py` | Agenda externa do corretor (D089): porta do motor de agendamento. Puro, sem I/O. |
| `app/domain/callback.py` | Contato de retorno na passagem ao corretor (D083). Puro, sem I/O. |
| `app/domain/catalog.py` | Catálogo aprovado da imobiliária: imóveis, tarifas e bloqueios. Puro, sem I/O. |
| `app/domain/chat_format.py` | Formatação segura do texto da conversa (D107): *negrito*, _itálico_ e links https. |

### `app/domain/comercial/`

| Arquivo | O que é (docstring) |
|---|---|
| `app/domain/comercial/__init__.py` | Atendimento comercial do próprio Assistente Certo (Tenant Zero, processo P-10B, D130). |
| `app/domain/comercial/capacidades.py` | Vínculo `catalogo_comercial.yaml ↔ marketing/CAPACIDADES.md` (D130, anti-vaporware). Puro. |
| `app/domain/comercial/catalogo.py` | Catálogo Comercial (D130): schema estrito do `catalogo_comercial.yaml`. Puro, sem I/O. |
| `app/domain/comercial/fechamento.py` | Fechamento pelo chat do Tenant Zero (D130). Puro: máquina de estados fora da IA. |
| `app/domain/comercial/funil.py` | Janela de 24 h, prioridade da fila e funil enxuto da caixa de Interessados (D130). Puro. |
| `app/domain/comercial/livro.py` | Registro anônimo do atendimento comercial no livro de decisões (D123 + D130). Puro. |
| `app/domain/comercial/motor.py` | Motor de uma volta do atendimento comercial (D130). Puro: recebe o texto, o que a ficha já |
| `app/domain/comercial/regras_dmn.py` | Regras determinísticas do atendimento comercial, `DMN-C01..C08` + `DMN-03` (D130). Puro. |
| `app/domain/comercial/textos.py` | Textos fixos do atendimento comercial (D130). Versionados e imutáveis: mudar um texto é |
| `app/domain/comercial/triagem.py` | Triagem suave do interessado (D130): no máximo 3 perguntas, só o que falta. Puro. |

### `app/domain/`

| Arquivo | O que é (docstring) |
|---|---|
| `app/domain/contexto_linha.py` | Trava de linha compartilhada, o "Bug do Mesmo Turista" (D136). Puro, sem I/O. |
| `app/domain/cota_pilotos.py` | Cota de pilotos em inteiros sobre btv-meter (PR B, pilares BTV). |
| `app/domain/cues.py` | Mensagens de conversa que não são pedido de imóvel (D080). Puro, sem I/O. |
| `app/domain/curadoria.py` | Curadoria transparente de parceiros locais na Tela-Ponte `unidade_quarto` (D135). Puro. |
| `app/domain/custos.py` | Unit economics do LLM em BRL e o disjuntor do teto mensal (D135). Puro, sem I/O. |
| `app/domain/decision.py` | Decisão do próximo passo (SPEC, seção 3, passo 7). Puro, sem I/O. |
| `app/domain/decision_ledger.py` | Livro de decisões (D123): uma linha por turno respondido, só com categorias e números. |
| `app/domain/demo_summary.py` | Resumo executivo de um link de test-drive (D119). Puro: fatos estruturados entram, um |
| `app/domain/divulgacao.py` | Central "Divulgar este imóvel" (DMN-05, D129): textos prontos e dados da placa e da ficha A4. |
| `app/domain/dmn07_frescor.py` | DMN-07 · Frescor da disponibilidade do parceiro curado (D135). Puro, sem I/O. |
| `app/domain/dmn08_seguranca.py` | DMN-08 · Segurança, perfil sensível e fail-closed contra injeção (D135). Puro, sem I/O. |
| `app/domain/expedicao.py` | Expedição do Kit Físico pelos Correios (D130/D131): máquina de estados pura. |
| `app/domain/extraction.py` | Esquema da saída do LLM na extração (SPEC, seção 6, "Esquema da extração"). |
| `app/domain/ficha_chat.py` | Regras do chat embutido na Ficha Web (D139). Puro, sem I/O. |
| `app/domain/ficha_chips.py` | Chips do chat da Ficha Web (D139): perguntas prontas respondidas sem LLM. Puro, sem I/O. |
| `app/domain/ficha_frescor.py` | DMN-07 por anúncio na Ficha Web (D137, PR-C1): a "leitura congelada" de cada imóvel. |
| `app/domain/ficha_midia.py` | Fotos da Ficha Web (D137, PR-C1): conferência, redimensionamento e legenda, sem I/O. |
| `app/domain/ficha_web.py` | Modo da Ficha Web por imobiliária (D137): a *feature flag* do PR-C. |
| `app/domain/filters.py` | Edição dos filtros dita pelo cliente (D080). Puro, sem I/O. |
| `app/domain/frescor_comando.py` | Comando curto de frescor pelo WhatsApp (D136, DMN-07). Puro, determinístico, sem LLM. |
| `app/domain/guest_templates.py` | Modelos de mensagem ao cliente que a equipe envia pelo app (D098). |
| `app/domain/handoff_card.py` | Cartão de passagem no painel (D071): tempo de espera, canal, link do WhatsApp, estimativa da |
| `app/domain/health.py` | Saúde de uma imobiliária para o painel do operador (RF23). Puro, sem I/O. |
| `app/domain/holidays.py` | Calendário determinístico: feriados BR/SP e resolução de datas relativas. |
| `app/domain/hours.py` | Horário dos corretores e tempo comercial (RF12, RF24, RF29). Puro, sem I/O. |
| `app/domain/ical.py` | Leitura de calendário iCal (RF26): Airbnb, Booking, Vrbo ou sistema próprio. Puro. |
| `app/domain/institutional.py` | Perfil institucional da imobiliária (D058): endereço, horário, telefone, CRECI e região. |
| `app/domain/kit_fisico.py` | Kit Físico (D131): PDF vetorial do lote de adesivos para a gráfica e romaneio A4. Puro. |
| `app/domain/kit_pedido.py` | Pedido do Kit Físico (D131): cota por plano, seleção, trava e espelho da expedição. Puro. |
| `app/domain/lgpd_dossier.py` | Dossiê LGPD & Governança por imobiliária (D120). Puro, sem I/O. |
| `app/domain/lifecycle.py` | Ciclo da imobiliária: implantação → modo sombra → atendendo (SPEC seção 11). Puro. |
| `app/domain/listing.py` | Busca de imóveis para venda e locação anual (D052). Puro, sem I/O. |
| `app/domain/media.py` | Imagens no chat (D101): conferência do arquivo e limpeza de metadados, sem I/O. |
| `app/domain/menu.py` | Menu numérico determinístico (D064, fase 2). |
| `app/domain/messages.py` | Textos fixos enviados ao hóspede pelo código (não passam pelo LLM). |
| `app/domain/meta_errors.py` | Erros de envio da Meta (WhatsApp Cloud API) em português, com o que fazer (UX-1). Puro. |
| `app/domain/metering.py` | Consumo (metering) do Cockpit `/operador/saude` (D124), só a partir do livro de decisões. |
| `app/domain/modality.py` | Modalidades de negócio: temporada, locação anual e venda (D052). Puro, sem I/O. |
| `app/domain/normalizacao_ptbr.py` | Normalização pt-BR da mensagem que entra (D138). Puro, sem I/O. |
| `app/domain/notices.py` | Avisos ativos por WhatsApp (templates aprovados na Meta) e textos ao hóspede da passagem. |
| `app/domain/onboarding.py` | Assistente de implantação (RF28): os 7 passos e quanto já foi feito. Puro. |
| `app/domain/operator_health.py` | Cockpit do operador `/operador/saude` (D122): semáforo por imobiliária e bloco global. |
| `app/domain/para_resolver.py` | Lista "Para resolver" do Início do gestor (D073). Puro: recebe fatos, devolve itens. |
| `app/domain/phones.py` | Telefone digitado no painel → E.164 (`+5511988887777`). Puro, sem I/O. |
| `app/domain/places.py` | Bairros pedidos pelo cliente comparados ao bairro do cadastro (D054, D079). Puro, sem I/O. |
| `app/domain/pricing.py` | Valor estimado de uma estadia (SPEC, seção 6). Puro, sem I/O. |
| `app/domain/privacidade.py` | Saneamento público do imóvel (D101): a função ÚNICA que toda superfície visível ao |
| `app/domain/privacy.py` | Aviso de privacidade padrão (RF02, SPEC seção 9). Puro, sem I/O. |
| `app/domain/prompts.py` | Prompts e esquemas JSON enviados ao LLM (SPEC, seção 3, passos 5 e 9). Puro. |
| `app/domain/proposal.py` | Captura estruturada de lance/proposta (DMN-02, D129). Puro, sem I/O. |
| `app/domain/reminder.py` | Resposta do gestor ao lembrete das 9h (RF16). Puro, sem I/O. |
| `app/domain/render.py` | Textos montados pelo código (Jinja): cards, perguntas, respostas e avisos (RF08). |
| `app/domain/report.py` | Relatório semanal da imobiliária (RF18). Puro, sem I/O e sem dados pessoais. |
| `app/domain/resumo_quarto.py` | Resumo semanal de ROI do QR do quarto em exatamente 4 linhas (D136). Puro, Zero-PII. |
| `app/domain/retention.py` | Retenção dos dados do hóspede (SPEC, seção 9; política de privacidade). Puro, sem I/O. |
| `app/domain/rotation.py` | Rodízio de corretores de plantão (RF29). Puro, sem I/O. |
| `app/domain/search.py` | Busca e ranking de casas (SPEC, seção 6). Puro, sem I/O. |
| `app/domain/season.py` | Política da temporada respondida com o catálogo (D080, bateria L5-L7). Puro, sem I/O. |
| `app/domain/segment.py` | Vocabulário do segmento (D072): a casca do painel é neutra de setor e as palavras do ramo |
| `app/domain/session_ref.py` | `session_ref` do chat da Ficha Web (D139). Puro, sem I/O. |
| `app/domain/sharing.py` | Divulgação do imóvel: Tela-Ponte `/i/{slug}/{ref}` e redirect fechado (D129). Puro, sem I/O. |
| `app/domain/simulation.py` | Simulador comercial do operador (`/operador/simulador`): regras puras, sem I/O. |
| `app/domain/state.py` | Estado da conversa (`conversation.state_json`, SPEC seção 6) e mescla da extração. |
| `app/domain/telemetria_qr.py` | Telemetria limpa da Tela-Ponte `unidade_quarto` (D135). Puro, sem I/O. |
| `app/domain/tenant_admin.py` | Gestão de imobiliárias pelo operador (D084): regras puras, sem I/O. |
| `app/domain/test_drive.py` | Test-drive por link (D106): regras puras, sem I/O. |
| `app/domain/trace.py` | Regras do rastreio (área do operador), sem I/O: rótulos, grupos, filtros, resumos e CSV. |
| `app/domain/unidade_quarto.py` | Modo `unidade_quarto` da Tela-Ponte (D135): o QR dentro da casa ou do quarto. Puro, sem I/O. |
| `app/domain/validator.py` | Validador do texto livre escrito pelo LLM (SPEC, seção 7, item 3). Puro, sem I/O. |
| `app/domain/visit_chat.py` | Agenda de visitas na conversa (D085, etapa 3): o que o cliente escolheu, sem IA. Puro. |
| `app/domain/webchat.py` | Chat do site (D082): regras puras do canal `web`, sem I/O. |

### `app/importer/`

| Arquivo | O que é (docstring) |
|---|---|
| `app/importer/__main__.py` | Linha de comando da planilha. |
| `app/importer/analyze.py` | Leitura + validação de um arquivo enviado, sem tocar no banco. |
| `app/importer/cells.py` | Conversão de células da planilha em valores do domínio. Puro, sem I/O. |
| `app/importer/convert.py` | Conversão de catálogo de demonstração: temporada → venda e locação anual (D053). Puro. |
| `app/importer/listing_sample.py` | Catálogo fictício de venda e locação anual: "Imobiliária Demo Litoral" (D052). |
| `app/importer/model.py` | Resultado da leitura da planilha: dados normalizados e apontamentos por aba/linha. |
| `app/importer/sample.py` | Dados fictícios da "Imobiliária Demo Riviera" (RF25): 10 casas para demonstração e testes. |
| `app/importer/schema.py` | Planilha modelo (SPEC, seção 8): abas, colunas e tipos. |
| `app/importer/service.py` | Importação e aprovação da planilha (RF14, RF15). |
| `app/importer/validate.py` | Validação da planilha: linhas brutas → dados normalizados + erros e avisos. |
| `app/importer/vrsync.py` | Feed XML VRSync / CanalPro (ZAP, VivaReal, OLX e CRMs) → planilha oficial (D118). |
| `app/importer/vrsync_engine.py` | Motor de sincronização de catálogo (Fase N+2). |
| `app/importer/vrsync_service.py` | Feed VRSync pela rota única da planilha (D118): conversão → `.xlsx` oficial em memória → |
| `app/importer/workbook.py` | Arquivo .xlsx: gerar o modelo (com validação de células) e ler o enviado. |

### `app/`

| Arquivo | O que é (docstring) |
|---|---|
| `app/main.py` | Processo `app`: webhook, painel e API interna (FastAPI). |

### `app/models/`

| Arquivo | O que é (docstring) |
|---|---|
| `app/models/__init__.py` | Modelos do banco. Importar este pacote registra todas as tabelas em `Base.metadata`. |
| `app/models/agenda.py` | Agenda de visitas (D085): recurso com agenda, regras de disponibilidade e agendamentos. |
| `app/models/app_session.py` | Sessões e aparelhos do app móvel da equipe (D098). |
| `app/models/base.py` | Base declarativa, convenções de nomes e tipos comuns dos modelos. |
| `app/models/catalog.py` | Dados aprovados pela imobiliária: snapshots, imóveis, tarifas e bloqueios. |
| `app/models/comercial.py` | Fichas de interessados do atendimento comercial (Tenant Zero, D130). |
| `app/models/compliance.py` | Auditoria, aviso de privacidade, consentimentos e relatórios semanais. |
| `app/models/conversation.py` | Hóspedes, conversas, mensagens, extrações, buscas e passagens ao corretor. |
| `app/models/demo.py` | Test-drive por link (D106): o link do operador e os visitantes de cada link. |
| `app/models/enums.py` | Valores fechados guardados como texto com CHECK (ver DECISIONS, D012). |
| `app/models/ficha.py` | Fotos da Ficha Web (D137, PR-C1). |
| `app/models/kit_fisico.py` | Pedido do Kit Físico e pareamento de adesivos (D131), no tenant da imobiliária dona do kit. |
| `app/models/proposal.py` | Fila de propostas/lances (D129, P-02 subfluxo de lance, DMN-02). |
| `app/models/sharing.py` | Divulgação do imóvel (D129): contadores anônimos da Tela-Ponte `/i/{slug}/{ref}`. |
| `app/models/sync.py` | Tabelas do conector btv-sync (Fase N+2). |
| `app/models/tenant.py` | Imobiliária (tenant), identidade de usuários e roteamento de canais. |
| `app/models/unidade.py` | Modo `unidade_quarto`, curadoria de parceiros, telemetria limpa e custos do LLM (D135). |

### `app/`

| Arquivo | O que é (docstring) |
|---|---|
| `app/onboarding.py` | Criação de imobiliária (tarefa global do operador, SPEC seção 6). |
| `app/piloto.py` | Conferência antes do piloto (D090): configuração, banco, marca e prontidão da imobiliária. |
| `app/piloto_app.py` | Conferência da camada do app móvel (D098, D099) no `make check-piloto`. |
| `app/piloto_base.py` | Tipos das conferências do piloto (`app.piloto` e `app.piloto_app`). |
| `app/provisioning.py` | Imobiliária pronta para test-drive em um comando (`provision-demo`, D119). |

### `app/scheduler/`

| Arquivo | O que é (docstring) |
|---|---|
| `app/scheduler/__main__.py` | Processo `scheduler`: escalonamento de passagens (lembrete e relatório entram no M7). |
| `app/scheduler/alerts.py` | Alertas ao operador (SPEC seção 10): fila acumulada, IA fora, rejeições do validador, |
| `app/scheduler/app.py` | Montagem do processo `scheduler` a partir da configuração. |
| `app/scheduler/quality.py` | Qualidade do número na Meta (RF23), consultada a cada hora para o painel do operador. |
| `app/scheduler/recovery.py` | Recuperação de mensagens paradas (teste de falha, M8). |
| `app/scheduler/runner.py` | Processo `scheduler`: tarefas periódicas (escalonamento; no M7, lembrete, relatório e retenção). |

### `app/services/`

| Arquivo | O que é (docstring) |
|---|---|
| `app/services/__init__.py` | Camada neutra de serviços (D138): consumida pelos workers e pela web, sem depender de nenhuma |
| `app/services/guardrails_entrada.py` | Guarda de entrada pt-BR (D138): modos off/shadow/enforce, telemetria e trilha de auditoria. |

### `app/services/vrsync/`

| Arquivo | O que é (docstring) |
|---|---|
| `app/services/vrsync/__init__.py` | Conector Universal VRSync sobre btv-sync (Fase N+2). |
| `app/services/vrsync/adapter.py` | Extração streaming do feed VRSync (Fase N+2). |
| `app/services/vrsync/catalogo.py` | Estado por item do catálogo VRSync (Fase N+2). |

### `app/web/`

| Arquivo | O que é (docstring) |
|---|---|
| `app/web/atlas.py` | Atlas BPM do operador (D134): monta a página a partir do inventário gerado. |
| `app/web/auth.py` | Autenticação do painel: senha + TOTP obrigatório, sessões, convite e recuperação. |
| `app/web/charts.py` | Gráfico de barras em SVG desenhado no servidor (RF30). Puro: só geometria. |
| `app/web/common.py` | Peças comuns do painel: templates, CSRF, sessão exigida e cabeçalhos de segurança. |
| `app/web/context.py` | Contexto de uma requisição do painel dentro de uma imobiliária. |
| `app/web/markdown.py` | Markdown mínimo e seguro para a central de ajuda e as páginas de produto (RF31). |
| `app/web/nav.py` | Contagens e estado do menu lateral do painel (D072), calculados uma vez por requisição. |
| `app/web/panel.py` | Instala o painel na aplicação: arquivos estáticos, rotas, erros e cabeçalhos. |
| `app/web/routes_activity.py` | Atividade do Atendimento (D127): o que o assistente respondeu, lido do livro de decisões. |
| `app/web/routes_adesivo.py` | Página pública do adesivo: `GET /a/{slug}/{código}` nos dois modos do mesmo motor de QR. |
| `app/web/routes_agenda.py` | Agenda de visitas no painel (D085 etapa 4, D089). |
| `app/web/routes_atlas.py` | Atlas BPM do operador (D134): `/operador/bpm` e as exportações, só para o dono da plataforma. |
| `app/web/routes_auth.py` | Rotas de acesso ao painel: login, TOTP, convite, nova senha e saída. |
| `app/web/routes_channels.py` | Painel: canais de atendimento da imobiliária (D061) — WhatsApp, Telegram e chat do site (D082). |
| `app/web/routes_cockpit.py` | Cockpit do operador (D122): `/operador/saude` (HTML) e `/operador/saude.json`. |
| `app/web/routes_comercial.py` | Caixa de Interessados do Tenant Zero (D130): funil enxuto, Takeover e janela de 24 h. |
| `app/web/routes_conversa.py` | Chat embutido do painel (D100): ler e responder o cliente pelo navegador, em tempo real. |
| `app/web/routes_data.py` | Planilha (RF14, RF15) e datas das casas (RF13, RF16) no painel. |
| `app/web/routes_demo.py` | Test-drive por link (D106): o visitante conversa com o assistente de uma imobiliária real. |
| `app/web/routes_divulgacao.py` | Central "Divulgar este imóvel" no painel (D129, P-05/P-06): kit por imóvel aprovado, placa A4 |
| `app/web/routes_dossier.py` | Dossiê LGPD & Governança (D120): HTML imprimível (A4) e JSON auditável. |
| `app/web/routes_expedicao.py` | Fila "Expedição Correios" do painel (D130/D131). |
| `app/web/routes_ficha_chat.py` | Chat embutido na Ficha Web (D139): rotas `/i/{slug}/{ref}/chat/*`, mesma origem, sem CORS. |
| `app/web/routes_ficha_fotos.py` | Fotos da Ficha Web no painel (D137, PR-C1): **Painel → Divulgar imóveis → Fotos**. |
| `app/web/routes_kit.py` | Tela "Meu Kit Físico" do painel (D131): cota do plano, seleção, sede, trava, avulso e pareamento. |
| `app/web/routes_onboarding.py` | Assistente de implantação (RF28) e simulador de conversa no painel. |
| `app/web/routes_operator.py` | Painel do operador (RF23): saúde de cada imobiliária. |
| `app/web/routes_panel.py` | Painel do gestor: escolher imobiliária, início, pausa (RF19) e passagens (RF11, RF17). |
| `app/web/routes_privacy.py` | Titular de dados (RF21) no painel e página pública do aviso de privacidade (RF02). |
| `app/web/routes_proposals.py` | Fila "Propostas / Lances pendentes" (D129, P-02 subfluxo de lance). |
| `app/web/routes_public.py` | Páginas de produto (RF31): central de ajuda, termos, política de privacidade, status e o mapa |
| `app/web/routes_results.py` | Painel de resultados (RF30): hoje, 7 dias e 30 dias, com a mesma conta do relatório. |
| `app/web/routes_settings.py` | Configuração da imobiliária (RF24), membros e consentimento para avisos ativos. |
| `app/web/routes_shadow.py` | Modo sombra no painel: conferir o que o assistente responderia e ativar (SPEC seção 11). |
| `app/web/routes_share.py` | Tela-Ponte pública do imóvel e redirect fechado (D129). |
| `app/web/routes_simulator.py` | Simulador comercial (área do operador): WhatsApp de um lado, o que o assistente anotou do outro. |
| `app/web/routes_sync.py` | Calendários iCal (RF26) e planilha Google (RF27) no painel. Só gestor (ou suporte). |
| `app/web/routes_tenant_admin.py` | Área do operador: cadastro e gestão das imobiliárias (D084). |
| `app/web/routes_trace.py` | Rastreio (área do operador): a trilha de tudo o que aconteceu, para comprovar a um cliente. |
| `app/web/routes_unidades.py` | Painel "Unidades e parceiros" (D135): QR `unidade_quarto` e curadoria de parceiros locais. |

### `app/workers/`

| Arquivo | O que é (docstring) |
|---|---|
| `app/workers/__main__.py` | Processo `worker`: consome a fila de conversas (debounce, transcrição, resposta). |
| `app/workers/activity.py` | Leitura do livro de decisões para a página Atividade do Atendimento (D127). |
| `app/workers/agenda.py` | Agenda de visitas, serviço (D085, etapa 2): oferecer, segurar, confirmar, recusar, desmarcar |
| `app/workers/app.py` | Montagem do processo `worker` a partir da configuração. |
| `app/workers/app_push.py` | Push do app móvel (D098, D099): quem recebe e o que vai. |
| `app/workers/atlas_pulso.py` | Pulso operacional do Atlas BPM (D134): contagens agregadas, sem dado pessoal. |
| `app/workers/atribuicao.py` | Ponte cross-container: aplica um `AtribuicaoTurismoV1` já autenticado (D136). |
| `app/workers/audit_integrity.py` | Carregador do verificador da corrente do `audit_log` (D121). |
| `app/workers/brokers.py` | Quem pode receber avisos ativos: corretores e gestores com WhatsApp e consentimento. |
| `app/workers/calendar_sync.py` | Agenda externa dos corretores (D089): provedores, OAuth do Google e sincronização. |
| `app/workers/calendars.py` | Sincronização de calendários iCal (RF26). |
| `app/workers/channel.py` | Credencial do número de WhatsApp de uma imobiliária (token cifrado no banco). |
| `app/workers/channels.py` | Canais de atendimento por imobiliária (D061): WhatsApp, Telegram e chat do site (D082). |
| `app/workers/checkout.py` | Cobrança oficial do fechamento pelo chat do Tenant Zero (D130). |
| `app/workers/comercial.py` | Atendimento comercial do Tenant Zero com banco (P-10B, D130). |
| `app/workers/conversation_desk.py` | Mesa de conversa da equipe (D098, D100): um só serviço para o app móvel e para o painel. |
| `app/workers/custos.py` | `cost_events` e o disjuntor do teto mensal (D135), a fonte única de **custo** do LLM. |
| `app/workers/deadman.py` | Dead-man ping dos ciclos de retencao e cota (Alerta 3). |
| `app/workers/decision_ledger.py` | Gravação e expurgo do livro de decisões (D123). |
| `app/workers/demo_purge.py` | Limpeza diária das imobiliárias de demonstração (`is_demo`), sem tocar no test-drive. |
| `app/workers/demo_summary.py` | Fatos do resumo executivo de um link de test-drive (D119), lidos numa sessão da imobiliária. |
| `app/workers/divulgacao.py` | Leitura da Central "Divulgar este imóvel" no painel (D129, DMN-05). |
| `app/workers/engine.py` | Motor de uma volta da conversa (SPEC, seção 3, passos 5 a 10), sem banco. |
| `app/workers/expedicao.py` | Fila "Expedição Correios" (D130/D131): leitura e transições do envelope do Kit Físico. |
| `app/workers/ficha_chat.py` | Chat embutido na Ficha Web (D139): o serviço único entre a rota e o pipeline. |
| `app/workers/ficha_web.py` | Ficha Web com fotos (D137, PR-C1): leitura pública, conferência da foto e painel do gestor. |
| `app/workers/frescor_parceiro.py` | Alimentação sem atrito da DMN-07: iCal do parceiro e comando `OK HOJE` / `AGENDA OK` (D136). |
| `app/workers/handoff_views.py` | Leituras de passagem usadas pelo painel e pelo app móvel (D098, D100), na mesma conta. |
| `app/workers/handoffs.py` | Passagem ao corretor: aviso, assumir, escalonamento, pausa e desfecho (RF10-RF12, RF17, RF19). |
| `app/workers/health.py` | Coleta da saúde de cada imobiliária (RF23), usada pelo painel do operador e pelos alertas. |
| `app/workers/inbound_media.py` | Imagem recebida do cliente (D102): baixada pelo worker, limpa e guardada como a enviada. |
| `app/workers/ingest.py` | Ingestão do webhook: grava as mensagens e agenda o processamento (SPEC, seção 3, passos 1-2). |
| `app/workers/kit_fisico.py` | Kit Físico (D131): pedido, seleção com débito atômico, trava, lote avulso, pareamento e PDFs. |
| `app/workers/lgpd_dossier.py` | Leitura dos fatos do Dossiê LGPD & Governança (D120) para `app/domain/lgpd_dossier.py`. |
| `app/workers/live_events.py` | Tempo real da equipe (D098, D100): o laço SSE comum ao app (`/api/v1/app/stream`, Bearer) e |
| `app/workers/live_simulator.py` | Simulador comercial do operador: conversa pelo pipeline real e leitura do "cérebro". |
| `app/workers/manutencao_unidade.py` | Manutenção do modo `unidade_quarto` e dos custos (D135), sempre com o papel de operações. |
| `app/workers/media_purge.py` | Expurgo das imagens do chat (D101, LGPD): `MEDIA_RETENTION_DAYS` depois do envio, o arquivo sai. |
| `app/workers/operator_health.py` | Leitura dos fatos do Cockpit `/operador/saude` (D122). |
| `app/workers/pipeline.py` | Pipeline de resposta ligado ao banco (SPEC, seção 3, passos 5 a 11). |
| `app/workers/processor.py` | Processamento de um lote de mensagens de uma conversa (SPEC, seção 3, passos 3-4). |
| `app/workers/proposals.py` | Fila "Propostas / Lances pendentes" e números da Atividade (D129, P-02 subfluxo de lance). |
| `app/workers/queue.py` | Fila de processamento sobre Redis (D002): debounce, prioridade, limite anti-abuso. |
| `app/workers/reminders.py` | Lembrete diário das 9h ao gestor e leitura da resposta (RF16). |
| `app/workers/reports.py` | Relatório semanal (RF18): agrega a semana, grava em `weekly_report` e envia por e-mail. |
| `app/workers/responder.py` | Envio de uma resposta ao hóspede: gateway → mensagem de saída → audit_log (regra 8). |
| `app/workers/resumo_quarto.py` | Coleta do resumo semanal de 4 linhas do QR do quarto (D136), sob RLS da imobiliária. |
| `app/workers/retention.py` | Retenção diária: nome e telefone saem das conversas paradas (SPEC, seção 9). |
| `app/workers/runner.py` | Laço do worker: move o debounce vencido para a fila, consome e confirma trabalhos. |
| `app/workers/sharing.py` | Leitura e contagem da Tela-Ponte `/i/{slug}/{ref}` (D129). |
| `app/workers/sheets.py` | Planilha Google sincronizada (RF27). |
| `app/workers/simulator.py` | Simulador do painel (RF28, passo 4): o gestor conversa com o assistente como se fosse um |
| `app/workers/subject_rights.py` | Direitos do titular por telefone (RF21): consultar, exportar e apagar. |
| `app/workers/takeover.py` | Conversas em atendimento humano (D087): quem está com o assistente em silêncio e devolver ao |
| `app/workers/team.py` | Equipe da imobiliária: convidar e remover pessoas (painel e app móvel, D098). |
| `app/workers/tenant_admin.py` | Gestão de imobiliárias pelo operador no painel (D084). |
| `app/workers/test_drive.py` | Test-drive por link (D106): o link do operador, a visita e o expurgo escopado ao link. |
| `app/workers/unidade_quarto.py` | Leitura, telemetria e painel do modo `unidade_quarto` (D135). |
| `app/workers/visits.py` | Visita: confirmação e recusa pelo corretor, nova oferta ao cliente (D085 etapa 4, D089). |

## Rotas HTTP

| Método | Caminho | Arquivo:função |
|---|---|---|
| GET | `/` | `app/web/routes_auth.py:root` |
| GET | `/a/{slug}/{codigo}` | `app/web/routes_adesivo.py:adesivo` |
| POST | `/a/{slug}/{token}/ev/{evento}` | `app/web/routes_adesivo.py:beacon` |
| POST | `/a/{slug}/{token}/ev/{evento}/{vinculo}` | `app/web/routes_adesivo.py:beacon_vinculo` |
| GET | `/a/{slug}/{token}/go/parceiro/{vinculo}` | `app/web/routes_adesivo.py:go_parceiro` |
| GET | `/a/{slug}/{token}/go/recepcao` | `app/web/routes_adesivo.py:go_recepcao` |
| GET | `/ajuda` | `app/web/routes_public.py:help_index` |
| GET | `/ajuda/{slug}` | `app/web/routes_public.py:help_page` |
| GET | `/api/webchat/{key}/mensagens` | `app/api/webchat.py:list_messages` |
| POST | `/api/webchat/{key}/mensagens` | `app/api/webchat.py:send_message` |
| GET | `/api/webchat/{key}/midias/{media_id}` | `app/api/webchat.py:media_file` |
| POST | `/api/webchat/{key}/sessao` | `app/api/webchat.py:open_session` |
| POST | `/api/webhooks/atribuicao-turismo` | `app/api/atribuicao_webhook.py:receber` |
| GET | `/convite/{token}` | `app/web/routes_auth.py:invite_page` |
| POST | `/convite/{token}` | `app/web/routes_auth.py:accept_invite` |
| GET | `/demo` | `app/web/routes_demo.py:conversation` |
| GET | `/demo/conversa` | `app/web/routes_demo.py:fragment` |
| GET | `/demo/entrar/{token}` | `app/web/routes_demo.py:enter` |
| POST | `/demo/enviar` | `app/web/routes_demo.py:send` |
| POST | `/demo/recomecar` | `app/web/routes_demo.py:restart` |
| GET | `/fluxo` | `app/web/routes_public.py:flow_page` |
| GET | `/health` | `app/api/health.py:ready` |
| GET | `/health/live` | `app/api/health.py:live` |
| GET | `/i/{slug}/{ref}` | `app/web/routes_share.py:listing_page` |
| POST | `/i/{slug}/{ref}/chat/chip` | `app/web/routes_ficha_chat.py:chip` |
| POST | `/i/{slug}/{ref}/chat/evento` | `app/web/routes_ficha_chat.py:evento` |
| GET | `/i/{slug}/{ref}/chat/mensagens` | `app/web/routes_ficha_chat.py:listar` |
| POST | `/i/{slug}/{ref}/chat/mensagens` | `app/web/routes_ficha_chat.py:enviar` |
| POST | `/i/{slug}/{ref}/chat/sessao` | `app/web/routes_ficha_chat.py:abrir_sessao` |
| GET | `/i/{slug}/{ref}/chat/whatsapp` | `app/web/routes_ficha_chat.py:whatsapp` |
| GET | `/i/{slug}/{ref}/go/{destino}` | `app/web/routes_share.py:go` |
| GET | `/login` | `app/web/routes_auth.py:login_page` |
| POST | `/login` | `app/web/routes_auth.py:login` |
| GET | `/login/totp` | `app/web/routes_auth.py:totp_page` |
| POST | `/login/totp` | `app/web/routes_auth.py:totp_check` |
| GET | `/m/{slug}/{ref}/{nome}` | `app/web/routes_share.py:ficha_photo` |
| GET | `/o/{origem}` | `app/web/routes_adesivo.py:ficha_origem` |
| GET | `/operador` | `app/web/routes_operator.py:overview` |
| GET | `/operador/bpm` | `app/web/routes_atlas.py:atlas_page` |
| GET | `/operador/bpm/atlas.json` | `app/web/routes_atlas.py:atlas_json` |
| GET | `/operador/bpm/atlas.md` | `app/web/routes_atlas.py:atlas_md` |
| GET | `/operador/bpm/pulso.json` | `app/web/routes_atlas.py:pulso_json` |
| GET | `/operador/demo` | `app/web/routes_demo.py:links_page` |
| POST | `/operador/demo` | `app/web/routes_demo.py:create_link` |
| GET | `/operador/demo/{link_id}/resumo` | `app/web/routes_demo.py:summary_page` |
| GET | `/operador/demo/{link_id}/resumo.json` | `app/web/routes_demo.py:summary_json` |
| POST | `/operador/demo/{link_id}/revogar` | `app/web/routes_demo.py:revoke_link` |
| POST | `/operador/encerrar-suporte` | `app/web/routes_operator.py:end_support` |
| POST | `/operador/imobiliarias` | `app/web/routes_tenant_admin.py:create` |
| GET | `/operador/imobiliarias/nova` | `app/web/routes_tenant_admin.py:new_form` |
| GET | `/operador/imobiliarias/{tenant_id}` | `app/web/routes_tenant_admin.py:detail` |
| POST | `/operador/imobiliarias/{tenant_id}/arquivar` | `app/web/routes_tenant_admin.py:archive` |
| POST | `/operador/imobiliarias/{tenant_id}/dados` | `app/web/routes_tenant_admin.py:save_basic` |
| POST | `/operador/imobiliarias/{tenant_id}/desarquivar` | `app/web/routes_tenant_admin.py:unarchive` |
| GET | `/operador/imobiliarias/{tenant_id}/dossie-lgpd` | `app/web/routes_dossier.py:operator_page` |
| GET | `/operador/imobiliarias/{tenant_id}/dossie-lgpd.json` | `app/web/routes_dossier.py:operator_json` |
| POST | `/operador/imobiliarias/{tenant_id}/gestor` | `app/web/routes_tenant_admin.py:invite` |
| POST | `/operador/imobiliarias/{tenant_id}/numero/desconectar` | `app/web/routes_tenant_admin.py:disconnect_number` |
| POST | `/operador/imobiliarias/{tenant_id}/numero/teste` | `app/web/routes_tenant_admin.py:flag_test_number` |
| POST | `/operador/imobiliarias/{tenant_id}/numero/vincular` | `app/web/routes_tenant_admin.py:link_number` |
| POST | `/operador/imobiliarias/{tenant_id}/reativar` | `app/web/routes_tenant_admin.py:reactivate` |
| POST | `/operador/imobiliarias/{tenant_id}/suspender` | `app/web/routes_tenant_admin.py:suspend` |
| GET | `/operador/rastreio` | `app/web/routes_trace.py:trace_page` |
| POST | `/operador/rastreio` | `app/web/routes_trace.py:trace_search` |
| GET | `/operador/rastreio/conversa/{conversation_id}` | `app/web/routes_trace.py:conversation_timeline` |
| POST | `/operador/rastreio/exportar` | `app/web/routes_trace.py:trace_export` |
| GET | `/operador/saude` | `app/web/routes_cockpit.py:health_page` |
| GET | `/operador/saude.json` | `app/web/routes_cockpit.py:health_json` |
| GET | `/operador/simulador` | `app/web/routes_simulator.py:page` |
| POST | `/operador/simulador/assumir` | `app/web/routes_simulator.py:assume` |
| POST | `/operador/simulador/entrar` | `app/web/routes_simulator.py:enter` |
| POST | `/operador/simulador/enviar` | `app/web/routes_simulator.py:send` |
| GET | `/operador/simulador/estado` | `app/web/routes_simulator.py:state` |
| POST | `/operador/simulador/resetar` | `app/web/routes_simulator.py:reset` |
| GET | `/painel` | `app/web/routes_panel.py:home` |
| GET | `/painel/acessos` | `app/web/routes_privacy.py:support_accesses` |
| GET | `/painel/agenda` | `app/web/routes_agenda.py:agenda_page` |
| POST | `/painel/agenda/configuracoes` | `app/web/routes_agenda.py:save_config` |
| POST | `/painel/agenda/google/conectar` | `app/web/routes_agenda.py:google_connect` |
| POST | `/painel/agenda/google/desconectar` | `app/web/routes_agenda.py:google_disconnect` |
| GET | `/painel/agenda/google/retorno` | `app/web/routes_agenda.py:google_callback` |
| GET | `/painel/atividade` | `app/web/routes_activity.py:activity` |
| GET | `/painel/avisos` | `app/web/routes_settings.py:my_alerts` |
| POST | `/painel/avisos` | `app/web/routes_settings.py:save_my_alerts` |
| GET | `/painel/bloqueios` | `app/web/routes_data.py:blocks_page` |
| POST | `/painel/bloqueios` | `app/web/routes_data.py:add_block` |
| POST | `/painel/bloqueios/confirmar` | `app/web/routes_data.py:confirm_dates` |
| POST | `/painel/bloqueios/{block_id}/remover` | `app/web/routes_data.py:remove_block` |
| GET | `/painel/calendarios` | `app/web/routes_sync.py:calendar_page` |
| POST | `/painel/calendarios` | `app/web/routes_sync.py:add_calendar` |
| POST | `/painel/calendarios/sincronizar` | `app/web/routes_sync.py:sync_calendars_now` |
| POST | `/painel/calendarios/{feed_id}/remover` | `app/web/routes_sync.py:remove_calendar` |
| GET | `/painel/canais` | `app/web/routes_channels.py:channels_page` |
| POST | `/painel/canais/telegram` | `app/web/routes_channels.py:save_telegram_route` |
| POST | `/painel/canais/telegram/conectar` | `app/web/routes_channels.py:connect_telegram_route` |
| POST | `/painel/canais/telegram/desconectar` | `app/web/routes_channels.py:disconnect_telegram_route` |
| POST | `/painel/canais/web` | `app/web/routes_channels.py:save_web_route` |
| POST | `/painel/canais/web/chave` | `app/web/routes_channels.py:rotate_web_key_route` |
| POST | `/painel/canais/whatsapp` | `app/web/routes_channels.py:whatsapp_route` |
| GET | `/painel/configuracoes` | `app/web/routes_settings.py:settings_page` |
| POST | `/painel/configuracoes` | `app/web/routes_settings.py:save_settings` |
| GET | `/painel/configuracoes/horario` | `app/web/routes_settings.py:hours_page` |
| POST | `/painel/configuracoes/horario` | `app/web/routes_settings.py:save_hours` |
| GET | `/painel/configuracoes/menu` | `app/web/routes_settings.py:menu_page` |
| POST | `/painel/configuracoes/menu` | `app/web/routes_settings.py:save_menu` |
| POST | `/painel/configuracoes/modalidades` | `app/web/routes_settings.py:save_modalities` |
| GET | `/painel/configuracoes/perfil` | `app/web/routes_settings.py:profile_page` |
| POST | `/painel/configuracoes/perfil` | `app/web/routes_settings.py:save_profile` |
| POST | `/painel/conversas/{conversation_id}/devolver` | `app/web/routes_panel.py:resume_assistant` |
| POST | `/painel/conversas/{conversation_id}/ficha` | `app/web/routes_conversa.py:send_card` |
| POST | `/painel/conversas/{conversation_id}/imagem` | `app/web/routes_conversa.py:send_image` |
| GET | `/painel/conversas/{conversation_id}/imoveis` | `app/web/routes_conversa.py:property_search` |
| GET | `/painel/conversas/{conversation_id}/linha` | `app/web/routes_conversa.py:timeline_fragment` |
| POST | `/painel/conversas/{conversation_id}/mensagens` | `app/web/routes_conversa.py:send_text` |
| POST | `/painel/conversas/{conversation_id}/modelo` | `app/web/routes_conversa.py:send_template` |
| GET | `/painel/dados` | `app/web/routes_data.py:data_page` |
| POST | `/painel/dados` | `app/web/routes_data.py:upload` |
| POST | `/painel/dados/feed-xml` | `app/web/routes_data.py:import_feed` |
| GET | `/painel/dados/modelo` | `app/web/routes_data.py:download_template` |
| GET | `/painel/dados/{snapshot_id}` | `app/web/routes_data.py:preview` |
| POST | `/painel/dados/{snapshot_id}/{action}` | `app/web/routes_data.py:decide` |
| GET | `/painel/equipe` | `app/web/routes_settings.py:team_page` |
| GET | `/painel/escolher` | `app/web/routes_panel.py:choose_page` |
| POST | `/painel/escolher` | `app/web/routes_panel.py:choose` |
| GET | `/painel/expedicao` | `app/web/routes_expedicao.py:fila` |
| POST | `/painel/expedicao/{expedicao_id}` | `app/web/routes_expedicao.py:mudar` |
| GET | `/painel/imoveis` | `app/web/routes_divulgacao.py:kit_list` |
| GET | `/painel/imoveis/{ref}/ficha` | `app/web/routes_divulgacao.py:ficha` |
| GET | `/painel/imoveis/{ref}/fotos` | `app/web/routes_ficha_fotos.py:fotos` |
| POST | `/painel/imoveis/{ref}/fotos` | `app/web/routes_ficha_fotos.py:enviar` |
| GET | `/painel/imoveis/{ref}/fotos/arquivo/{nome}` | `app/web/routes_ficha_fotos.py:miniatura` |
| POST | `/painel/imoveis/{ref}/fotos/{foto_id}/apagar` | `app/web/routes_ficha_fotos.py:apagar` |
| POST | `/painel/imoveis/{ref}/fotos/{foto_id}/legenda` | `app/web/routes_ficha_fotos.py:legendar` |
| POST | `/painel/imoveis/{ref}/fotos/{foto_id}/mover` | `app/web/routes_ficha_fotos.py:mover` |
| GET | `/painel/imoveis/{ref}/placa` | `app/web/routes_divulgacao.py:placa` |
| GET | `/painel/implantacao` | `app/web/routes_onboarding.py:onboarding_page` |
| GET | `/painel/interessados` | `app/web/routes_comercial.py:lista` |
| GET | `/painel/interessados/{ficha_id}` | `app/web/routes_comercial.py:ficha` |
| POST | `/painel/interessados/{ficha_id}/assumir` | `app/web/routes_comercial.py:assumir` |
| POST | `/painel/interessados/{ficha_id}/devolver` | `app/web/routes_comercial.py:devolver` |
| POST | `/painel/interessados/{ficha_id}/ficha` | `app/web/routes_comercial.py:editar` |
| POST | `/painel/interessados/{ficha_id}/responder` | `app/web/routes_comercial.py:responder` |
| GET | `/painel/kit` | `app/web/routes_kit.py:pagina` |
| POST | `/painel/kit/avulso` | `app/web/routes_kit.py:avulso` |
| POST | `/painel/kit/parear` | `app/web/routes_kit.py:parear` |
| GET | `/painel/kit/{pedido_id}/arquivo/{tipo}` | `app/web/routes_kit.py:arquivo` |
| POST | `/painel/kit/{pedido_id}/confirmar` | `app/web/routes_kit.py:confirmar` |
| POST | `/painel/kit/{pedido_id}/marcar` | `app/web/routes_kit.py:marcar` |
| POST | `/painel/kit/{pedido_id}/sede` | `app/web/routes_kit.py:sede` |
| POST | `/painel/membros` | `app/web/routes_settings.py:invite_member` |
| GET | `/painel/membros/{user_id}/plantao` | `app/web/routes_settings.py:duty_page` |
| POST | `/painel/membros/{user_id}/plantao` | `app/web/routes_settings.py:save_duty` |
| POST | `/painel/membros/{user_id}/remover` | `app/web/routes_settings.py:remove_member` |
| POST | `/painel/membros/{user_id}/sessoes/encerrar` | `app/web/routes_settings.py:end_app_sessions` |
| GET | `/painel/menu` | `app/web/routes_panel.py:menu_page` |
| GET | `/painel/midias/{media_id}` | `app/web/routes_conversa.py:media_file` |
| GET | `/painel/passagens` | `app/web/routes_panel.py:handoff_list` |
| GET | `/painel/passagens/fila` | `app/web/routes_conversa.py:queue_fragment` |
| GET | `/painel/passagens/{handoff_id}` | `app/web/routes_conversa.py:conversation_page` |
| POST | `/painel/passagens/{handoff_id}/assumir` | `app/web/routes_panel.py:assume` |
| GET | `/painel/passagens/{handoff_id}/conversa` | `app/web/routes_conversa.py:conversation_fragment` |
| POST | `/painel/passagens/{handoff_id}/desfecho` | `app/web/routes_panel.py:outcome` |
| POST | `/painel/passagens/{handoff_id}/reatribuir` | `app/web/routes_conversa.py:reassign` |
| POST | `/painel/pausa` | `app/web/routes_panel.py:pause` |
| POST | `/painel/planilha-google` | `app/web/routes_sync.py:link_sheet` |
| POST | `/painel/planilha-google/{action}` | `app/web/routes_sync.py:sheet_action` |
| GET | `/painel/propostas` | `app/web/routes_proposals.py:proposals` |
| POST | `/painel/propostas/{proposal_id}/retornado` | `app/web/routes_proposals.py:returned` |
| GET | `/painel/resultados` | `app/web/routes_results.py:results` |
| GET | `/painel/simulador` | `app/web/routes_onboarding.py:simulator_page` |
| POST | `/painel/simulador` | `app/web/routes_onboarding.py:simulator_say` |
| POST | `/painel/situacao` | `app/web/routes_shadow.py:change_status` |
| GET | `/painel/sombra` | `app/web/routes_shadow.py:shadow_page` |
| GET | `/painel/sombra/respostas` | `app/web/routes_shadow.py:shadow_samples` |
| GET | `/painel/stream` | `app/web/routes_conversa.py:stream` |
| GET | `/painel/titular` | `app/web/routes_privacy.py:subject_page` |
| POST | `/painel/titular` | `app/web/routes_privacy.py:subject_action` |
| GET | `/painel/unidades` | `app/web/routes_unidades.py:pagina` |
| POST | `/painel/unidades` | `app/web/routes_unidades.py:criar` |
| POST | `/painel/unidades/parceiros` | `app/web/routes_unidades.py:novo_parceiro` |
| POST | `/painel/unidades/parceiros/{vinculo_id:uuid}` | `app/web/routes_unidades.py:editar_parceiro` |
| POST | `/painel/unidades/{unidade_id:uuid}` | `app/web/routes_unidades.py:salvar` |
| GET | `/painel/unidades/{unidade_id:uuid}/qr` | `app/web/routes_unidades.py:qr` |
| POST | `/painel/visitas/{booking_id}/confirmar` | `app/web/routes_agenda.py:confirm_visit` |
| POST | `/painel/visitas/{booking_id}/recusar` | `app/web/routes_agenda.py:decline_visit` |
| POST | `/painel/whatsapp` | `app/web/routes_onboarding.py:connect_whatsapp` |
| GET | `/politica-de-privacidade` | `app/web/routes_public.py:product_page` |
| GET | `/privacidade/{slug}` | `app/web/routes_privacy.py:privacy_notice` |
| GET | `/privacidade/{slug}/v{version}` | `app/web/routes_privacy.py:privacy_notice` |
| POST | `/sair` | `app/web/routes_auth.py:logout` |
| GET | `/senha/esqueci` | `app/web/routes_auth.py:forgot_page` |
| POST | `/senha/esqueci` | `app/web/routes_auth.py:forgot` |
| GET | `/senha/nova/{token}` | `app/web/routes_auth.py:reset_page` |
| POST | `/senha/nova/{token}` | `app/web/routes_auth.py:reset` |
| GET | `/status` | `app/web/routes_public.py:status_page` |
| GET | `/termos` | `app/web/routes_public.py:product_page` |
| GET | `/totp/cadastro` | `app/web/routes_auth.py:totp_setup_page` |
| POST | `/totp/cadastro` | `app/web/routes_auth.py:totp_setup` |
| POST | `/webhooks/cobranca` | `app/api/cobranca_webhook.py:receber` |
| POST | `/webhooks/telegram/{channel_id}` | `app/api/telegram_webhook.py:receive` |
| GET | `/webhooks/whatsapp` | `app/api/webhook.py:verify` |
| POST | `/webhooks/whatsapp` | `app/api/webhook.py:receive` |

## Migrações (Alembic, em ordem)

| Arquivo | Assunto |
|---|---|
| `migrations/versions/20261121_0001_modelo_de_dados_inicial.py` | Modelo de dados inicial, RLS e trilha de auditoria encadeada (M1). |
| `migrations/versions/20261121_0002_bloqueios_da_planilha_no_snapshot.py` | bloqueios da planilha no snapshot |
| `migrations/versions/20261121_0003_origem_e_processamento_de_mensagens.py` | origem e processamento de mensagens |
| `migrations/versions/20261122_0004_tempos_da_passagem_ao_corretor.py` | tempos da passagem ao corretor |
| `migrations/versions/20261122_0005_leitura_do_operador.py` | leitura da lista de imobiliárias pelo operador (RF23) e rota por slug |
| `migrations/versions/20261122_0006_desligar_relatorio_semanal_por_email.py` | desligar relatorio semanal por email |
| `migrations/versions/20261122_0007_links_de_calendario_e_planilha_google.py` | links de calendário (RF26) e planilha Google (RF27) |
| `migrations/versions/20261122_0008_escala_de_plantao_do_corretor.py` | escala de plantao do corretor |
| `migrations/versions/20261122_0009_links_do_kit_de_demonstracao.py` | links do kit de demonstracao |
| `migrations/versions/20261124_0010_status_de_entrega.py` | status de entrega das mensagens de saida |
| `migrations/versions/20261204_0011_entrega_simulada.py` | status de entrega simulada (simulador do operador) |
| `migrations/versions/20261204_0012_modalidades.py` | modalidades: temporada, locação anual e venda (D052) |
| `migrations/versions/20261205_0013_reserva_de_mensagem.py` | reserva da mensagem de entrada pelo worker (idempotência do turno) |
| `migrations/versions/20261205_0014_perfil_institucional.py` | perfil institucional da imobiliária (D058) |
| `migrations/versions/20261206_0015_canais_por_imobiliaria.py` | canais de atendimento por imobiliária: WhatsApp, Telegram e (futuro) web (D061) |
| `migrations/versions/20261207_0016_menu_config_por_imobiliaria.py` | menu_config: cardápio numérico configurável por imobiliária (D064) |
| `migrations/versions/20261209_0017_chat_do_site.py` | chat do site (webchat): rota pública pela chave do canal (D082) |
| `migrations/versions/20261209_0018_contato_de_retorno_na_passagem.py` | contato de retorno na passagem: canais sem retorno pela conversa (D083) |
| `migrations/versions/20261209_0019_gestao_de_imobiliarias_pelo_operador.py` | gestão de imobiliárias pelo operador no painel (D084) |
| `migrations/versions/20261209_0020_agenda_de_visitas.py` | agenda de visitas: recurso, regras de disponibilidade e agendamentos (D085) |
| `migrations/versions/20261209_0021_retomada_humana_configuravel.py` | retomada humana configurável: minutos de silêncio após resposta pelo app (D087) |
| `migrations/versions/20261209_0022_agenda_externa_e_recusa.py` | agenda externa do corretor (Google Agenda) e recusa com nova oferta (D089) |
| `migrations/versions/20261211_0023_arquivar_imobiliaria.py` | arquivar imobiliária (D097) |
| `migrations/versions/20261212_0024_app_sessions.py` | sessões e aparelhos do app móvel (D098) |
| `migrations/versions/20261212_0025_media_and_address.py` | imagens no chat e endereço opcional do imóvel (D101) |
| `migrations/versions/20261216_0026_test_drive_por_link.py` | test-drive por link para imobiliária real (D106) |
| `migrations/versions/20261218_0027_resumo_do_test_drive.py` | resumo executivo congelado do test-drive (D119) |
| `migrations/versions/20261218_0028_decision_ledger.py` | livro de decisões por turno (D123) |
| `migrations/versions/20261220_0029_divulgacao_do_imovel.py` | divulgação do imóvel: slug imutável e contadores anônimos da Tela-Ponte (D129) |
| `migrations/versions/20261221_0030_fila_de_propostas.py` | fila de propostas/lances: intenção não vinculante, sem IA negociar (D129) |
| `migrations/versions/20261222_0031_tenant_zero_comercial.py` | Tenant Zero comercial (P-10B, D130): modo do tenant, Takeover por conversa e fichas |
| `migrations/versions/20261223_0032_kit_fisico.py` | Kit Físico em lote (P-05 evoluído, D131): plano, pedido do kit e pareamento de adesivos |
| `migrations/versions/20261224_0033_unidade_quarto.py` | Modo unidade_quarto, curadoria de parceiros, telemetria limpa e custos do LLM (D135) |
| `migrations/versions/20261225_0034_frescor_atribuicao.py` | Frescor do parceiro (iCal e comando), atribuição cross-container e rota do placement (D136) |
| `migrations/versions/20261226_0035_ficha_web_fotos.py` | Ficha Web com fotos (D137, PR-C1) |
| `migrations/versions/20261227_0036_ficha_chat_telemetria.py` | Chat embutido na Ficha Web: telemetria (D139, PR-C2) |
| `migrations/versions/20261228_0037_conector_vrsync.py` | Conector Universal VRSync sobre btv-sync (Fase N+2). |
| `migrations/versions/20261229_0038_rls_hardening_lookup_role.py` | Hardening real de RLS: política de rota sem wildcard, gatilhos append-only. |
| `migrations/versions/20261229_0039_rls_expurgo_ops_contexto_estrito.py` | Correções pós-primeira rodada de CI do hardening de RLS (follow-up imediato). |

## Testes


### `tests/unit/`

| Arquivo | Cobre |
|---|---|
| `tests/unit/domain/comercial/conftest.py` | Catálogos sintéticos para os testes do atendimento comercial (D130). |
| `tests/unit/domain/comercial/test_catalogo.py` | Schema estrito do catálogo comercial (D130/D131). |
| `tests/unit/domain/comercial/test_fechamento.py` | Fechamento pelo chat (D130): benefício → demo + Kit → plano → e-mail/CNPJ → link oficial |
| `tests/unit/domain/comercial/test_funil_livro.py` | Janela de 24 h, prioridade e funil da caixa de Interessados; linha anônima do livro (D130). |
| `tests/unit/domain/comercial/test_regras_dmn.py` | Regras `DMN-C01..C08`, política de preço e trava de saída (D130). |
| `tests/unit/domain/comercial/test_triagem.py` | Triagem suave e origem (D130). |
| `tests/unit/domain/comercial/test_vinculo_capacidades.py` | Portão anti-vaporware (D130): `catalogo_comercial.yaml ↔ marketing/CAPACIDADES.md`. |
| `tests/unit/domain/test_agenda.py` | Agenda de visitas (D085): cálculo de horários livres, oferta e validade do pré-agendamento. |
| `tests/unit/domain/test_audit_integrity.py` | Verificador puro da corrente do audit_log (D121) e máscara única de ator. |
| `tests/unit/domain/test_calendar_sync.py` | Agenda externa (D089), parte pura: evento sem dado pessoal, limite de novas ofertas e o |
| `tests/unit/domain/test_callback.py` | Contato de retorno na passagem (D083): canais sem retorno pela conversa (site, Telegram). |
| `tests/unit/domain/test_catalog_citation.py` | D060: visita/proposta citando um código do catálogo aprovado sem busca antes. |
| `tests/unit/domain/test_chat_format.py` | Formatação segura da conversa (D107): negrito, itálico, links https e XSS. |
| `tests/unit/domain/test_d080.py` | D080: desvios da bateria de 65 blocos com IA real (Maritaca S5-br-sp). |
| `tests/unit/domain/test_d101_chat_web.py` | D101 ponta-a-ponta no chat web e nos textos ao cliente (regressão com dados sintéticos). |
| `tests/unit/domain/test_decision.py` | Decisão do próximo passo (SPEC, seção 3, passo 7, e seção 7, item 6). |
| `tests/unit/domain/test_decision_ledger.py` | Livro de decisões (D123): saneamento puro, resultado do validador e detalhes elevados. |
| `tests/unit/domain/test_demo_summary.py` | Agregação pura do resumo do test-drive (D119): mesma entrada, mesmo JSON. |
| `tests/unit/domain/test_encargos_exibicao.py` | Exibição dos encargos na Ficha Web e nas respostas do assistente (N+1). |
| `tests/unit/domain/test_expedicao.py` | Máquina de estados do envelope do Kit Físico pelos Correios (D130/D131). |
| `tests/unit/domain/test_extraction.py` | — |
| `tests/unit/domain/test_f1_fixes.py` | D064 (F1): regressões fixadas — áudio sem transcrição, reação curta nunca abre |
| `tests/unit/domain/test_ficha_com_estimativa.py` | D112: a ficha pedida de um imóvel já cotado repete a mesma estimativa (imob-c14). |
| `tests/unit/domain/test_focused_quote.py` | — |
| `tests/unit/domain/test_guardrails.py` | D058: referência citada antes do corretor, comercial só com imóvel/captação explícitos e |
| `tests/unit/domain/test_handoff_card.py` | D071: regras do cartão de passagem (espera, canal, wa.me, estimativa e permissões). |
| `tests/unit/domain/test_holidays.py` | Suíte dedicada ao resolvedor determinístico de datas relativas e feriados (D067). |
| `tests/unit/domain/test_hours.py` | Horário dos corretores (RF12, RF24) em tempo comercial, fuso America/Sao_Paulo. |
| `tests/unit/domain/test_lgpd_dossier.py` | Dossiê LGPD & Governança (D120), montagem pura: fidelidade, lacunas, lista fechada da trilha, |
| `tests/unit/domain/test_menu.py` | D064: cardápio numérico determinístico — navegação sem IA, preservação de contexto |
| `tests/unit/domain/test_metering.py` | Consumo do Cockpit (D124): taxas, limiares de fallback com amostra mínima e somas. |
| `tests/unit/domain/test_modalities.py` | Modalidades (D052): temporada, locação anual e venda, resolvidas pelo código. |
| `tests/unit/domain/test_negociacao_por_texto.py` | D115 (imob-c33, imob-c37, imob-b09-09): pedido de desconto ou de "fechar por R$ X" vai ao |
| `tests/unit/domain/test_neighborhood.py` | Bairro na busca de temporada (D079): filtro estrito, aviso sem opções no bairro e sinônimos. |
| `tests/unit/domain/test_operator_health.py` | Semáforo e montagem do Cockpit do operador (D122): limites das três janelas. |
| `tests/unit/domain/test_para_resolver.py` | Fase 4 (D073): lista "Para resolver" do Início. Um teste por tipo de item, depois a ordem. |
| `tests/unit/domain/test_polish.py` | Ajustes depois dos testes com o modelo real (D054): cidade no bairro, exigências sem base, |
| `tests/unit/domain/test_price_order_and_scope.py` | D055: "mais barato/mais caro" vira busca ordenada por preço; assunto fora do escopo |
| `tests/unit/domain/test_pricing.py` | Cálculo do valor estimado (SPEC, seção 6, "Valor estimado"). |
| `tests/unit/domain/test_quem_e_voce.py` | D114 (imob-c34): "Quem é você? É um robô?" responde quem é o assistente, sem passagem. |
| `tests/unit/domain/test_render.py` | Cards e textos por template (RF08, RF09, RF13). |
| `tests/unit/domain/test_rotation_notices.py` | — |
| `tests/unit/domain/test_search.py` | Busca e ranking (SPEC, seção 6, "Busca e ranking"). |
| `tests/unit/domain/test_session_memory.py` | D056: perguntas laterais por temperatura (quente → corretor; fria → resposta curta; fora do |
| `tests/unit/domain/test_state.py` | Estado da conversa (`conversation.state_json`) e mescla da extração (RF04). |
| `tests/unit/domain/test_telegram_polish.py` | D062: fotos/link do imóvel em foco sem IA, `/start` do Telegram sem IA e sem mexer no |
| `tests/unit/domain/test_tenant_admin.py` | Regras puras da gestão de imobiliárias pelo operador (D084). |
| `tests/unit/domain/test_test_drive.py` | Test-drive por link (D106): validade, limite, modo, elegibilidade, cota e telefones. |
| `tests/unit/domain/test_validator.py` | Validador do texto livre do LLM (SPEC, seção 7, item 3). |
| `tests/unit/domain/test_visit_chat.py` | Agenda de visitas na conversa (D085, etapa 3): escolha do cliente lida sem IA, oferta, |
| `tests/unit/domain/test_webchat.py` | Regras puras do chat do site (D082): chave, origens autorizadas, sessão e texto. |
| `tests/unit/importer/test_cells.py` | — |
| `tests/unit/importer/test_cli.py` | — |
| `tests/unit/importer/test_convert.py` | Conversão de catálogo de demonstração: temporada → venda e locação anual (D053). |
| `tests/unit/importer/test_max_properties.py` | Limite de linhas da aba Imoveis configurável por `IMPORTER_MAX_PROPERTIES` (D116). |
| `tests/unit/importer/test_modalities_import.py` | Planilha com imóveis de venda e locação anual (D052). |
| `tests/unit/importer/test_validate.py` | — |
| `tests/unit/importer/test_vrsync_engine.py` | Fase N+2 — funções puras do motor (teto auditável de failed_refs). |
| `tests/unit/importer/test_vrsync_importer.py` | Importador de feed XML VRSync / CanalPro (D118): portões 1 a 5. |
| `tests/unit/importer/test_workbook.py` | — |
| `tests/unit/services/vrsync/test_feed_vrsync.py` | Fase N+2 - conector VRSync: parser streaming e camada pura (S5/D101). |
| `tests/unit/test_access.py` | — |
| `tests/unit/test_activity.py` | Atividade do Atendimento (D127): régua de horário comercial e agregação, sem banco. |
| `tests/unit/test_adversarial_guardrails.py` | Suíte adversarial, camada de unidade: o validador e o livro de decisões REAIS diante de saídas |
| `tests/unit/test_agent_docs.py` | O guia dos agentes (`AGENTS.md`, `docs/agentes/`) não pode mentir: todo caminho, função e alvo |
| `tests/unit/test_app_catalog.py` | Catálogo do app (D098): preço do cadastro, destaques e busca sem acento. |
| `tests/unit/test_app_events.py` | Eventos do app móvel (D098): formato, só depois do commit e o laço dono do Redis. |
| `tests/unit/test_app_rules.py` | Regras do app móvel (D098): janela de 24 h, quem responde, quem vê. |
| `tests/unit/test_app_tokens.py` | Tokens do app móvel (D098): JWT HS256 de 15 min, etapas de 5 min e refresh com prefixo. |
| `tests/unit/test_app_version.py` | Fonte única de versão (N+1): APP_VERSION manda em produção; fallback só para dev. |
| `tests/unit/test_atlas_bpm.py` | Atlas BPM do operador (D134): inventário fiel ao repositório, página compatível com a CSP. |
| `tests/unit/test_btv_manifests.py` | Validacao offline dos manifestos BTV: btv.host.manifest.v1, btv.data.catalog.v1 e |
| `tests/unit/test_canais_selo.py` | D074: selo do cartão do Telegram em Canais (mesmo critério de "parado" do menu e do Início). |
| `tests/unit/test_capture_webhook.py` | — |
| `tests/unit/test_charts.py` | — |
| `tests/unit/test_chat_js_sem_html.py` | D107: o JavaScript da conversa (webchat do site e test-drive) só cria nós DOM. |
| `tests/unit/test_cli_dispatch.py` | Despacho dos comandos da CLI — regressão do bug de produção v1.0.1. |
| `tests/unit/test_cobranca_webhook.py` | Assinatura e corpo do webhook de cobrança; referência e fake do provedor (D130). |
| `tests/unit/test_compliance_clock.py` | Testes do relogio de conformidade (Alerta 4): scripts/compliance_clock.py. |
| `tests/unit/test_compose.py` | O docker-compose leva ao contêiner as variáveis de que a aplicação depende (D061/D062). |
| `tests/unit/test_config.py` | — |
| `tests/unit/test_convert_higiene.py` | Bloco N+1 — política zero-estimativa e higiene do conversor de catálogo (D053/D101). |
| `tests/unit/test_cost_cap_alerts.py` | Testes do push de teto de custo (Alerta 2): funcoes puras. |
| `tests/unit/test_cota_pilotos.py` | Motor de cota em inteiros sobre btv-meter (PR B): política, escada, idempotência e telemetria |
| `tests/unit/test_crypto.py` | — |
| `tests/unit/test_db_url.py` | — |
| `tests/unit/test_divulgacao.py` | DMN-05 (D129): textos de divulgação, placa e ficha, a partir só do cadastro aprovado. |
| `tests/unit/test_engine_guarda_entrada.py` | D138: o motor chama a guarda de entrada uma única vez por turno, logo depois de tirar o carimbo |
| `tests/unit/test_entrada_nul.py` | Bug achado pela bateria do piloto: byte nulo (`\x00`) no texto virava erro 500 (o Postgres |
| `tests/unit/test_factories_slug.py` | O slug de teste não pode carregar dígitos: ele vai no link do aviso de privacidade da 1ª |
| `tests/unit/test_fcm_push.py` | FCM HTTP v1 (D099): OAuth2 da conta de serviço, cache do token, payload sem PII, aparelho |
| `tests/unit/test_ficha_chat_dominio.py` | Chat embutido da Ficha Web (D139): `session_ref`, chips, teto de turnos, alerta de 70% e |
| `tests/unit/test_ficha_chat_guard_web.py` | BTV Guard no turno web / ficha chat (Bloco B): o canal web percorre a MESMA entrada, |
| `tests/unit/test_ficha_web_dominio.py` | Ficha Web com fotos (D137, PR-C1): domínio puro. |
| `tests/unit/test_frescor_atribuicao_dominio.py` | Domínio puro do PR-B (D136): comando de frescor, contrato de atribuição, trava de linha |
| `tests/unit/test_google_calendar.py` | Cliente HTTP do Google Agenda (D089) com transporte de mentira: free/busy, erros de |
| `tests/unit/test_google_sheet.py` | — |
| `tests/unit/test_guardrails_entrada.py` | Guarda de entrada pt-BR (D138): modos, kill switch, `guard_fail`, motivos do shadow, canal |
| `tests/unit/test_handoff_breaker.py` | Breaker do aviso sem corretor de plantao (D141): decisorio puro e testavel. |
| `tests/unit/test_hardening_btv.py` | Prova de que a borda reforçada (btv-redact) nunca ecoa segredos, sem falso positivo em |
| `tests/unit/test_health.py` | — |
| `tests/unit/test_http_fetch.py` | — |
| `tests/unit/test_ical.py` | — |
| `tests/unit/test_impressos_sem_inline.py` | Botões de impressão das folhas A4 e regras CSP (polimento fundador v1.0.1). |
| `tests/unit/test_kit_fisico.py` | Kit Físico (D131): lote vetorial de adesivos com sangria, romaneio A4 e trava D101. |
| `tests/unit/test_landing_seo.py` | SEO técnico da vitrine (`marketing/site/`, gerada por `make site`): JSON-LD fiel ao FAQ, |
| `tests/unit/test_lifecycle.py` | — |
| `tests/unit/test_link_checker.py` | — |
| `tests/unit/test_llm_client.py` | — |
| `tests/unit/test_logging.py` | — |
| `tests/unit/test_mailer.py` | — |
| `tests/unit/test_markdown.py` | — |
| `tests/unit/test_masking.py` | — |
| `tests/unit/test_media_lgpd.py` | D101: imagem no chat. Tipo pelos magic bytes, limite de 5 MB e nenhum metadado no arquivo |
| `tests/unit/test_media_storage_resiliencia.py` | Disco que falha de propósito no `LocalMediaStorage` (D101/D102, adendo D103). |
| `tests/unit/test_messages.py` | — |
| `tests/unit/test_meta_errors.py` | — |
| `tests/unit/test_midia_recebida.py` | D102: imagem recebida do cliente — leitura da foto do Telegram, download pela Bot API sem |
| `tests/unit/test_module_boundaries.py` | Fronteira do pacote `app/domain/` (CLAUDE.md, D121): puro, sem I/O nem camada de fora. |
| `tests/unit/test_navegacao.py` | D072: vocabulário do segmento, contagem do Início no menu e rótulos do modo suporte. |
| `tests/unit/test_normalizacao_ptbr.py` | Normalização pt-BR de entrada (D138): estratégias puras, fachada, limites e orçamento. |
| `tests/unit/test_onboarding.py` | — |
| `tests/unit/test_openai_compatible_llm.py` | D077: cliente openai_compatible (Maritaca) com transporte simulado: nada sai para a rede. |
| `tests/unit/test_painel_acessibilidade.py` | Fase 0 do redesenho (WCAG 2.1 AA): contraste dos tokens do painel nos temas claro e escuro e |
| `tests/unit/test_phones.py` | — |
| `tests/unit/test_piloto_app.py` | `make check-piloto`, camada do app móvel (D099): variáveis sem valor na saída, Caddyfile do |
| `tests/unit/test_piloto_conferencia.py` | Conferência antes do piloto (D090), partes sem banco: marca antiga, ativos da marca v3, |
| `tests/unit/test_processos_bpm.py` | A documentação de processos (`docs/processos/`) não pode apodrecer. |
| `tests/unit/test_proposal.py` | DMN-02 (D129): detecção determinística de lance/proposta e templates versionados da trava. |
| `tests/unit/test_provisioning.py` | Funções puras do `provision-demo` (D119): perfil, detecção do catálogo, modalidades e |
| `tests/unit/test_pse_gate.py` | Portão da pse-suite (scripts/pse_gate.py): achado novo e triagem velha reprovam. |
| `tests/unit/test_pse_provas.py` | Provas objetivas da triagem da pse-suite (docs/pse/TRIAGEM-PSE.md). |
| `tests/unit/test_publicar_landing.py` | `scripts/publicar_landing.sh`: travas de entrada, destino protegido e portão anti-marcador. |
| `tests/unit/test_regressao_adversaria_ptbr.py` | Regressão adversária pt-BR (D138): travas de FPR, FNR e cobertura de PII nas fixtures. |
| `tests/unit/test_reminder.py` | — |
| `tests/unit/test_report.py` | — |
| `tests/unit/test_retention.py` | — |
| `tests/unit/test_security.py` | — |
| `tests/unit/test_sharing.py` | Domínio da Tela-Ponte (D129): DMN-04, origem, tipo de visitante, destinos e vista pública. |
| `tests/unit/test_silent_ledger.py` | Sentinela do livro de decisoes (D141): checagem pura dos quatro cenarios. |
| `tests/unit/test_simulacao_vitrine.py` | O micro-teste da vitrine (marketing/site/index.html) é o que o motor responde hoje (C45). |
| `tests/unit/test_simulation.py` | Regras puras do simulador comercial do operador. |
| `tests/unit/test_site_gerado.py` | Portão da vitrine gerada (D140): `make site` em dia, fontes 1:1, texto visível limpo e higiene. |
| `tests/unit/test_telegram_adapter.py` | Adaptador do Telegram (D061): leitura do update, segredo do webhook, chats do piloto, |
| `tests/unit/test_test_restore_script.py` | scripts/test-restore.sh (D121) com um `docker` falso: isolamento e limpeza no trap EXIT. |
| `tests/unit/test_trace_domain.py` | Regras do rastreio sem banco (app/domain/trace.py). |
| `tests/unit/test_transcriber.py` | — |
| `tests/unit/test_unidade_quarto_dominio.py` | Domínio puro do modo `unidade_quarto` (D135): DMN-07, DMN-08, curadoria, telemetria e custos. |
| `tests/unit/test_visit_escalation.py` | Motivo dado ao corretor quando a equipe combina a visita (D089, ajustado na D090). |
| `tests/unit/test_whatsapp_gateway.py` | — |
| `tests/unit/test_whatsapp_webhook.py` | — |
| `tests/unit/web/test_formularios_autenticacao.py` | Garantia dos templates de autenticação: envio pelo teclado e tipos explicitos. |

### `tests/integration/`

| Arquivo | Cobre |
|---|---|
| `tests/integration/app_client.py` | Cliente de teste da API do app móvel (D098): login em 3 etapas, Bearer e relógio controlado. |
| `tests/integration/conftest.py` | Banco real migrado; engines por papel (app sem BYPASSRLS, ops, dono). |
| `tests/integration/panel_client.py` | Cliente do painel para testes: CSRF, login com senha + TOTP e relógio controlado. |
| `tests/integration/test_adversarial_guardrails.py` | Suíte adversarial: ataque plausível → modelo mal-comportado → validador REAL → saída limpa. |
| `tests/integration/test_agenda_etapa4.py` | Agenda, etapa 4 (D085) e agenda externa (D089), de ponta a ponta com banco real: |
| `tests/integration/test_agenda_service.py` | Agenda de visitas, serviço (D085, etapa 2): oferta com rodízio, pré-agendamento com travas, |
| `tests/integration/test_alerts.py` | Alertas ao operador: plataforma (fila, disco, backup) e imobiliárias, sem repetir. |
| `tests/integration/test_app_auth.py` | Login do app móvel (D098): 3 etapas, operador barrado, rotação do refresh e revogação. |
| `tests/integration/test_app_contrato.py` | Contrato do app móvel: `mobile/docs/contrato-api.md` conferido contra a API real (D098). |
| `tests/integration/test_app_gestao.py` | Catálogo, agenda, equipe, plantão, push e configurações no app móvel (D098). |
| `tests/integration/test_app_isolamento.py` | Isolamento entre imobiliárias em todas as rotas do app (RLS com FORCE) e tempo real (SSE). |
| `tests/integration/test_app_passagens.py` | Passagens e conversa no app móvel (D098): papéis, assumir concorrente, envio idempotente por |
| `tests/integration/test_app_rate_limit.py` | Limite de ritmo da API do app (pse-suite S-02, OWASP API4). |
| `tests/integration/test_atlas_bpm.py` | Atlas BPM `/operador/bpm` (D134) contra o app real: RBAC, menu, CSP e Pulso sem dado pessoal. |
| `tests/integration/test_audit_integrity.py` | verify-audit-chain (D121): recálculo fora do banco igual a `audit_log_verify`, na CLI. |
| `tests/integration/test_audit_log.py` | Trilha de auditoria: só inclusão, encadeada por hash, detecta adulteração. |
| `tests/integration/test_bateria_jornadas.py` | Bateria do piloto, pilar 2: jornadas que atravessam camadas (app + painel + banco). |
| `tests/integration/test_bateria_lgpd.py` | Bateria do piloto, pilar 4: prova de **zero PII** numa jornada inteira do app. |
| `tests/integration/test_bateria_resiliencia.py` | Bateria do piloto, pilar 5: resiliência. |
| `tests/integration/test_bateria_seguranca.py` | Bateria do piloto, pilar 1: matriz de segurança sobre **todas** as rotas com id. |
| `tests/integration/test_bateria_sessoes.py` | Bateria do piloto, pilar 3: ciclo de vida da sessão do app além do caminho feliz. |
| `tests/integration/test_calendar_sync.py` | Calendários iCal (RF26): bloqueios do Airbnb em até 15 min, falhas e validade das datas. |
| `tests/integration/test_catalogo_telas.py` | Fase 6 do redesenho (D075): Datas e calendários com abas e Planilha com resumo no topo e barra |
| `tests/integration/test_channels_service.py` | Serviço de canais (D061) direto, sem o painel: estados, mensagens de erro claras e limpeza. |
| `tests/integration/test_chat_midia_e_endereco.py` | D101: imagem no chat (app, painel e chat do site) e endereço privado do imóvel. |
| `tests/integration/test_check_isolation.py` | Script de auditoria de isolamento (scripts/check_isolation.sh): roda com o papel da aplicação, |
| `tests/integration/test_cli.py` | Comandos de administração: operador e redefinição do autenticador. |
| `tests/integration/test_comercial.py` | Tenant Zero (D130) ponta a ponta, contra o banco real. |
| `tests/integration/test_configuracoes_canais.py` | Fase 5 do redesenho (D074): Configurações em abas (um Salvar cada), Equipe e plantão em página |
| `tests/integration/test_confirmacoes.py` | Fase 0 do redesenho: as ações perigosas pedem confirmação nomeando o alvo (painel.js lê os |
| `tests/integration/test_convert_demo.py` | `convert-demo-listings` (D053): catálogo legado de temporada vira venda/locação anual numa |
| `tests/integration/test_decision_ledger.py` | Livro de decisões (D123) contra o banco real, o processador e o pipeline de verdade. |
| `tests/integration/test_delivery_status.py` | Status de entrega (enviada, entregue, lida, falhou) gravado na mensagem e na trilha imutável. |
| `tests/integration/test_demo.py` | Modo demonstração (RF25): criar, renovar e ligar o número de teste. |
| `tests/integration/test_demo_summary.py` | Resumo executivo do test-drive (D119), portões 4 a 6: precisão contra as tabelas, link sem |
| `tests/integration/test_divulgacao_painel.py` | Central "Divulgar este imóvel" no painel (D129, DMN-05), contra o banco real. |
| `tests/integration/test_ficha_chat.py` | Chat embutido na Ficha Web (D139, PR-C2), contra o banco e o Redis reais. |
| `tests/integration/test_ficha_web.py` | Ficha Web com fotos (D137, PR-C1), contra o banco real. |
| `tests/integration/test_fluxo.py` | Página pública /fluxo (D094, D095): os processos em níveis (BPMN e DMN) explicados para quem |
| `tests/integration/test_frescor_atribuicao.py` | PR-B (D136) ponta a ponta contra o banco real. |
| `tests/integration/test_handoffs.py` | Passagem ao corretor (M6): aviso, rodízio, escalonamento, assumir, desfecho e pausa. |
| `tests/integration/test_import_service.py` | Importação e aprovação no banco (M2): rascunho, aprovação registrada, bloqueios. |
| `tests/integration/test_infra.py` | Integração com Postgres e Redis reais: health, papéis do banco e heartbeat. |
| `tests/integration/test_inicio_para_resolver.py` | Fase 4 do redesenho (D073): Início do gestor como lista "Para resolver" + situação geral. |
| `tests/integration/test_institutional_profile.py` | D058 ponta a ponta: perfil institucional no painel, na CLI e na resposta do simulador. |
| `tests/integration/test_kit_fisico.py` | Kit Físico em lote (D131) ponta a ponta, contra o banco real. |
| `tests/integration/test_landing.py` | Página inicial pública (D091, revista na D092): o que é o Assistente Certo para imobiliárias de |
| `tests/integration/test_lgpd_dossier.py` | Dossiê LGPD & Governança (D120), portões 1 a 5 contra o banco real e as rotas. |
| `tests/integration/test_live_simulator.py` | Simulador comercial do operador (`/operador/simulador`): acesso, pipeline real, saída |
| `tests/integration/test_marca_balcao_certo.py` | Fase 1 do redesenho (D070): marca e casca nova nas telas de acesso, públicas e do painel, |
| `tests/integration/test_marca_v3.py` | Marca v3 do Assistente Certo (D088, símbolo A-Z na D133): ativos sem estilo nem script |
| `tests/integration/test_media_purge_resiliencia.py` | Expurgo das imagens com disco que falha de propósito (D101, adendo D103), contra o Postgres |
| `tests/integration/test_midia_recebida.py` | D102: imagem recebida do cliente (WhatsApp e Telegram), do webhook ao disco. |
| `tests/integration/test_migrations.py` | Migrações: modelos e banco sem divergência; ida e volta limpas. |
| `tests/integration/test_modalities.py` | Modalidades (D052) ponta a ponta: demo de venda e locação anual, simulador do operador, |
| `tests/integration/test_navegacao_areas.py` | Fase 3 do redesenho (D072): barra lateral por áreas com contagens, barra inferior no celular, |
| `tests/integration/test_operador_arquivar.py` | Arquivar e desarquivar imobiliária e o filtro da tela Saúde (D097): o padrão mostra só as |
| `tests/integration/test_operador_fase7.py` | Fase 7 do redesenho (D076): casca do operador, Saúde com "Entrar…", Rastreio com o motivo da |
| `tests/integration/test_operador_imobiliarias.py` | Gestão de imobiliárias pelo operador (D084): criar com convite, convite do gestor, editar, |
| `tests/integration/test_operator_cockpit.py` | Cockpit do operador `/operador/saude` (D122) contra o banco real e as rotas. |
| `tests/integration/test_painel_agenda.py` | Painel da agenda de visitas (D085 etapa 4, D089): configurações do gestor, conexão do Google |
| `tests/integration/test_painel_conversa.py` | Chat embutido no painel (D100): ler e responder o cliente pelo navegador, com as mesmas regras |
| `tests/integration/test_panel_activity.py` | Atividade do Atendimento (D127) contra o banco real e a rota `/painel/atividade`. |
| `tests/integration/test_panel_auth.py` | Acesso ao painel (SPEC, seção 5): e-mail + senha + TOTP obrigatório para todos. |
| `tests/integration/test_panel_manager.py` | Painel do gestor: planilha, datas, passagens, pausa, configurações e avisos (RF13-RF19, RF24). |
| `tests/integration/test_panel_operator.py` | Painel do operador (RF23) e criação de imobiliária (tarefa global com papel de operação). |
| `tests/integration/test_panel_results.py` | Painel de resultados (RF30) e escala de plantão (RF29) no painel. |
| `tests/integration/test_panel_sync.py` | Painel: calendários iCal e ligação da planilha Google. |
| `tests/integration/test_passagens_cartoes.py` | Fase 2 do redesenho (D071): passagens em cartões, assumir via HTMX, tempo de espera, wa.me e |
| `tests/integration/test_piloto_app.py` | `make check-piloto`, camada do app móvel com banco, Redis e API reais (D099): 0024 com FORCE |
| `tests/integration/test_piloto_conferencia.py` | Conferência antes do piloto (D090), partes com banco: migrações (papel dono), Postgres e |
| `tests/integration/test_piloto_numero.py` | Piloto com chip de teste (D090): o operador vincula o número de teste, troca pelo oficial e |
| `tests/integration/test_piloto_trava.py` | Piloto (D090): trava humana, idempotência e situações da imobiliária junto com a visita. |
| `tests/integration/test_pipeline.py` | Pipeline de resposta (M5) com banco real: contexto → motor → envio → gravação. |
| `tests/integration/test_privacy_notice_link.py` | RF02: toda conversa nova guarda o aviso de privacidade vigente (privacy_notice_id nunca nulo). |
| `tests/integration/test_propostas.py` | Captura de lance/proposta (D129, DMN-02) ponta a ponta, contra o banco real. |
| `tests/integration/test_provision_demo.py` | `provision-demo` (D119), portões 1 a 3. |
| `tests/integration/test_public_and_security.py` | Páginas de produto (RF31) e revisão de segurança automática das rotas (M11). |
| `tests/integration/test_push_delivery.py` | Entrega do push contra o banco real (D099): FCM HTTP v1 simulado na camada HTTP, aparelho |
| `tests/integration/test_queue.py` | Fila em Redis real: debounce (RF05), prioridade e limite anti-abuso (RF20). |
| `tests/integration/test_reminders.py` | Lembrete das 9h (RF16): envio com consentimento, "OK" renova, "CASA 28/12-02/01" bloqueia. |
| `tests/integration/test_reports.py` | Relatório semanal (RF18): agregados sem dado pessoal, gravados uma vez e enviados ao gestor. |
| `tests/integration/test_reset_command.py` | Comando `/reset` do Telegram (D065): reinicia a conversa em demos e testes. |
| `tests/integration/test_retention.py` | Retenção diária: conversa parada há mais de 180 dias perde nome e telefone do hóspede. |
| `tests/integration/test_retomada_humana.py` | Operação real (D087): resposta pelo app do WhatsApp silencia só aquela conversa pelo tempo |
| `tests/integration/test_revogacao_aparelhos.py` | Revogação de sessões leva junto os aparelhos de push (D098, adendo D103), sob FORCE RLS. |
| `tests/integration/test_scheduler.py` | Scheduler: trava por tarefa, intervalo e consulta global com o papel de operação. |
| `tests/integration/test_shadow.py` | Modo sombra (SPEC seção 11): registrar sem enviar, sem passagem real, conferir e ativar. |
| `tests/integration/test_sheet_sync.py` | Planilha Google (RF27): bloqueios entram direto; mudança de preço pede aprovação. |
| `tests/integration/test_subject_rights.py` | Direitos do titular (RF21): PARAR/VOLTAR, exportar e apagar; aviso de privacidade público. |
| `tests/integration/test_suite_validacao.py` | Suíte de validação na trilha FakeLLM (D078): o motor, o banco e a fila de verdade, sem IA. |
| `tests/integration/test_tela_ponte.py` | Tela-Ponte `/i/{slug}/{ref}` e redirect fechado `/go/{destino}` (D129), contra o banco real. |
| `tests/integration/test_telegram_channel.py` | Canal Telegram ponta a ponta (D061): painel de canais → webhook com segredo → mesmo worker, |
| `tests/integration/test_tenant_isolation.py` | Isolamento entre imobiliárias (M1): RLS no banco + filtro na aplicação. |
| `tests/integration/test_test_drive.py` | Test-drive por link (D106): operador cria o link para uma imobiliária real, cada visitante |
| `tests/integration/test_trace.py` | Rastreio do operador: trilha por imobiliária, cadeia de hash conferida, CSV e linha do tempo. |
| `tests/integration/test_turn_idempotency.py` | D057: a mesma mensagem nunca gera duas respostas nem duas passagens, mesmo com a IA lenta |
| `tests/integration/test_unidade_quarto.py` | Modo `unidade_quarto`, telemetria e custos do LLM (D135) ponta a ponta, contra o banco real. |
| `tests/integration/test_vrsync_engine.py` | Integração da Fase N+2 — motor VRSync contra o Postgres de teste real. |
| `tests/integration/test_vrsync_web_and_cli.py` | Portão 6 (D118): feed VRSync ponta a ponta no painel e na linha de comando. |
| `tests/integration/test_webchat_channel.py` | Chat do site ponta a ponta (D082): painel (sites autorizados, código, troca de chave) → |
| `tests/integration/test_webhook_flow.py` | Fluxo do M4 de ponta a ponta: webhook → banco → debounce → worker. |

### `tests/system/`

| Arquivo | Cobre |
|---|---|
| `tests/system/conftest.py` | Testes de sistema usam o mesmo banco migrado e os mesmos papéis da integração. |
| `tests/system/test_backup_restore.py` | Backup cifrado e restauração (M8): exercício de restauração e troca de banco. |
| `tests/system/test_failures.py` | Falhas (SPEC seção 11): Redis e Postgres fora do ar; carga reduzida no CI. |
| `tests/system/test_onboarding_walkthrough.py` | Aceite do M10: uma imobiliária fictícia ativada do zero, seguindo só o painel (RF28). |

### `tests/golden/`

| Arquivo | Cobre |
|---|---|
| `tests/golden/bateria_imobiliaria.py` | Bateria de conversas da imobiliária (Fase 3): ~40 cenários de várias voltas. |
| `tests/golden/comercial/test_golden_comercial.py` | Conjunto de ouro do Assistente Certo Comercial (Tenant Zero, D130). |
| `tests/golden/compare.py` | Comparação de modelos no conjunto de ouro (`make golden-live`). |
| `tests/golden/conferencias_imobiliaria.py` | Conferências com severidade da bateria e da massa de frases da imobiliária (Fases 3 e 4). |
| `tests/golden/massa_imobiliaria.py` | Massa de frases da imobiliária: 165 frases em 15 blocos, uma resposta conferida por frase. |
| `tests/golden/replay.py` | ReplayLLM: devolve a extração gravada de uma rodada com a IA real (Fase 5). |
| `tests/golden/runner.py` | Executor do conjunto de ouro (SPEC, seção 11). |
| `tests/golden/test_compare.py` | Comparador de modelos: escolha, percentil e tabela (sem rede). |
| `tests/golden/test_golden.py` | Conjunto de ouro: FakeLLM determinístico (`make golden`) ou LLM real (`make golden-live`). |
| `tests/golden/test_imobiliaria_bateria_conversas.py` | Bateria de conversas da imobiliária, Camada A: FakeLLM, determinística, no `verificar.sh`. |
| `tests/golden/test_massa_imobiliaria.py` | Massa de frases da imobiliária no CI: integridade, tamanho da amostra e conta exata. |
| `tests/golden/cases/adversarios.yaml` | casos do conjunto de ouro (YAML) |
| `tests/golden/cases/fluxos.yaml` | casos do conjunto de ouro (YAML) |

### `tests/load/`

| Arquivo | Cobre |
|---|---|
| `tests/load/run_load.py` | Teste de carga (SPEC seção 11): 200 conversas simultâneas em 10 imobiliárias, sem perda |

## Alvos do Makefile

| Alvo | Para quê |
|---|---|
| `make help` | Lista os comandos |
| `make up` | Sobe tudo (gera .env com segredos na primeira vez; UP_PROFILES=caddy inclui o Caddy standalone) |
| `make stamp-git-sha` | Registra o commit atual (APP_GIT_SHA) no .env antes do build/up |
| `make down` | Para tudo (mantém os dados) |
| `make logs` | Acompanha os logs |
| `make ps` | Estado dos serviços |
| `make migrate` | Aplica as migrações do banco |
| `make backup` | Gera um backup cifrado agora |
| `make operator` | Cria o operador e imprime o convite (EMAIL=voce@exemplo.com) |
| `make tenant` | Cria imobiliária e convida o gestor (NAME="Imobiliária Sol" EMAIL=gestor@...) |
| `make provision-demo` | Imobiliária demo pronta: perfil + catálogo + snapshot aprovado + test-drive (D119) |
| `make reset-totp` | Apaga o autenticador de quem perdeu o celular (EMAIL=...) |
| `make seed-demo` | Cria/renova a Imobiliária Demo Riviera (RF25); PNID=<número de teste> e DEMO_WHATSAPP_TOKEN no shell |
| `make template` | Gera a planilha modelo (planilha-modelo.xlsx) e o exemplo Demo Riviera |
| `make restore` | Restaura um backup e troca o banco (FILE=/backups/... \| latest \| remote); para app, worker e scheduler antes |
| `make check-isolation` | Auditoria de isolamento entre imobiliárias (RLS) com o papel da aplicação |
| `make check-piloto` | Conferência antes do piloto: migrações, configuração, marca, app móvel (push, SSE, RLS) e a imobiliária (SLUG=rita-imoveis) |
| `make restore-drill` | Exercício de restauração (RTO): restaura o último backup num banco à parte, confere e apaga |
| `make test-restore` | Restauração isolada (D121): Postgres descartável, alembic, tabelas e verify-audit-chain; RPO/RTO (FILE=latest\|remote\|/caminho) |
| `make dev` | Instala as dependências locais (uv) |
| `make fmt` | Formata o código |
| `make lint` | ruff + mypy + shellcheck |
| `make shellcheck` | — |
| `make pre-push` | Checagem rápida pré-push (ruff + mypy + shellcheck + drift de mapa/atlas; mesma lógica do CI) |
| `make marketing-media` | Mídia da landing (vídeo e prints) do produto real com catálogo fictício, em ambiente descartável (OUT=marketing/site/assets/demo-AAAA-MM) |
| `make marketing-fontes` | Fontes .woff2 da vitrine (OFL, versões pinadas) em marketing/site/assets/fonts/ |
| `make marketing-og` | og-card-v4.jpg (1200×630, < 300 KB) da vitrine (--icones refaz os ícones -v3), renderizados de HTML local com as fontes do site (sem rede) |
| `make divulgacao-og` | Imagem de reserva do Open Graph da Tela-Ponte /i/... (1200×630, neutra, fontes locais, sem rede; D129) |
| `make site` | Vitrine estática (D140): HTML de marketing/site/ a partir do catálogo comercial (YAML), de marketing/content/*.json e dos templates |
| `make site-conferir` | Confere se marketing/site/ está em dia com as fontes (sai com 1 se precisar de make site) |
| `make marketing-simulacao` | Micro-teste da vitrine: respostas do motor real (FakeLLM, catálogo fictício) em exemplo.html e simulacao.json (rode make site depois) |
| `make marketing-demo-presencial` | PDFs A4 sintéticos do kit de demo presencial (placa e ficha da Maré Alta, MA-101), sem banco e sem rede |
| `make marketing-dossie` | PDF do Dossiê LGPD de exemplo (seguranca.html) do produto real com imobiliária fictícia, em ambiente descartável |
| `make test` | Testes de unidade e integração, com cobertura (precisa de make test-deps-up) |
| `make coverage-core` | — |
| `make test-unit` | Só testes de unidade (sem Postgres/Redis) |
| `make test-deps-up` | Postgres e Redis de teste (portas 55432 e 56379) |
| `make test-deps-local` | Postgres e Redis de teste SEM Docker (sandbox de agente); --reset: RESET=1 |
| `make verificar` | Verificação completa de entrega, igual ao CI (lint, mapa, migrações, testes, ouro) |
| `make verificar-rapido` | Verificação sem banco: lint, mapa, unidade e conjunto de ouro |
| `make mapa` | Regenera docs/agentes/MAPA-GERADO.md a partir do código |
| `make atlas` | Atlas BPM do operador (D134): inventário JSON e HTML offline a partir de docs/processos e do código |
| `make test-deps-down` | — |
| `make golden` | Conjunto de ouro com o FakeLLM determinístico |
| `make app-smoke` | App móvel (Flutter) ponta a ponta contra a API local (precisa de make test-deps-up e flutter) |
| `make golden-live` | Compara modelos no conjunto de ouro (LLM_API_KEY; Maritaca: LLM_PROVIDER=openai_compatible MODELS=S5,sabiazinho-4) |
| `make e2e` | Suíte de validação (D078) na trilha FakeLLM, com banco e fila reais (make test-deps-up) |
| `make e2e-live` | Suíte com IA real: MODELO=S5 [CENARIOS="S05 B06"] [RUNS=3] [GATE=1] [PLANILHA=arquivo.xlsx] |
| `make load` | Teste de carga: 200 conversas em 10 imobiliárias (precisa de make test-deps-up) |
| `make pse-install` | Instala a pse-suite fixada (PSE_SUITE_REF) do clone irmão em .pse-venv (PSE_SUITE_DIR=../pse-suite) |
| `make pse-check` | Régua pse-suite (LGPD/segurança/ética) contra a triagem em docs/pse; pula sem a suíte instalada |
| `make security` | Auditoria de dependências, SAST e segredos no histórico (gitleaks via Docker) |
