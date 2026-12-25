# Changelog

Formato baseado em [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/);
versionamento semântico (veja `DECISIONS.md`, D007).

## [Não lançado]

### Lançado na v1.0.6 (25/12/2026)
- Suíte BTV fechada: `btv-data@v0.1.0` (catálogo de dados) e `btv-rls-kit@v0.1.2` (kit de políticas
  RLS), somados a `btv-sync@v0.1.1` e ao hardening RLS da v1.0.5 — cinco pilares operando juntos
  (PRs #106 e #108).
- `btv-redact@v0.1.0` no pipeline de logging (`app/core/hardening.py`) e `btv-meter@v0.1.0` com
  medição semanal por piloto (`cota_pilotos_semanal`), sem ativação de teto mensal nesta fase (PR #107).
- Régua `pse-suite@v0.4.0` rodando sempre no CI e runbook endurecido: ordem oficial
  `deploy/postgres/init-roles.sh` → `make migrate` e backup cifrado apenas pela rota `backup-now` (PR #105).
- Correções BYP: `BYP-04` (`allow_abbrev=False` em 39 parsers) e `BYP-02` (`Decimal` em `sharing.py`
  e scripts) (PR #108).

### Adicionado
- Vitrine territorial (D140): home em 7 blocos para imobiliárias, pousadas e passeios de
  Bertioga; `/exemplo.html` (demonstração sem login, `noindex` fixo), `/guia.html` (3 lições de
  2 minutos com mensagens copiáveis) e `/dados-do-site.html`; planos R$ 297 / R$ 497 / R$ 897;
  pedido de piloto em 3 campos que monta a mensagem no aparelho; selos de maturidade.
  - `make site` / `make site-conferir` (`scripts/gerar_site.py`): HTML gerado do catálogo
    comercial (YAML, lido como arquivo), `marketing/content/comercial.json` e `guia.json`.
  - CSP estrita no `marketing/caddy-snippet.Caddyfile`; `X-Robots-Tag` fixo em `/exemplo.html`.
  - `og-card-v4.jpg` (JPEG 1200×630, sem EXIF); `og-card-v3.png` preservado.
  - `scripts/publicar_landing.sh`: `APP_ORIGIN` obrigatório (links de Termos e Política do
    produto) e `noindex` preservado nas páginas marcadas `NOINDEX FIXO`.
  - `tests/unit/test_site_gerado.py`: portão 1:1, termos proibidos e códigos internos no texto
    visível, higiene de script/estilo, links, `og-card-v4.jpg` e mensagens do guia.
  - `docs/PENDENCIAS-HUMANAS.md` e `docs/VALIDACAO-CAMPO.md`.
- Chat embutido na Ficha Web (D139, PR-C2):
  - só com o modo `galeria_chat`; rotas `/i/{slug}/{ref}/chat/*` na mesma origem;
  - chips respondidos do cadastro aprovado, sem IA;
  - pergunta livre pelo canal `web` do atendimento;
  - `session_ref` assinado de 24 h;
  - teto de 12 turnos e degradação graciosa;
  - alerta de custo a 70% no Pulso;
  - eventos `gallery_swiped`, `faq_chip_clicked` e `handoff_cta_clicked`;
  - BTV Guard uma vez por turno com `channel="web"`, `trace_id` do turno e `session_age_turns`
    real (mensagens da sessão);
  - migração 0036.
- BTV Guard (adendo à D138): guarda de entrada numa camada neutra (`app/services/`), chamada uma
  vez pelo motor e pronta para o chat da ficha web (`channel="web"`); telemetria com `trace_id`,
  `business_profile`, `btv_weight` e motivos de divergência no `shadow`; `guard_fail` em qualquer
  exceção; `off` desliga tudo (kill switch). Fixtures adversárias 100% sintéticas com cabeçalho de
  atribuição e mínimo por categoria no CI.

- Normalização pt-BR da mensagem recebida (D138): módulo nativo e local (sem rede nem LLM) que
  desfaz homóglifos, invisíveis, fullwidth e PII ofuscada antes do LLM e troca base64 com PII ou
  injeção por `[TEXTO_CODIFICADO]`. Modos `PTBR_NORMALIZATION_MODE` `off` (padrão) / `shadow`
  (telemetria sem texto) / `enforce` (evento auditado `injecao_descartada`, o fluxo segue) e
  piloto por imobiliária em `PTBR_NORMALIZATION_ENFORCE_TENANTS`. Suíte de regressão adversária
  com fixtures versionadas, golden A36–A43 e workflow `regressao-adversaria.yml`. Sem migração.
- Ficha Web com fotos (D137, PR-C1):
  - até 8 fotos por imóvel no painel (sem EXIF/GPS, WebP + JPEG até ~200 KB, cache
    `immutable`);
  - galeria e prévia de link próprias no link curto `/i/{slug}/{ref}`;
  - selo de agenda por anúncio ("Sob consulta — confirmar com a equipe" com a agenda vencida);
  - limite próprio para robôs de prévia;
  - liga por imobiliária só pela CLI `definir-ficha-web`;
  - migração 0035.
- Frescor do parceiro e atribuição do turismo (D136): feed iCal e comandos `OK HOJE` /
  `AGENDA OK <n>` no WhatsApp (sem LLM), webhook HMAC `POST /api/webhooks/atribuicao-turismo`
  idempotente com pausa automática por SLA, modos de passagem `whatsapp_externo` e
  `painel_takeover`, ficha pública `/o/{origem}` e resumo semanal de 4 linhas no e-mail, no
  painel e no Pulso do Atlas. Migração 0034.
- Modo `unidade_quarto` do QR (D135): página do quarto em `/a/{slug}/{token}` (Wi-Fi, check-out,
  regras, recepção e até 3 parceiros curados), **Painel → QR do quarto** (página "Unidades e parceiros"), DMN-07 (frescor
  24 h) e DMN-08 (segurança fail-closed), telemetria anônima Utilidade vs Descoberta, migração
  0033 e custo do LLM em reais (`cost_events`) com teto mensal pelo CLI `definir-teto-custo`,
  sinalizado à parte de "IA fora" na saúde do operador e no Pulso do Atlas.
- Atlas BPM do operador (D134): `/operador/bpm`, só para o dono da plataforma, com o inventário
  de processos, regras DMN, blocos AC e infraestrutura gerado das fontes (`make atlas`), Pulso
  agregado sem dado pessoal e exportação em HTML autocontido, JSON e Markdown.
- Narrativa de balcão no atendimento comercial (D132): "substitui o corretor?", "funciona 24
  horas?", "a mensalidade é fixa?" (C51), "a ficha A4 já está pronta?" (em implantação), "o
  dossiê vem impresso ou é digital?" e "pode cobrar no cartão por aqui?" (só o link oficial).
- Kit Físico em lote (D131): CLI `ativar-plano`, migração 0032 (`kit_fisico_orders`,
  `kit_adesivos`, `tenant.plano_tier`) e **Painel → Meu Kit Físico**.
  - Seleção só de imóveis aprovados, com débito atômico da cota e trava do rascunho na
    confirmação; endereço da sede; lote avulso +10/+20; pareamento de adesivos.
  - PDF vetorial do lote (150×200 mm + 3 mm de sangria, QR local) e romaneio A4, só para a
    operação e sem rua, número ou CEP de imóvel.
  - `GET /a/{slug}/{código}`: adesivo pareado vai à Tela-Ponte; sem par mostra o WhatsApp do
    atendimento; o resto é 404.
- Assistente Certo Comercial no Tenant Zero (D130): catálogo comercial com maturidade,
  DMN-C01..C08, fechamento pelo chat com link oficial de cobrança e webhook HMAC idempotente
  (migração 0031), Takeover na janela de 24 h, **Painel → Interessados** e fila
  **Expedição Correios**.
  - Conjunto de ouro comercial em `tests/golden/comercial/`.
- Consumo no Cockpit (D124): bloco `consumo` em `/operador/saude` e no `.json`, só a partir do
  `decision_ledger`, em 30 dias e com real separado de test-drive.
  - Campos: turnos, elevados, taxa de fallback/recusa, passagem ao corretor, P95 e tokens por
    modelo.
  - Fallback/recusa ≥ 5 % deixa a imobiliária amarela e ≥ 10 % vermelha, só com 20+ turnos
    reais.
  - O dossiê LGPD (D120) cita o livro na retenção: ligado ou desligado, prazo e ausência de
    dado pessoal.
- Livro de decisões (D123): `decision_ledger` (migração 0028).
  - Uma linha por turno respondido, gravada depois do commit, fail-open e atrás de
    `DECISION_LEDGER_ENABLED`.
  - Só categorias, números, códigos de imóvel e hash do catálogo, com RLS por imobiliária.
  - Expurgo em lotes após `DECISION_LEDGER_RETENTION_DAYS` (padrão 180).
- Cockpit do operador (D122): `/operador/saude` e `/operador/saude.json`
  (`operador-saude/1`).
  - Postgres e Redis com latência, versão (`APP_GIT_SHA`) e imobiliárias por situação.
  - Links de test-drive ativos e erros de importação em 24 h.
  - Semáforo por imobiliária: vermelho para sem catálogo atendendo ou erro crítico em 24 h;
    amarelo para rascunho de 7 d+, catálogo de 90 d+ ou pausa.
- Governança Fase 1, Etapa 1 (D121):
  - `python -m app.cli verify-audit-chain [--tenant-id] [--json]` recalcula a corrente do
    `audit_log` fora do banco (saída 1 se quebrada);
  - `make test-restore` restaura um backup real num Postgres descartável, confere migração,
    tabelas e corrente, e mede RPO/RTO;
  - máscara única de ator (`gestor`/`operador`/`sistema`);
  - teste de fronteira do domínio;
  - `docs/governanca-operacional.md`.
- Dossiê LGPD & Governança por imobiliária (D120): `/painel/dossie-lgpd` (gestor) e
  `/operador/imobiliarias/<id>/dossie-lgpd` (operador), HTML imprimível em até 2 páginas A4 e
  JSON com `dossier_sha256`. Fatos do banco e da configuração (catálogo aprovado, pausa, aviso
  de privacidade, subprocessadores, retenção, direitos do titular, trilha de governança por
  lista fechada), sem dado pessoal e com as lacunas declaradas.
- Demo comercial em um comando (D119): `make provision-demo` cria a imobiliária em implantação
  com perfil, horário, modalidades, catálogo (`.xlsx`, `.xml` VRSync ou link) validado e
  aprovado, convite do gestor e link de test-drive, numa transação só, com `--dry-run`.
- Resumo executivo do test-drive (D119): `/operador/demo/<id>/resumo` e `.json`, só para o
  operador, com impressão em PDF; congelado no expurgo (migração 0027, `demo_link.summary_snapshot`).
  Sem dado pessoal e sem misturar o atendimento real.
- Importador de feed XML VRSync / CanalPro (D118): pelo painel (arquivo ou link) e pela linha de
  comando (`vrsync-convert`, `check-vrsync`). O feed vira a planilha oficial em memória, passa
  pela mesma validação e entra como rascunho. Link com travas anti-SSRF, XML sem DTD/entidades,
  limite `IMPORTER_MAX_FEED_BYTES` (padrão 30 MB) e relatório com hashes e reconciliação.
- Test-drive por link também para imobiliária em implantação com planilha aprovada (D117), antes
  de ter número na Meta. Modo sombra, suspensa e arquivada continuam fechadas.
- Limite de imóveis por planilha configurável em `IMPORTER_MAX_PROPERTIES` (D116): padrão
  3.000 (antes, 1.000 fixo), aceito de 100 a 10.000. Vale no painel, na planilha Google e em
  `python -m app.importer check`; o arquivo continua limitado a 5 MB.

- Test-drive por link (D106): em `/operador/demo` o operador cria um link para qualquer imobiliária
  ativa com planilha aprovada (validade, limite de mensagens, rótulo e modo Cliente ou
  Apresentação). Cada visitante conversa pelo pipeline do produto com um telefone fictício só dele;
  nada vai à Meta e ninguém é chamado. Revogar ou vencer apaga só as conversas daquele link.

- Test-drive no celular (D107): a conversa ocupa pelo menos 80% da tela no iPhone 13 e no
  iPhone SE; _itálico_ e links https clicáveis (abrem em outra aba); sugestões só no painel do
  modo Apresentação.

- Bateria de 40 conversas da imobiliária (D108): cenários de várias voltas (temporada, locação
  anual, venda, fichas, visita e passagem, LGPD, antifraude, injeção) conferidos por severidade.
  Camada A com o FakeLLM no `verificar.sh`; Camada B com a Maritaca por
  `scripts/bateria_maritaca_imobiliaria.py`, com relatório em `docs/golden/`.

- Massa de 165 frases da imobiliária em 15 blocos (D109), com diagnóstico por bloco e classes
  A/B/C em `scripts/diagnostico_massa_imobiliaria.py`.

### Mudado
- Vitrine (D140): o micro-teste do motor, o vídeo e os prints saíram da home para `/exemplo.html`
  (âncora `#veja-na-pratica` preservada nas duas páginas); "Exemplo real" virou "Exemplo
  ilustrativo"; a D130 deixa de proibir preço na vitrine (só os 3 planos aprovados).
- Base64 e leetspeak passam a ser só sinal (v1): o texto do hóspede não recebe mais
  `[TEXTO_CODIFICADO]`. PIX copia-e-cola, códigos de reserva e de imóvel e links curtos passam
  intactos e sem sinal.

### Removido
- `marketing/site/simulador.js` (D140): as abas passaram para o único JS, `config.js`.
- `scripts/converter_fixtures_btv.py` (as fixtures agora são curadas e versionadas).
- Kit de demonstração com imobiliárias fictícias (D045): telas, `DemoGateway`, `create-demo-link`
  e `make demo-link`. Os links antigos vencem na migração 0026, sem apagar dados.

### Corrigido
- CLI `definir-ficha-web` (hotfix v1.0.2): o subcomando estava registrado no argparse mas sem ramo no
  despacho de `app/cli.py`, caindo no fallback silencioso que chamava `reset_totp(service, args.email)`
  e quebrava com `AttributeError` em produção. Todo subcomando ganhou ramo explícito e o fim de
  `_run`/`_admin`/`_ops` lança `ValueError("Comando desconhecido: …")` (fail-closed);
  `tests/unit/test_cli_dispatch.py` trava o mapeamento de 100% dos comandos.
- `deploy/docker-compose.yml` (hotfix v1.0.2): contextos e volumes relativos duplicavam o diretório
  (`deploy/deploy/...`) quando o comando rodava sem `--project-directory`; os caminhos passaram a ser
  absolutos via `${PWD}`, resolvendo idênticos com ou sem a flag.
- Auditoria de dependências (D142): exceção temporária para a CVE-2026-137940 da pillow 13.0.0 no
  `pip-audit` do CI — não existe versão corrigida publicada (13.0.0 é a última release) e o app não
  usa `ImageMath`/`lambda_eval`; remover assim que houver pillow > 13.0.0.
- `mask_pii` (D138): a regex de e-mail tinha custo quadrático em "palavras" longas sem espaço
  (≈ 28 ms em 4000 letras); agora é linear, com as mesmas trocas.
- Teste intermitente `test_pii_never_reaches_the_ledger_or_the_cockpit` (D138): hashes curtos só
  de dígitos passavam a ser removidos pelo contexto (`hash_curto`, `*_hash`, `<code>`, `?v=`).
- Atendimento comercial sem nome configurado dizia "passado por o responsável comercial";
  agora "pelo" (D132).
- CI da `main` vermelho no gitleaks depois do squash do PR #81 (falso positivo do
  `COBRANCA_WEBHOOK_SECRET=` vazio registrado no `.gitleaksignore`, D132).
- `make test-restore` (D121): o RPO observado lê o carimbo do nome do backup no fuso do
  contêiner `backup` (`America/Sao_Paulo`, ajustável por `BACKUP_TZ`), e não mais no fuso do
  host. No host em UTC, ele saía 180 min maior.
- Heartbeat do backup: `REDIS_URL` do serviço `backup` com o usuário `default` explícito.
  Sem ele, o `redis-cli -u` do Alpine respondia WRONGPASS.
- Telefone dentro de um link (`wa.me/…`, `?phone=…`) agora sai mascarado antes de chegar à IA
  e aos logs (D107).
- Conversas de telefone simulado (simulador e test-drive) não contam mais nas métricas e no
  relatório, não geram push e não oferecem horário da agenda real.
- Mensagem encaminhada: o carimbo `[hora, data] Nome:` sai antes da IA, dos logs e das regras
  (D110).
- Toda resposta sobre um imóvel termina com o próximo passo, antes do aviso do corretor (D111).
- A ficha de um imóvel já cotado repete a mesma estimativa da cotação (D112).
- "Alugar por ano", "ao ano" e "anualmente" são locação anual (D113).
- "Quem é você? É um robô?" responde quem é o assistente, sem passar ao corretor (D114).
- Pedido de desconto e "fecha por R$ X" vão ao corretor, qualquer que seja a leitura da IA (D115).

### Documentação
- Diagnóstico do test-drive e das baterias de conversa, com a linha de base da Maritaca
  (`docs/golden/diagnostico-imobiliaria-2026-12-16.md`).
- Roteiro de teste ao vivo do test-drive (`docs/teste-ao-vivo-imobiliaria.md`) e relatório final
  da imobiliária (`docs/golden/relatorio-final-imobiliaria-2026-12-16.md`).

### Segurança
- Cada conversa nova guarda a versão do aviso de privacidade que o titular recebeu (RF02, D105).
  Imobiliária sem aviso ganha a v1 com o texto padrão.
- Prazos de guarda definidos (SPEC §9): opt-out, consentimento revogado, cadastro da equipe
  desligada e `audit_log`, todos com 5 anos.
- Os aceites de risco da auditoria PSE foram ratificados pelo dono do produto, com prazo de
  revisão. `make pse-check` passa a reprovar aceite sem ratificação ou vencido. O go-live fica
  bloqueado até os DPAs (revisão em 2027-01-11).
- A API do app passa a ter limite por sessão (D104): 20 pedidos seguidos e 120 por minuto
  (`APP_API_RATE_BURST`, `APP_API_RATE_PER_MINUTE`).
  - Ao estourar, responde 429 `RATE_LIMITED` com `Retry-After`, e o app mostra "Muitos pedidos
    seguidos".
  - Se o Redis cair, o atendimento não para.
- Auditoria de privacidade/LGPD, segurança e ética com a pse-suite v0.24.0
  (`docs/pse/TRIAGEM-PSE.md`).
  - Novo `make pse-check`: achado novo sem triagem reprova.
  - Catálogo de dados pessoais, manifesto de terceiros, proveniência, modelo de consentimento
    e model card versionados.
  - O smoke do app não tem mais senha fixa no código.
  - As planilhas de exemplo deixam de apontar fotos para o domínio real de terceiros.
- Encerrar as sessões de alguém agora apaga também os aparelhos de push dessa pessoa naquela
  imobiliária (D103). Um celular perdido deixa de receber notificação na hora.
  - Vale para o app ("Encerrar sessões"), para o painel (botão novo "Encerrar sessões do app…"
    em Equipe e plantão) e para "Remover" nas duas portas.
  - Quem está em duas imobiliárias só perde as sessões e os aparelhos daquela onde foi
    encerrado.
  - Refresh reutilizado (cópia do token) e saída da última sessão também apagam os aparelhos
    que sobraram.
  - Entrar de novo registra o aparelho normalmente.

### App móvel
- Polimento de UX e ergonomia, sem mudar o backend (`mobile/docs/PROGRESSO.md`, DM-009 a
  DM-011):
  - faixa de conexão em tempo real com "Tentar agora";
  - esqueleto de carregamento e rascunho por conversa só em memória;
  - busca local, filtros por canal e "Só minhas", SLA por cor;
  - respostas rápidas que preenchem sem enviar;
  - imóveis de interesse no topo da ficha e imagem em tela cheia;
  - Dossiê do Atendimento (≥ 1200 px), Enter envia e Cmd/Ctrl+K;
  - escudo de privacidade e alvos de 48 dp;
  - painel da demonstração só sem `API_BASE_URL`.
- Corrigido: a mesma notificação não reabria a conversa depois de voltar à lista.

### Corrigido
- Remover alguém da equipe pelo painel não encerrava as sessões do app.
- Ao renovar o token de quem já tinha saído da equipe, a revogação da sessão era desfeita junto
  com o erro.
- Expurgo de imagens:
  - uma falha de disco ao apagar uma imagem interrompia a rodada inteira, de todas as
    imobiliárias;
  - agora a imagem que falhou fica pendente para a próxima rodada (sem marcar como removida), e
    as demais seguem.
- Gravar imagem com disco cheio ou sem permissão deixava um arquivo `.tmp` para trás.
- Erro de leitura do disco na imagem dava 500. Agora dá 404 e registra só o tipo do erro, sem o
  caminho.
- Texto com byte nulo (`\x00`) derrubava a requisição com erro 500 no app e no painel.
  - Agora a equipe recebe "A mensagem tem um caractere inválido." (422), e a legenda da imagem
    também.
  - No texto do cliente (WhatsApp e Telegram), o caractere é removido antes de gravar.
  - Achado pela bateria de validação do piloto.
- A medição de cobertura perdia as linhas depois de cada `await session...` (SQLAlchemy
  assíncrono troca de greenlet). Agora mede com `concurrency = ["greenlet", "thread"]`.

### Adicionado
- Bateria de validação do piloto (`tests/integration/test_bateria_*.py`), com relatório em
  `docs/AUDITORIA-TESTES-PILOTO.md`. Cobre:
  - isolamento entre imobiliárias em todas as rotas do app e do painel;
  - papéis e credenciais (Bearer x cookie);
  - corrida app x painel ao assumir;
  - janela de 24 h e PARAR ponta a ponta;
  - prova de zero PII em logs, SSE e push;
  - queda do canal e entradas hostis;
  - escada de migrações com FORCE RLS;
  - ciclo de vida da sessão;
  - paridade das rotas do cliente Flutter com a API.
- D102: imagem que o cliente manda pelo WhatsApp ou Telegram aparece na conversa do painel e do
  app.
  - O worker baixa pela API oficial e remove localização e dados da câmera, como na imagem
    enviada.
  - Guarda pelo mesmo prazo (`MEDIA_RETENTION_DAYS`) e só por rota autenticada.
  - A referência do canal não fica no banco.
  - Arquivo inválido, acima de 5 MB ou indisponível vira "Imagem do cliente não recebida".
    Vídeo, documento e figurinha viram um aviso, em vez de balão vazio.
- D101: imagem na conversa (app e painel), com LGPD.
  - JPEG, PNG ou WebP até 5 MB, conferidos pelos magic bytes (arquivo falso → 415; acima do
    limite → 413).
  - Localização, câmera e demais metadados removidos no servidor antes de gravar ou enviar
    (WhatsApp, Telegram, chat do site).
  - Rotas autenticadas sem cache (`/api/v1/app/midias/{id}`, `/painel/midias/{id}`), nunca URL
    pública; no app, só em memória.
  - Mesmas regras do texto: assumir, janela de 24 h, PARAR, fora de serviço, implantação/sombra,
    `client_id` idempotente, `audit_log` sem PII.
  - Retenção `MEDIA_RETENTION_DAYS` (90 dias) com o job `expurgo_midias` e aviso "Imagem
    removida pela política de retenção".
  - Painel: anexar com prévia e legenda; app: galeria/câmera, prévia, tentar de novo/descartar.
- D101: colunas opcionais `endereco` e `cep` na planilha. Só a equipe vê, na agenda do painel e
  do app; o link "Abrir no mapa" usa o endereço. O cliente continua vendo só o bairro.
- App: textos de permissão de fotos e câmera (iOS/macOS), Podfiles com os mínimos dos plugins e
  checagem de prontidão Apple no CI.
- D100: chat embutido nas Passagens do painel.
  - Layout dividido: fila e conversa lado a lado, ou empilhadas no celular.
  - Histórico separado em cliente, assistente, equipe e respostas pelo app do WhatsApp Business.
  - Responder com `client_id` idempotente; modelo aprovado fora da janela de 24 h.
  - Busca rápida no catálogo e ficha do imóvel pelo template do servidor.
  - Reatribuir (gestor), devolver para a IA e desfecho.
  - Tempo real por `GET /painel/stream` (SSE com a sessão do painel) atualizando as contagens
    das abas, a fila e a conversa aberta.
  - Mesma mesa de regras do app móvel (`app/workers/conversation_desk.py`).

### Corrigido
- Upload pelo painel: o formulário multipart do Starlette não era reconhecido como arquivo
  (achado pelos testes do D101 antes de ir ao ar).
- Teste do backup (`tests/system/test_backup_restore.py`) no Postgres de teste sem Docker:
  `scripts/test-deps-local.sh` define a senha de teste do superusuário, igual ao
  `docker-compose.test.yml`.
- CI Android em JDK 21: com o `firebase_core`, o lint do AGP 9 quebrava em JDK 17
  (`NoSuchMethodError: List.removeLast`). O bytecode do app segue em Java 17.

### Documentação
- D095: processos em níveis 0 a 3 com código hierárquico (`AC-02.3.1`), cadeia de valor, proteção
  dos dados como processo de apoio, instrução de busca e cotação e quatro tabelas de regra em DMN;
  `CATALOGO.md` com a matriz de interfaces. A página `/fluxo` ganhou as seções de níveis, proteção
  dos dados e regras.
- D094: página pública `/fluxo` com os nove fluxos em BPMN explicados para quem nunca viu BPMN:
  desenhos originais em tela grande com destaque de cada passo, legenda das peças, simulador,
  finais, glossário, quiz e flashcards.
- D093: processos do atendimento em BPMN (`docs/processos/`): análise de ponta a ponta, nove
  modelos (nível 0 e subprocessos com entradas e saídas) e as imagens.

### Alterado
- D133: símbolo A-Z (módulos de QR, balão, confere e pessoa, lido em Z) em todos os ativos de
  `app/web/static/marca/`, com versão de 16 px desenhada no pixel; vitrine, Tela-Ponte, impressos
  e cartões de prévia (`og-card-v3.png`, `og-imovel.png`, `og-image.png`) na paleta Farol.
- D100: regras de passagem e conversa do painel iguais às do app.
  - Assumir silencia o assistente pelo tempo escolhido pela imobiliária, não mais 24 h fixas.
  - O corretor vê só as passagens abertas e as dele, inclusive nas contagens.
  - Desfecho exige passagem assumida e não reabre Fechou/Perdeu.
  - Assumir passagem de outra imobiliária dá 404.
  - Mensagens de recusa ficaram neutras para as duas telas.
  - O Caddy entrega `/painel/stream` sem buffer e sem compressão, e o `make check-piloto`
    confere essa rota também.
- D099: push do app — `PUSH_PROVIDER=fcm` mal configurado não sobe mais (antes caía calado no
  fake); a pausa do plantão só corta o aviso de passagem nova (conversa assumida e visita
  confirmada chegam ao dono); `passagem.criada` leva `handoff_id`; o app sai com
  `DELETE /api/v1/app/devices` e o token no corpo. `make check-piloto` confere a camada do app
  (variáveis, push, 0024 com FORCE RLS, `/auth/me`, Redis pub/sub e Caddyfile do SSE).
- D098: Caddy entrega `/api/v1/app/stream` sem buffer (`flush_interval -1`) e sem compressão;
  o resto do site segue igual. Serviços do painel extraídos para serem chamados também pelo app
  (equipe, opções da passagem, envio de resposta, verificação de senha e TOTP), sem mudança de
  comportamento no painel.
- D096: paleta Farol no painel, nas páginas públicas, no `/fluxo` e no kit de demonstração (base
  neutra, navy de estrutura, terracota só de marca, erro em carmim); barra lateral navy; símbolo,
  logos, favicons, ícones de app e `og-image.png` recoloridos com o mesmo desenho; mock da página
  inicial fiel ao WhatsApp da imobiliária e aos textos do cartão de passagem.
- D092: página inicial voltada às imobiliárias de temporada: texto novo (hero, como funciona,
  para quem é, confiança, perguntas frequentes), mock com a conversa e o cartão da equipe, visual
  com dois fundos e um destaque, sem a paisagem; rodapé com a razão social.
- D090: `check-piloto` avisa quando a imobiliária ainda está em implantação (o assistente não
  responde); antes saía como OK.
- D090: em produção, `PUBLIC_BASE_URL` precisa ser https com domínio público e o cliente OAuth do
  Google vale só completo (id e segredo); aviso de privacidade padrão, assunto do e-mail de
  alertas e remetente padrão passam a "Assistente Certo"; ao recusar visita com a imobiliária
  pausada, o corretor recebe o motivo certo.
- D089: rodapé público passa a "Assistente Certo · um produto BuildToValue" (manual da marca);
  resumo da passagem de visita traz o horário pré-agendado e "2 recusa o horário"; a janela de
  24 h do WhatsApp conta do horário informado pela Meta.
- D088: marca v3 do Assistente Certo (símbolo 97 × 91 com versão escura e de 16 px, favicon
  SVG/ICO, ícone de app, prévia `og:*` só nas páginas públicas com `og:image` absoluta); o
  `marca.svg` antigo continua servido.
- D087: silêncio após resposta pelo app do WhatsApp com tempo escolhido pela imobiliária (30 min a
  24 h; padrão 24 h); healthcheck do app testa Postgres e Redis; parada limpa de worker e
  scheduler.
- D086: marca "Balcão Certo" → "Assistente Certo" em todas as telas, páginas públicas, termos,
  política de privacidade e emissor do TOTP; rodapé com `assistentecerto.com`.

### Adicionado
- D099: envio FCM HTTP v1 de produção (token OAuth2 em cache, timeouts curtos, aparelho morto
  apagado sob RLS, payload só com tipo e ids), aviso de visita confirmada, cliente Firebase no
  app com fallback sem push (`PUSH_FCM=true` + arquivo nativo), deep link respeitando login e
  PIN, troca de token, `deploy/secrets/` para a conta de serviço e textos de Data safety / App
  Privacy em `mobile/docs/distribuicao.md`.
- D098: API do app móvel da equipe em `/api/v1/app/*` (Fase 0): login em 3 etapas (senha,
  autenticador, imobiliária) com JWT de 15 min e refresh rotativo de 30 dias (reuso revoga a
  família), revogação imediata pelo gestor, passagens (assumir atômico com 409 nomeando quem
  assumiu, reatribuir, desfecho), conversa (envio idempotente por `client_id`, janela de 24 h,
  modelos `retomada_atendimento`/`retomada_visita`, ficha por template Jinja, devolver à IA),
  agenda, catálogo com disponibilidade e bloqueios com observação, resultados, equipe, plantão
  (`pausa` sai dos avisos de passagem nova), pausa do assistente e horário. Tempo real por SSE
  (`/api/v1/app/stream`, Redis pub/sub, filtro por papel) e push FCM só para quem está online,
  sem dado pessoal. Migração 0024 (`app_session`, `app_device`, `tenant_member.duty_status`,
  `message.client_id`, `block.note`), RLS com FORCE.
- `make app-smoke` / `scripts/app-smoke.sh`: o app Flutter ponta a ponta contra a API local
  (também no CI do app); `--servir` deixa a API em `localhost:8000` para `flutter run`.
- Variáveis novas: `APP_JWT_SECRET` (obrigatória em produção; `deploy/gen-env.sh` acrescenta),
  `APP_JWT_ISSUER`, `PUSH_PROVIDER`, `FCM_PROJECT_ID`, `FCM_CREDENTIALS_FILE`.
- D097: operador arquiva e desarquiva imobiliária suspensa (migração 0023: status `archived`,
  `archived_at`, trava no banco); arquivada não atende, não envia nem entra no scheduler, e a
  trilha fica intacta. Saúde das imobiliárias abre em "Ativas" com abas "Suspensas e arquivadas"
  e "Todas", com contagens.
- D091: página inicial pública em `/` (o que é o Assistente Certo, para imobiliárias, sem preço),
  com prévia `og:*` absoluta para o link no WhatsApp; com sessão, "Ir para o painel".
- D090: operador vincula, troca ou renova o número do WhatsApp da imobiliária (chip de teste ou
  oficial), com trilha por operador; `make check-piloto` confere migrações, configuração,
  serviços, marca, contraste e a prontidão da imobiliária antes do piloto.
- D089 (agenda de visitas, etapa 4): o corretor confirma com "1" ou no painel (cliente avisado por
  template, dentro da janela de 24 h) e recusa com "2" ou "Outro horário" (nova oferta automática
  sem o horário recusado, até 2 vezes por padrão, ajustável de 0 a 5; depois a equipe combina e o
  gestor é avisado). Tela "Agenda de visitas" com próximas visitas, configurações da agenda e
  Google Agenda por corretor (OAuth com tokens cifrados; free/busy bloqueia horários; a visita
  confirmada vira evento sem dado do cliente; falha do Google cai na agenda interna). Migração
  0022 (`calendar_connection` com RLS, `booking.external_event_id`, `booking.declined_by`).
- D087: operador marca chip de teste e desconecta/migra o número (com opção de suspender);
  Passagens mostra as conversas em atendimento humano com "Devolver ao assistente"; respostas do
  modo sombra se atualizam sozinhas; teste de reentrega da Meta sem duplicar nada.
- D085 (agenda de visitas, etapa 3): com a agenda ligada (`tenant.agenda_config.enabled`), o pedido
  de visita oferece 3 horários livres e o cliente escolhe pelo número, pelo dia ou pela hora; a
  escolha vira pré-agendamento e passagem ao corretor; "outro horário" oferece os seguintes;
  "não vou poder ir" desmarca. Leitura sem IA e textos por template; ouro V01–V07, E2E A27–A28.
- D085 (agenda de visitas, etapa 2): serviço de oferta, pré-agendamento com travas contra
  sobreposição (testado com pedidos simultâneos), confirmação, recusa, desmarcação e expiração
  automática (job `pre_agendamentos`), com eventos na trilha. Ainda sem uso pelo assistente.
- D085 (agenda de visitas, etapa 1): especificação (`docs/spec-agenda-visitas.md`), modelo de
  dados com RLS (`resource`, `availability_rule`, `booking`, `tenant.agenda_config`, rota `ical`;
  migração 0020) e cálculo puro de horários livres (`app/domain/agenda.py`). Ainda sem uso pelo
  assistente nem pelo painel.
- D084 (Marco 2): o operador cria imobiliárias pelo painel com convite ao gestor, reenvia ou troca
  o convite, edita nome e modalidades e suspende/reativa com motivo obrigatório; suspensa, não
  responde ao público e o painel dela fica só para consulta; regra de banco (RLS) para criar e
  trava contra sair da suspensão sem operador (migração 0019).
- D083: no chat do site e no Telegram a passagem não promete retorno "por aqui" e pede um
  WhatsApp ou telefone só para o corretor continuar; o número é lido sem IA, fica na passagem
  (cartão, aviso ao corretor, botão do WhatsApp) e sai na retenção e na exclusão do titular.
- D082: chat do site (webchat) como canal no mesmo pipeline do WhatsApp e do Telegram: chave
  pública por canal, sites autorizados (CORS por canal), sessão do visitante guardada só como
  hash, limites por IP, aviso de privacidade antes da 1ª mensagem, respostas por consulta
  periódica, `webchat.js` em JavaScript puro com Shadow DOM, painel com código para colar e troca
  de chave, titular por código `site:`. D081: consentimento ativo pós-atendimento fica para a 1.2.
- D080: escala do valor em código ("até 450" + "mil"; valor de compra com modalidade presumida
  vira compra; valor sem escala pergunta); respostas com o cadastro para resumo, valores e total
  mensal, metragem do anúncio e lotação; regra da aba Regras pela pergunta; edições de filtro
  ("outro bairro", "sem piscina", "tira o teto", "volta como era antes"); vagas e suítes mínimas;
  respostas para despedida, metapergunta, lembrete, "guarda pra mim", exclusão de dados e
  desabafo; datas relativas por extenso; acompanhamento de passagem já aberta; valor picado no
  mesmo lote ("até 450\nmil"); ruído de teclado respondido sem IA e sem perder a busca; passagem
  por tentativas sem avanço e aviso do limite anti-abuso que dizem o que aconteceu e por quanto
  tempo; política da temporada (período, feriados, pacotes, mínimo de noites) respondida com as
  tarifas; edições de filtro reconhecidas enquanto falta a modalidade; cenários A20–A26.
- D079: pedido em cidade fora da região atendida recebe recusa educada citando a região, sem
  corretor; busca de temporada filtra pelo bairro pedido e avisa quando não há opção nele; card da
  cotação focada e do imóvel citado mostram o link das fotos; importador aceita "Link do anúncio"/
  "URL" como link das fotos; cenários A16–A19 na suíte.
- D078: suíte de validação S/A/B (54 cenários) em trilha dupla (FakeLLM no CI, IA real com
  `make e2e-live`), com bancada de banco e fila reais, oráculo do catálogo e gate de release.
- D077: provedor de IA compatível com OpenAI (Maritaca `S5`/`S5-br-sp`), conjunto de ouro com
  qualquer provedor e relatório volta a volta, e bateria E2E da lindo-imoveis-litoral versionada
  (`make e2e`, `make e2e-live`).
- D068: cotação determinística por código citado e recálculo pela duração do imóvel em foco
  (card com estimativa, pacote, mínimo e taxa de limpeza; bloqueado responde sem valor), com o
  resultado estruturado da cotação gravado como o da busca.
- D076 (Fase 7 do redesenho): área do operador com topo próprio, Saúde com "Entrar…" em
  diálogo, Rastreio com o motivo da sessão de suporte, conversa em balões e modo apresentação na
  Demonstração ao Vivo.
- D075 (Fase 6 do redesenho): Datas e calendários em abas; Planilha com a versão no ar e a
  aguardando no topo; conferência com resumo, barra de aprovação fixa e confirmação nomeando as
  casas que saem do catálogo.
- D074 (Fase 5 do redesenho): Configurações em abas com um Salvar cada, página Equipe e
  plantão, Telegram ligado em um passo ("Conectar e testar") e WhatsApp conectado em Canais.
- D073 (Fase 4 do redesenho): Início com a lista "Para resolver" (do mais urgente para o
  menos, um botão por item) e a situação geral da imobiliária.
- D072 (Fase 3 do redesenho): menu lateral por áreas com contagens, barra inferior no celular e
  faixa do modo suporte com motivo e botão para encerrar.
- D071 (Fase 2 do redesenho): passagens em cartões para o celular, assumir em um toque, tempo de
  espera, botão para abrir a conversa no WhatsApp e desfecho marcado pelo corretor que assumiu.
- D070 (Fase 1 do redesenho): paleta Maré, componentes, ícones, marca Balcão Certo em todas as telas,
  login e páginas públicas com a casca nova.
- D069 (Fase 0 do redesenho): confirmação nomeando o alvo antes de remover membro, liberar data,
  revogar link de demonstração e pausar o assistente; link "Pular para o conteúdo"; foco visível.
- D067: motor de temporada determinístico — `app/domain/holidays.py` calcula feriados BR/SP em
  código (Páscoa via algoritmo gregoriano; Carnaval/Páscoa/Corpus Christi derivados) e resolve as 10
  formas relativas de datas (fim de semana, semana que vem, Réveillon 28/12–02/01, duração relativa,
  virada de ano…), integrado como guarda na extração (`ground_dates`, antes dos demais guards);
  datas passadas voltam a ser perguntadas com texto fixo; importador avisa sobreposição de bloqueios
  do mesmo imóvel sem travar; teste explícito do ranking x BELOW_MIN_NIGHTS; perguntas de regra de
  pet respondidas pela aba Regras; sem migração nova (`docs/DECISIONS.md`, D067).
- D066: hardening multi-tenant de pré-produção — cota por imobiliária na fila
  (`TENANT_RATE_LIMIT_PER_MINUTE`, padrão desligado; contador atômico por `tenant_id` antes da fila/IA)
  contra *noisy neighbor*; novos testes anti-IDOR de mutação cross-tenant no painel
  (`test_cross_tenant_mutations_denied_no_side_effects`) e auditoria documentada de RLS/fila,
  sem migração nova (`docs/DECISIONS.md`, D066).
- D065: comando `/reset` (e `/novo`) no Telegram para reiniciar a conversa em demos e testes —
  autorizado só pelos chat IDs de `TELEGRAM_ADMIN_CHAT_IDS`; fecha a conversa, confirma com texto
  fixo e a próxima mensagem recomeça do zero (aviso de privacidade reenviado); fora da lista, o
  comando é ignorado em silêncio. Sem migração nova.
- D064: cardápio numérico configurável sem IA (“menu” + dígitos estáveis em qualquer fase, opção
  humana preservando o imóvel em foco); áudio sem transcrição com resposta fixa
  (`media_unsupported`); reações curtas nunca abrem corretor; busca sem resultado cita a região
  atendida; `/start` rastreável (`start_command`); busca parcial quando há filtro útil.
- D063: guia para agentes (`AGENTS.md`, `docs/agentes/`), mapa gerado do código com teste de
  sincronia, `make verificar` (igual ao CI) e `make test-deps-local` (sem Docker).
- D062: link de fotos do imóvel em foco sem IA; `/start` do Telegram com boas-vindas e aviso de
  privacidade sem IA; mensagens em rajada respondidas uma vez só.
- D061: canais por imobiliária (`/painel/canais`) e canal Telegram pela Bot API oficial — token
  cifrado, webhook com segredo, chats do piloto, mesmo motor/catálogo/guardas do WhatsApp,
  liga/desliga do WhatsApp; `make check-isolation` (auditoria de RLS por imobiliária).
- D060: visita/proposta citando um código do catálogo aprovado sem busca antes abre a passagem
  com o card do imóvel.
- D057–D059: idempotência do turno, guardas de referência/comercial/institucional e perfil
  institucional por imobiliária.
- D056: perguntas laterais por temperatura (captação/administração/investimento → corretor;
  horário/endereço → resposta curta), memória de sessão (lista vigente, janela de 6 códigos,
  imóvel em foco, retomada "esse aí"/"o primeiro"/código) e log `turno_processado` por volta.

### Corrigido
- D080: "mil, tá apertado" virava negociação e "500 mil" virava aluguel mensal; "abaixo de 300
  mil" listava acima do teto primeiro; sala comercial em 1º para moradia; "me fala mais do
  RITAAP0889" e "valor mensal" respondiam "vou confirmar com o corretor"; taxa de pet e menor de
  idade respondiam a caução; "casa" na temporada listava apartamentos; "outro bairro" repetia o
  bairro; "aceita pet" zerava a busca na Rita; "pelo menos 2 vagas" mostrava 1 vaga; "quinta a
  domingo" saía na segunda; despedida perguntava a modalidade e inventava datas; "aquela família
  reservou até quando?" prometia confirmar; texto de plantão repetido com passagem aberta;
  "/reset" no WhatsApp ia à IA; UUID no log como chave Pix.
- D079: "alugar"/"aluguel"/"locação" (com erros de digitação) depois de uma busca de venda listava
  imóveis à venda; agora resolve aluguel e descarta os filtros da venda. Modalidade sem imóvel no
  catálogo diz que não há opções e oferece o corretor, sem trocar de modalidade em silêncio.
- D079: `docker-compose.yml` não repassava `LLM_BASE_URL`, `LLM_REASONING_EFFORT`,
  `LLM_TIMEOUT_SECONDS` e `LLM_REFUSAL_FALLBACK` (o contêiner com `openai_compatible` não subia).
- D079: "mais barato" desempata pelo total mensal; sem ponto duplo depois da região; "região
  central" é o Centro; sem o aviso de calendário desatualizado, sem "pelos dados que você já me
  deu" e sem "Olá!" repetido no meio da conversa; "Módulo 1" não casa mais com "Módulo 10".
- D078: cotação respeita a lotação; passagem aberta não duplica; "quero a 2" leva a casa ao
  corretor; check-in/out vêm da aba Regras; data inexistente não vira cotação; diária sem período
  pede as datas; "e se formos 6?" recota o mesmo imóvel; "2 casal e 3 criança" = 7 hóspedes.
- D078 (IA real): "casa para 4" sem hóspedes na extração preenche o grupo; nomes de atributo da
  IA ("aceita pet", "capacidade de pessoas") respondem com o dado; cartão/Pix na mensagem vai ao
  corretor como pagamento; inglês/espanhol claros vão como outro idioma; pedido de dados de outro
  cliente é sempre fora de escopo; "valor"/"e para 2 noites?" com imóvel em foco recotam; passagem
  com motivo novo (visita depois de financiamento) não é engolida.
- D068/D077: borda de bloqueio ("e o AP1096 de 15/01 a 20/01?" e "e de 18/01 a 22/01?") cota
  em vez de pedir o número de pessoas; código só de temporada não pergunta a modalidade; card da
  cotação sem bairro repetido.
- D068: "e se fossem N noites?" depois de cotar um código citado numa busca voltou a
  recalcular em vez de passar ao corretor; cotação focada avisa disponibilidade a confirmar com
  datas vencidas.
- D076: contraste dos chips de cenário e da hora no balão da Demonstração ao Vivo; conversa e
  linha do tempo do simulador alcançáveis pelo teclado.
- D074: tabela da Equipe cortava e-mails longos no celular.
- D070: campo de arquivo da Planilha sem rótulo; contraste da borda de campo na paleta nova.
- D069: contraste WCAG AA dos botões no tema escuro, dos links no tema claro e das bordas de campo;
  aviso duplicado na página Canais.
- D061: o `downgrade` da migração 0015 não apagava as rotas do Telegram (FORCE RLS também vale
  para o dono) e falhava com elas no banco; teste de ida e volta com dados do Telegram.
- D055: "qual o mais barato/mais caro" busca ordenado por preço (sem pedir código nem passar ao
  corretor); assunto fora do escopo imobiliário tem resposta fixa, sem corretor e sem mexer no
  pedido; a tela da demonstração se recarrega sozinha quando o JS do servidor muda.
- Demonstração ao vivo (D054): título comercial; arquivos estáticos com versão no endereço (fim do
  `Total undefined` por JS antigo em cache); preço e capacidade como rótulos prontos; "Bertioga"
  não filtra bairro; exigências só quando o cliente as cita; a frase da IA respeita o tipo do
  imóvel; modalidade recusada aparece no resumo.

### Adicionado
- Venda e locação anual com valor informado: tolerância de até 10% e ordem do mais próximo ao
  valor para baixo (D053). Caução/fiador/seguro-fiança só passam ao corretor na locação anual; na
  temporada a resposta vem da aba Regras.
- `python -m app.cli convert-demo-listings --slug <demo> [--mode hybrid|sale|annual] [--dry-run]`:
  converte o catálogo legado (só temporada) de uma imobiliária de demonstração em venda/locação
  anual com valores estimados, numa versão nova e aprovada da planilha.
- **Modalidades por imobiliária** (D052): temporada, locação anual e venda. Imobiliária de venda e
  locação anual não pede datas nem hóspedes; mostra valor de venda ou aluguel com condomínio e IPTU
  do cadastro. Pergunta a modalidade quando há mais de uma; recusa com educação a que não atende.
  Migração 0012 (existentes continuam só temporada) e colunas novas na planilha modelo.
- **Simulador WhatsApp do operador** (`/operador/simulador`, D051): demonstração comercial ao vivo em
  tela dividida, com o pipeline real (IA, catálogo, regras) e telefones de teste. Respostas a esses
  telefones ficam gravadas como `simulated` e nunca vão à Meta (migração 0011).

### Segurança
- Revisão LGPD de 24/11/2026, itens P2:
  - Risco-004: entrar numa imobiliária como suporte e consultar o rastreio exigem **motivo**
    (lista fixa + detalhe curto mascarado), gravado na trilha e mostrado nos acessos.
  - Risco-005: o gestor vê em **Painel → Acessos do suporte** quem do suporte entrou na conta, o que
    fez e por quê (90 dias), e o relatório semanal traz a contagem. Selo "Você está como suporte" no
    topo do painel quando o operador está numa conta (UX-3).
  - Risco-006: o log de acesso do Caddy vai para arquivo (`/data/logs/acesso.log`) e é apagado
    em 30 dias (D050).
  - Risco-007: política de privacidade e aviso padrão declaram a transferência internacional
    (Meta, IA, transcrição; LGPD art. 33).
- Revisão LGPD de 24/11/2026 (`docs/revisao-2026-11-24.md`), itens P1:
  - Risco-002: o filtro por telefone e a exportação do Rastreio passam a ser POST com CSRF; o
    telefone não vai mais na URL. Os logs do Caddy (acesso e erro) apagam `telefone`/`phone` da URL
    e encurtam o IP.
  - Risco-001: retenção diária (D048). Hóspede sem conversa há mais de `RETENTION_DAYS` (180) e sem
    passagem aberta perde nome e telefone; registrado na trilha como "Retenção aplicada".
  - Risco-003: livro de eliminações fora do banco (D049). Cada exclusão de titular vai para um volume
    próprio, copiado no backup e na cópia externa; `make restore` reaplica o livro, e quem pediu
    exclusão não volta com um backup antigo. Nova variável obrigatória em produção:
    `ERASURE_LEDGER_PATH` (já definida no docker-compose).

### Alterado
- Alertas do operador não se repetem quando só a contagem muda (ex.: "3" → "4 mensagens não
  entregues"); mudar de nível ou de motivo avisa de novo. Antes, cada entrega falha gerava outro
  e-mail (A-1).
- Rastreio: regras puras (rótulos, grupos, filtros, resumos, CSV) separadas em
  `app/domain/trace.py`, testadas sem banco; a rota ficou com HTTP e consulta (C-1). A busca por
  telefone passa a achar também números de fora do Brasil, como o de teste da Meta (+1 555…).
- Erros de envio da Meta aparecem em português, com o que fazer, no Rastreio, na linha do tempo e na
  Saúde (130497, 131047, 131026, 131049, 131056, 131048, 131031, 368, 190); o texto original segue
  na trilha e no CSV (UX-1, `app/domain/meta_errors.py`).
- API da Meta na versão v25.0 por padrão (era v21.0). Em instalações existentes, ajuste
  `WHATSAPP_API_BASE_URL` no `.env`.
- Rastreio: consultas, exportações e acessos de suporte saem da visão "todos" e ganham o filtro
  "acessos"; continuam gravados na trilha e no CSV de "todos".

### Adicionado
- Rastreio de ponta a ponta (D047):
  - status de entrega da Meta (enviada, entregue, lida, falhou com código) gravado na mensagem e
    na trilha imutável;
  - cada mensagem recebida e cada eco do app WhatsApp Business também entram na trilha;
  - entrega que falhou vira erro na Saúde do operador;
  - página `/operador/rastreio` com filtros, conferência da cadeia de hash, linha do tempo da
    conversa e exportação em CSV; as consultas ficam registradas.
- `scripts/numero-teste-meta.sh` e `docs/numero-teste-meta.md`: liga o número de teste da Meta à Demo
  Riviera em um comando (credenciais sem eco, provedor oficial, conferência do webhook) e explica o
  modo sombra enquanto a Meta bloquear envios (erro 130497).
- `scripts/teste-local.sh` e `docs/teste-local.md`: instalação local em um comando (portas
  automáticas, operador, demonstração, link do kit, testes opcionais) e roteiro de teste de cada tela.
- `make demo-link` / `python -m app.cli create-demo-link`: link do kit pela linha de comando.
- Portas configuráveis (`HTTP_PORT`, `HTTPS_PORT`, `PUBLIC_BASE_URL`) para teste local.
- `AGENTS.md` para agentes de código além do Claude Code.
- Kit de demonstração para vendas: conversa com aparência de WhatsApp em `/demo` pelo pipeline real,
  celular do corretor com "Responder 1", imobiliárias fictícias Maré Alta (8 casas) e Pousada Recanto da
  Enseada (6 quartos), links com token revogáveis em `/operador/demo` e limpeza diária.

### Corrigido
- Rastreio: identificadores internos (ids de usuário, planilha, mensagem) saíam como `[CHAVE_PIX]`
  no CSV e na tela, porque têm o formato de uma chave Pix aleatória; a máscara agora vale só para
  texto livre (`mask_structured`). Coluna `data_hora_utc` renomeada para `data_hora` (vem com o fuso).
  Todos os eventos da trilha têm descrição em português.
- Erro de envio pelo WhatsApp agora registra o código e o motivo que a Meta devolve (mascarados);
  antes o log dizia só "API respondeu 400", sem dizer se era token, versão ou destinatário.
- `numero-teste-meta.sh` parava sem aviso na conferência do webhook quando o `.env` não tinha
  `PUBLIC_BASE_URL` (o padrão na VPS); agora usa `https://<DOMAIN>`. Também recusa uma chave secreta
  fora do formato (32 hex) ou um token que não começa com EAA, e recria os serviços para aplicar a
  chave nova.
- QR do autenticador (TOTP) saía cortado na tela e não era lido pelo app; agora escala sem
  cortar, com margem e fundo branco também no modo escuro.
- Painel do operador mostrava a situação em inglês ("active"); agora "atendendo", "modo sombra" etc.
- Imobiliárias de demonstração não geram mais o alerta "nenhuma mensagem recebida em 48 h".
- Demonstração: as datas das empresas fictícias são renovadas na limpeza diária; antes, depois de 24 h,
  os cartões diziam que a disponibilidade não foi atualizada.
- Demonstração no computador: sugestões em linhas, sem barra de rolagem horizontal.
- Guia de teste local citava o webhook em `/webhook`; o caminho é `/webhooks/whatsapp`.

### Segurança
- Tokens de convite, troca de senha e demonstração não aparecem mais no log de requisições.

## [1.0.0rc1] - 2026-11-22 · M11 Candidata à Versão 1.0

### Adicionado
- Central de ajuda (`/ajuda`), termos de uso, política de privacidade e página de status pública.
- Conjunto de ouro com 100 casos (65 fluxos e 35 adversários).
- Revisão de segurança (`docs/seguranca.md`) com testes que percorrem todas as rotas.
- Checklist do lançamento (`docs/lancamento.md`).

### Alterado
- Sessão do painel com limite de 12 h e token trocado ao concluir o autenticador.

### Corrigido
- Worker marcado como "unhealthy" no CI: o teste de saúde importava o processo inteiro (2,3 s) e,
  com os 40 laços ativos, estourava o limite de 5 s. Agora é `python -m app.core.healthcheck`.

## [0.11.0] - 2026-11-22 · M10 Implantação guiada, plantão, resultados

### Adicionado
- Assistente de implantação com 7 passos e progresso salvo; conexão do número com teste antes de
  salvar; simulador de conversa no painel; progresso visível ao operador.
- Escala de plantão por corretor; o rodízio só avisa quem está de plantão.
- Painel de resultados (hoje, 7 e 30 dias) com contatos por dia.
- Resumo semanal por WhatsApp (template `resumo_semanal`), com consentimento.

### Corrigido
- O app não subia com `GOOGLE_SERVICE_ACCOUNT_JSON` vazio (padrão do compose); vazio ou inválido agora
  só desliga a ligação com o Google, com erro no log.

## [0.10.0] - 2026-11-22 · M9 Calendários e planilha Google

### Adicionado
- Calendário iCal por casa (Airbnb, Booking, Vrbo ou sistema próprio): leitura a cada 15 min, bloqueios
  automáticos, alerta após 3 falhas, datas em dia sozinhas quando todas as casas têm calendário.
- Planilha Google sincronizada: bloqueios entram direto; mudança de casa, tarifa ou regra vira versão que
  pede aprovação, com e-mail ao gestor.
- Telas "Calendários" e "Planilha Google" no painel; central de ajuda `app/web/content/ajuda/calendarios.md`.

### Corrigido
- Tela do modo sombra mostrava a mensagem anterior do hóspede (a resposta agora guarda os ids das
  mensagens do lote, sem o texto).

## [0.9.0] - 2026-11-22 · M8 Operação

### Adicionado
- Cópia externa do backup (S3 compatível, opcional), `make restore` (restaura à parte, confere e troca)
  e `make restore-drill` (exercício com tempo medido).
- Alertas ao operador por e-mail: fila, disco, backup, IA fora, validador, datas, webhook, qualidade do
  número, passagens e mensagens paradas.
- Tela "Situação" no painel: modo sombra para conferir respostas e ativar o atendimento.
- Worker com várias conversas ao mesmo tempo (`WORKER_CONCURRENCY`); teste de carga (`make load`).
- Recuperação automática de mensagens paradas; worker resiste a Redis e Postgres fora do ar.
- Runbook completo (alertas, backup, falhas, incidentes).
- Ajustes do time: PARAR vale para todos e bloqueia templates; e-mail semanal desligável; auditoria
  das datas com quem, por onde e quando.

### Corrigido
- Modo sombra criava passagem real e avisava o corretor.
- Mensagem perdida quando o Redis caía entre gravar e agendar.
- Fila de falhas sem limite; restauração sem os donos das tabelas.

## [0.8.0] - 2026-11-22 · M7 Painel, lembrete, relatório, demonstração e titular

### Adicionado
- Painel com e-mail + senha + TOTP obrigatório para todos; convite, nova senha, bloqueio por tentativas,
  CSRF e CSP restrita.
- Painel do gestor: estado e pausa do assistente, envio/conferência/aprovação da planilha, datas (bloquear,
  liberar, confirmar), passagens (assumir, desfecho), configurações (nome, tom, telefone, horário),
  equipe e "Meus avisos" (consentimento dado pela própria pessoa).
- Painel do operador: saúde de cada imobiliária e entrada como suporte auditada; `make tenant`,
  `make operator`, `make reset-totp`.
- Lembrete das 9h por WhatsApp com respostas "OK" e "CASA12 28/12-02/01"; relatório semanal por e-mail.
- Direitos do titular: PARAR/VOLTAR, exportar e apagar por telefone; aviso de privacidade público.
- Modo demonstração (`make seed-demo`), com o número de teste da Meta opcional.
- Qualidade do número consultada a cada hora. Conjunto de ouro com 70 casos.

### Corrigido
- Telefone do hóspede não vai mais para o `audit_log` na confirmação ao corretor.
- Falha no escalonamento quando o hóspede tinha pedido PARAR.
- Resposta de atributo com artigo errado em casas de nome masculino ("A Sobrado").

## [0.7.0] - 2026-11-22 · M6 Passagem ao corretor

### Adicionado
- Aviso de passagem ao corretor de plantão por template do WhatsApp, em rodízio, com cópia ao gestor e
  consentimento obrigatório.
- Assumir pelo "responda 1" ou pelo painel, com 24 h de silêncio do assistente; eco do app opcional.
- Escalonamento em tempo comercial (10/15/60 min) com scheduler; resposta fora do horário com o horário de
  retorno.
- Pausa geral e desfecho das passagens, auditados; envio de e-mail por SMTP.
- Comparação de modelos no `make golden-live` e registro do fallback de recusa no `audit_log`.
- Conjunto de ouro com 55 casos.

### Alterado
- Planilha: colunas `primeira_noite`/`ultima_noite` (Tarifas) e `entrada`/`saida` (Bloqueios).
- Modelo sugerido no `.env`: `claude-haiku-5-5`.

## [0.6.0] - 2026-11-22 · M5 Resposta ao hóspede

### Adicionado
- Extração de intenção por LLM com JSON validado contra esquema; FakeLLM determinístico.
- Decisão do próximo passo com gatilhos de passagem ao corretor.
- Cards e textos por template, com aviso legal; respostas de atributo só com dado da planilha.
- Validador das frases do LLM, com nova tentativa e frase fixa.
- Pipeline de resposta com trilha de auditoria completa, modo sombra e contingência.
- Conjunto de ouro com 41 casos (`make golden`, `make golden-live`).

### Corrigido
- Mensagens do lote só são marcadas como tratadas depois do envio da resposta.

## [0.5.0] - 2026-11-21 · M4 Webhook, fila e transcrição

### Adicionado
- Webhook oficial do WhatsApp com assinatura obrigatória e gravação idempotente.
- Fila em Redis com debounce (6 s / 20 s), prioridade para contato novo, limite anti-abuso e
  retomada de trabalho.
- Worker com portões de atendimento (pausa, opt-out, conversa assumida, silêncio) e transcrição de
  áudio por API.
- Gateway da Cloud API (Meta ou parceiro) e transcritor, com fakes.
- Estado da conversa e esquema da extração validados.
- Cifra AES-256-GCM dos tokens de terceiros no banco.

### Corrigido
- Logs não mascaram mais os IDs internos (`tenant_id`, `conversation_id`).

## [0.4.0] - 2026-11-21 · M3 Cálculo de valor e busca

### Adicionado
- Cálculo do valor estimado com tarifas por noite, pacotes (fechado/aberto), mínimo de noites e
  taxa de limpeza, em centavos.
- Busca com filtros obrigatórios, orçamento, dados vencidos e ranking estável (até 3 casas).
- Exigência de cobertura de 90% nos módulos centrais na CI.

## [0.3.0] - 2026-11-21 · M2 Planilha modelo, importação e aprovação

### Adicionado
- Planilha modelo com validação de células (`make template`) e exemplo Demo Riviera com 10 casas.
- Importador com erros por aba/linha/coluna e avisos não bloqueantes (tarifa futura, lacuna de
  tarifa, capacidade, link de fotos fora do ar).
- Checagem HTTP dos links de fotos com proteção contra SSRF.
- Versões dos dados (snapshot) com hash, aprovação registrada e rejeição.
- Comando `python -m app.importer` (template, sample, check).

## [0.2.0] - 2026-11-21 · M1 Modelo de dados, RLS e isolamento

### Adicionado
- Modelos e migração inicial das tabelas da seção 6 do SPEC.
- Row-Level Security forçado em todas as tabelas de negócio, com falha fechada.
- Sessões com escopo de tenant e filtro automático por `tenant_id` nas consultas ORM.
- Trilha de auditoria só de inclusão, encadeada por hash por tenant, com verificação de integridade.
- Testes de isolamento entre imobiliárias que cobrem todas as tabelas automaticamente.

## [0.1.0] - 2026-11-21 · M0 Esqueleto

### Adicionado
- Esqueleto do monólito modular (FastAPI), processos `worker` e `scheduler` com heartbeat.
- `/health/live` e `/health` (Postgres e Redis).
- Logs JSON com `tenant_id`, `conversation_id`, `trace_id` e mascaramento de dados pessoais.
- Docker Compose com Caddy (HTTPS), Postgres 16, Redis 7 e backup diário cifrado.
- Papéis de banco com menor privilégio (`rentaldesk_owner`, `rentaldesk_app`, `rentaldesk_ops`).
- `install.sh` para VPS Ubuntu LTS, `gen-env.sh`, `Makefile`.
- CI: lint, tipos, testes, auditoria de dependências, SAST, segredos, imagem e teste de fumaça.
- Roteiro da verificação técnica de coexistência e capturador de webhook.
