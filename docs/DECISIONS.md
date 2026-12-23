# Decisões técnicas

Decisões que não estão no SPEC. Formato: contexto → escolha → alternativas.
A mais recente fica embaixo.

---

## D001 · Gerenciador de dependências: uv com lockfile (M0)

- **Contexto:** o SPEC exige dependências fixadas (OpenSAMM, Implementação) e build reprodutível.
- **Escolha:** `uv` com `pyproject.toml` (faixas de versão) + `uv.lock` (versões e hashes exatos).
  A imagem Docker instala com `uv sync --frozen --no-dev`. O projeto não é empacotado (`package = false`).
- **Alternativas:** pip-tools (mais lento, dois arquivos), Poetry (mais pesado e mais lento no Docker).

## D002 · Fila própria em Redis, sem `arq` (M0)

- **Contexto:** o plano inicial era o `arq`. A versão atual dele exige `redis<6`, e o cliente atual é o
  8.x. Além disso, o debounce do RF05 (reagendar a cada mensagem, máximo de 20 s) e a prioridade para
  contato novo (RF20) não cabem bem no modelo de jobs do `arq`.
- **Escolha:** fila própria sobre **Redis Streams** com grupo de consumidores (entrega ao menos uma vez,
  reprocessamento de mensagens pendentes, idempotência pelo ID externo), implementada no M4. O laço de
  processo, o heartbeat e a parada limpa já ficam prontos no M0 (`app/core/service.py`).
- **Alternativas:** `arq` com `redis<6` (cliente antigo, sem correções de segurança); Celery
  (dependência pesada, síncrona); RQ (síncrona, sem agendamento fino).

## D003 · Driver de banco: psycopg 3 para tudo (M0)

- **Escolha:** `psycopg[binary]` 3 atende o SQLAlchemy assíncrono (app, worker) e o síncrono (Alembic).
  Um driver só, com suporte a `SET LOCAL` por transação, que o RLS usa (M1).
- **Alternativa:** asyncpg + psycopg2 (dois drivers, duas fontes de bug).

## D004 · Cliente HTTP: httpx2 (M0)

- **Contexto:** o `TestClient` do Starlette 1.x passou a usar `httpx2` (sucessor do httpx, mantido pela
  Pydantic) e marca o httpx como obsoleto.
- **Escolha:** `httpx2` para testes e para os adaptadores (WhatsApp, LLM, transcrição) a partir do M4.

## D005 · Logs: structlog em JSON com mascaramento central (M0)

- **Escolha:** `structlog` renderiza JSON e também captura os logs da biblioteca padrão (uvicorn,
  SQLAlchemy). Todo evento tem `tenant_id`, `conversation_id` e `trace_id` (nulos quando não se aplicam).
  Um processador central **descarta** valores de chaves sensíveis (`phone`, `text`, `name`, `body`,
  `token`...) e **mascara** CPF, CNPJ, cartão, e-mail, chave Pix aleatória e telefone em qualquer texto.
  O mascaramento é puro (`app/core/masking.py` (movido do `domain` no M8: o core não importa o domínio)) e será reaproveitado nos prompts (M5).
- O log de acesso do uvicorn fica desligado; o `TraceMiddleware` registra cada requisição com
  `trace_id` e duração. `/health` e `/health/live` vão para DEBUG (Docker, Caddy e o monitor chamam a
  cada poucos segundos).

## D006 · Papéis de banco (M0)

| Papel | Uso | Atributos |
|---|---|---|
| `postgres` | superusuário; só o serviço de backup | — |
| `rentaldesk_owner` | dono do esquema; só migrações | `NOSUPERUSER NOBYPASSRLS` |
| `rentaldesk_app` | caminho de requisição (app, worker, scheduler) | `NOSUPERUSER NOBYPASSRLS` |
| `rentaldesk_ops` | tarefas globais do operador (SPEC, seção 6) | `BYPASSRLS` explícito |

- Criados por `deploy/postgres/init-roles.sh` (idempotente), na primeira subida do Postgres ou na CI.
- Cada contêiner recebe só a senha do papel que usa (o app não conhece a do dono nem a do superusuário).
- O RLS em si (com `FORCE ROW LEVEL SECURITY`, para valer também para o dono) entra no M1.

## D007 · Versão durante o desenvolvimento (M0)

- **Escolha:** `0.<marco+1>.0` até a 1.0: M0 = `0.1.0`, M1 = `0.2.0` ... M10 = `0.11.0`. A tag `v1.0.0`
  só sai com a definição de pronto do SPEC atendida. A versão está em `pyproject.toml` e
  `app/__init__.py`, e aparece no `/health`.

## D008 · Caddy sem e-mail ACME (M0)

- **Contexto:** `email {$ACME_EMAIL}` vazio quebra o Caddyfile, e o Let's Encrypt deixou de mandar
  avisos de expiração por e-mail em 2025.
- **Escolha:** sem e-mail. A renovação é automática; o monitor externo do M8 alerta se o certificado
  estiver perto de vencer.

## D009 · Backup no M0: dump local cifrado (M0)

- **Escolha:** o serviço `backup` já gera, uma vez por dia (`BACKUP_HOUR`), um `pg_dump` cifrado com
  `gpg --symmetric --cipher-algo AES256` em volume próprio, roda como usuário `postgres` (não root),
  apaga arquivos com mais de 30 dias e nunca deixa arquivo truncado (`pipefail` + escrita em `.partial`).
- O envio para armazenamento externo S3 compatível, o `make restore` e a simulação de RTO entram no M8,
  como manda o SPEC.

## D010 · Imagens base e build atrás de proxy (M0)

- Imagem da aplicação: `python:3.12-slim-bookworm`, em dois estágios, usuário sem privilégio
  (uid 10001), sistema de arquivos somente leitura, `cap_drop: ALL` e `no-new-privileges` no compose.
- O Dockerfile aceita um segredo de build opcional `extra_ca` (certificado de proxy corporativo). Sem
  ele, o build é o normal. Não afeta a imagem final.

## D011 · Usuários, vínculos e tabelas globais (M1)

- **Contexto:** o login acontece antes de se saber a imobiliária, e o webhook recebe o
  `phone_number_id` antes de saber o tenant. Com RLS em tudo, essas duas buscas seriam impossíveis.
- **Escolha:**
  - `app_user`: identidade global (e-mail, hash de senha, segredo TOTP cifrado, `is_operator`). Sem
    `tenant_id` e sem dados de negócio. Implementa o `user` do SPEC.
  - `tenant_member`: papel (gestor/corretor) de um usuário numa imobiliária. RLS: lê os vínculos do
    próprio tenant **ou** do usuário logado (`app.current_user_id`); escreve só no próprio tenant.
  - `tenant_route`: `phone_number_id` → tenant. Leitura global (só identificadores públicos, sem token);
    escrita só no próprio tenant.
  - `tenant`: RLS por `id`. O papel da aplicação **não insere** imobiliárias (só o operador, com
    `rentaldesk_ops`) e só altera as colunas de configuração.
  - A lista `GLOBAL_TABLES` (`app/models/__init__.py`) é a única exceção aceita pelo teste de
    isolamento; tabela nova sem `tenant_id` fora dessa lista quebra o teste.
- **Alternativas:** função `SECURITY DEFINER` para o login e o roteamento (esconde a regra dentro do
  banco e exige dono com `BYPASSRLS`); `user` com `tenant_id` (gestor de duas imobiliárias precisaria de
  duas contas).

## D012 · Valores fechados como texto + CHECK (M1)

- **Escolha:** status, papéis, origens e desfechos são `varchar` com `CHECK (col IN (...))`, gerados a
  partir de `StrEnum` (`app/models/enums.py`).
- **Alternativa:** `ENUM` do Postgres (acrescentar valor exige migração especial e não roda em
  transação).

## D013 · Snapshot de dados e bloqueios (M1)

- **Escolha:** imóveis e tarifas pertencem a um `data_snapshot` imutável; `tenant.active_snapshot_id`
  aponta para o aprovado em uso (RF15). Aprovar = trocar o ponteiro, numa transação. Bloqueios **não** são
  versionados (mudam pelo painel, pelo lembrete das 9h e pelo iCal, sem aprovação — RF16, RF26, RF27) e
  referenciam o imóvel pelo `codigo`, estável entre versões.
- No banco, todo período (estadia, tarifa, bloqueio) é guardado como `start_date` ≤ noite < `end_date`
  (fim exclusivo). Como a planilha expressa o fim de tarifas e bloqueios é decidido na importação (M2).

## D014 · Auditoria encadeada no banco, por tenant (M1)

- **Escolha:** gatilho `BEFORE INSERT` em `audit_log` calcula `seq`, `prev_hash`, `created_at` e
  `hash = sha256(prev_hash ‖ campos canônicos)`, com trava consultiva por tenant (a corrente não
  bifurca com inclusões simultâneas). Valores enviados pelo cliente para esses campos são ignorados.
  Uma corrente por tenant: imobiliárias não disputam a mesma trava.
- UPDATE e DELETE: sem permissão para os papéis de execução **e** recusados por gatilho até para o
  dono do esquema; TRUNCATE também. `audit_log_verify(tenant)` devolve o primeiro `seq` adulterado.
- `audit_log` não tem chave estrangeira para `conversation`: a trilha sobrevive à anonimização (RF21).
  O conteúdo gravado não terá nome nem telefone (SPEC, seção 7, item 8), então a trilha pode ser
  mantida pelo prazo legal sem impedir o direito de exclusão.
- `privacy_notice` também é imutável por versão.

## D015 · Filtro por tenant também na aplicação (M1)

- **Escolha:** sessões criadas por `scoped_session_factory` aplicam `set_config(..., true)` em toda
  nova transação (evento `after_begin`) e acrescentam `tenant_id = <atual>` a toda consulta ORM sobre
  modelos `TenantScoped` (`with_loader_criteria`). Mesmo um `where` explícito para outro tenant volta
  vazio. Sem tenant, a política devolve zero linhas (falha fechada).

## D016 · Períodos na planilha: colunas sem ambiguidade (M2, revisado em 22/11/2026)

- **Contexto:** a v1 da planilha usava `inicio`/`fim` em Tarifas e Bloqueios, e não ficava claro se
  `fim` era a última noite ou o dia da saída; a diferença muda o preço e a disponibilidade.
- **Decisão do time:** manter a regra interna (noite de entrada incluída, dia de saída excluído) e
  trocar os nomes das colunas:
  - Tarifas: `primeira_noite` e `ultima_noite`, as duas **incluídas**. O importador converte para o
    banco com `fim = ultima_noite + 1 dia` (`rate_period` em `app/importer/validate.py`).
  - Bloqueios: `entrada` e `saida` do hóspede; `saida` já é o dia em que a casa fica livre, sem
    conversão.
- Um período de tarifa de uma noite só é válido (`primeira_noite = ultima_noite`). Bloqueio com
  `saida` igual ou antes da `entrada` é erro.
- Mensagens de sobreposição e lacuna falam em noites ("noites de 28/12/2026 a 28/12/2026 sem tarifa").
- SPEC, seção 8, e a central de ajuda (`app/web/content/ajuda/planilha.md`) atualizados.

## D017 · Avisos não bloqueantes da importação (M2)

- RF14 pede avisos para casa sem tarifa futura, link de fotos fora do ar e capacidade incoerente.
  "Capacidade incoerente" foi traduzida em duas regras conservadoras, só de aviso: mais suítes que
  quartos; mais de 4 hóspedes por quarto.
- Acrescentado: **lacuna entre tarifas** da mesma casa (noites sem tarifa = casa não cotável nessas
  datas, SPEC seção 6). **Sobreposição** de tarifas é **erro**, porque tornaria ambígua a tarifa da
  noite.
- Coluna desconhecida = aviso (ignorada); aba Bloqueios ou Regras ausente = aviso; Imoveis ou
  Tarifas ausente = erro.
- Erros em cascata são evitados: uma casa com erro em outra coluna não faz suas tarifas acusarem
  "código inexistente".

## D018 · Aprovação da planilha (M2)

- Aprovar troca `tenant.active_snapshot_id`, marca a versão anterior como `superseded` e grava quem,
  quando e o hash no `audit_log` (RF15). As versões são numeradas por imobiliária; importações e
  aprovações da mesma imobiliária são serializadas por trava na linha do tenant.
- Os bloqueios da aba Bloqueios ficam guardados na versão e só viram linhas de `block` na aprovação,
  substituindo **apenas** os bloqueios de origem `spreadsheet`. Os de painel, lembrete e iCal ficam.
- Aprovar uma planilha conta como atualização das datas (`availability_updated_at`, RF13): o gestor
  acabou de revisar e aprovar a aba Bloqueios.

## D019 · Leitura de .xlsx: openpyxl + defusedxml, com limites (M2)

- `openpyxl` (leitura e geração, com validação de células) e `defusedxml` (o openpyxl passa a usá-lo
  para o XML, contra ataques de entidade). Dependências leves, puro Python.
- Limites contra arquivo malicioso: 5 MB, 100 MB descompactados, 500 entradas no zip, e linhas por aba
  (Imoveis 1.000, Tarifas e Bloqueios 20.000, Regras 50).

## D020 · Checagem dos links de fotos com proteção contra SSRF (M2)

- A checagem roda **antes** e **fora** da transação do banco. Só http/https nas portas padrão;
  o nome é resolvido e qualquer endereço não público (privado, loopback, link-local, reservado,
  multicast) é recusado; cada redirecionamento (até 3) é conferido de novo; HEAD com recurso a GET.
  O resultado mostrado é só "no ar / fora do ar", sem o conteúdo da resposta.
- Risco residual conhecido: troca de DNS entre a checagem e a conexão (DNS rebinding). Como a
  resposta não é exposta, o impacto se limita a uma requisição cega.

## D021 · Detalhes de `pricing` e `search` não fixados no SPEC (M3)

- **Pacote fechado coberto em parte:** a estimativa (`total_cents`) soma o **pacote completo** (mais as
  diárias das noites fora dele e a limpeza), porque é o que a casa aluga nessas datas. O card mostra as
  datas e o valor do pacote (SPEC); o total só ordena as opções com a mesma flag e entra na soma dos
  valores estimados do relatório.
- **Mínimo de noites:** a flag `below_min_nights` não impede a cotação; o total é o das noites pedidas.
- **Acima do orçamento:** quando nenhuma casa cabe, as "até 3 mais próximas acima" são as de menor total;
  depois seguem a ordem normal do ranking.
- **Dados frescos:** "mais de 24 h" é estrito: 24 h exatas ainda é fresco, 24 h e 1 min é vencido; dado
  nunca atualizado é vencido.
- **Bairro (`neighborhood`):** está no estado da conversa, mas não está entre os filtros obrigatórios
  do SPEC; a busca não filtra por ele. O uso (preferência ou filtro) será tratado na decisão (M5).
- Os tipos `PropertyData`, `RateData` e `BlockData` foram para `app/domain/catalog.py`; o importador e a
  busca usam a mesma definição.

## D022 · Cifra de segredos no banco: AES-256-GCM com rotação (M4)

- **Escolha:** `cryptography` (AESGCM). Chaves em `DATA_ENCRYPTION_KEYS` (`k2:<base64>,k1:<base64>`):
  cifra com a primeira, decifra com qualquer uma (rotação sem migração). O contexto
  (`whatsapp_token:<tenant_id>`) entra como dado associado: um token copiado para outra imobiliária não
  decifra. Usado no token do WhatsApp (M4) e no segredo TOTP (M7).
- `gen-env.sh` gera a chave; **guarde-a fora da VPS** (sem ela os tokens não são recuperáveis).

## D023 · Fila, debounce e worker (M4)

- Implementação da D002 em `app/workers/queue.py`, com scripts Lua atômicos:
  - debounce: prazo = min(última + 6 s, primeira + 20 s), por conversa, num ZSET;
  - streams `jobs:priority` (primeira mensagem de contato novo, RF20) e `jobs:normal`, grupo `workers`;
    o worker lê a prioridade antes; confirma (XACK) só depois de concluir; trabalho não confirmado é
    retomado após 60 s e vai para `jobs:dead` depois de 3 entregas;
  - trava por conversa (um lote por vez); lote que chega no meio é adiado 2 s;
  - anti-abuso: janela deslizante de 60 s por contato; na 16ª mensagem, silêncio de 10 min e **um**
    aviso fixo (`app/domain/messages.py`); mensagens no silêncio são gravadas e não respondidas.
- A ingestão grava no banco **antes** de agendar. O lote leva todas as mensagens de entrada ainda não
  tratadas (`message.processed_at`), na ordem de chegada.
- A transcrição e qualquer chamada externa rodam fora de transação do banco.

## D024 · Autenticação do webhook (M4)

- RF01: `X-Hub-Signature-256` (HMAC-SHA256 do corpo bruto com o app secret) obrigatória; sem segredo
  configurado, todo POST é recusado (falha fechada). Corpo máximo de 1 MB. Erro interno → 500, para a
  Meta reenviar; a idempotência pelo ID externo evita duplicar.
- Se o parceiro (BSP) escolhido não assinar com o app secret da Meta, o modo de autenticação dele entra
  como alternativa configurável, depois da verificação de coexistência (pendência humana).

## D025 · Ecos do app WhatsApp Business (M4)

- Mensagens do campo `smb_message_echoes` (corretor respondendo pelo app) são gravadas como saída com
  origem `business_app`, sem efeito no atendimento. O silêncio automático por eco (RF11) só será ligado
  se a verificação de coexistência passar (SPEC, seção 13, item 3); "responda 1" e o botão "assumir"
  entram no M6 de qualquer forma.

## D026 · Atualização do `.env` entre versões (M4)

- `deploy/gen-env.sh` em um `.env` existente só **acrescenta** as variáveis novas (com segredos
  novos), nunca altera as existentes. `install.sh` o chama sempre, então rodar o instalador de novo
  depois de `git pull` completa o `.env`.

## D027 · Mascaramento de logs não apaga IDs internos (M4)

- Encontrado no teste da stack: o padrão de chave Pix aleatória (UUID) mascarava `tenant_id` e
  `conversation_id`. Chaves de contexto e chaves terminadas em `_id` (geradas pelo sistema) não passam
  pelo mascaramento; texto livre continua mascarado, inclusive UUIDs dentro dele.

## D028 · Provedor de LLM: SDK oficial da Anthropic, modelo por ambiente (M5)

- **Escolha:** `LLMClient` com um único método, `complete_json(system, user, schema)`, usado na extração
  e na redação. Implementação `AnthropicLLMClient` com o SDK oficial `anthropic` (2.12, já sobre
  `httpx2`), `output_config.format` (JSON com esquema) e `output_config.effort` (padrão `low`, pela meta
  de p95 ≤ 15 s). `LLM_MODEL` vem do ambiente; o `.env` gerado sugere `claude-opus-5-5`, e a escolha
  final é feita pelo conjunto de ouro com o LLM real (SPEC, 0b).
- **Recusa de segurança:** para os modelos que aceitam, o pedido vai com o fallback de recusa no
  servidor (`fallbacks: "default"`, beta `server-side-fallback-2026-07-01`), que repete o pedido em outro
  modelo se o primeiro recusar. Desligável com `LLM_REFUSAL_FALLBACK=false`. Se ainda assim vier
  recusa, ou a saída for cortada (`max_tokens`), ou houver erro de rede/API, vale a contingência do SPEC
  (frase fixa + passagem).
- **Revisão de 22/11/2026 (decisão do time):** o `.env` gerado passa a sugerir `claude-haiku-5-5`.
  `make golden-live` compara `claude-haiku-5-5`, `claude-sonnet-5-5` e `claude-opus-5-5` no conjunto de
  ouro e grava `docs/golden/comparacao-AAAA-MM-DD.md` com acertos, critérios de produção, latência p95
  por volta e custo estimado por conversa. Fica o **mais barato aprovado em todos os critérios do SPEC
  (seção 11) com p95 ≤ 15 s**. O fallback de recusa continua ligado, e cada acionamento fica no
  `audit_log` da resposta (`llm_refusal_fallback`: modelo que recusou e modelo que respondeu), junto da
  lista de chamadas ao LLM (`llm_calls`: modelo, tokens, latência). Esses dados também servem à meta de
  custo do SPEC (seção 5).
- `FakeLLM` por regras, determinístico, para `make golden` e desenvolvimento. Outros provedores entram
  como novas implementações da mesma interface, se o conjunto de ouro indicar.
- Pendência humana: chave do provedor com contrato sem uso dos dados para treino.

## D029 · Motor de conversa separado do pipeline (M5)

- `app/workers/engine.py` faz uma volta da conversa sem banco (extração → decisão → busca → texto); o
  conjunto de ouro roda direto nele. `app/workers/pipeline.py` carrega o contexto do banco, chama o
  motor, envia e grava (estado, `intent`, `search_result`, `handoff`, `audit_log`).
- O LLM escreve **só** a abertura e o fechamento das respostas com casas (uma chamada, JSON com as duas
  frases). Perguntas, respostas de atributo, passagem, contingência e avisos são textos fixos do código.
- O `audit_log` de cada resposta guarda hash do snapshot, JSON da extração, decisão, consulta e
  resultado da busca, resultado do validador e texto final (SPEC, seção 7, item 9).
- Modo sombra: imobiliária com status `shadow` tem a resposta registrada (`shadow_response`) e não
  enviada. Imobiliária em implantação ou suspensa não é atendida.
- As mensagens do lote só são marcadas como tratadas depois do envio; falha no envio deixa o lote para
  nova tentativa (e, depois de 3, para a fila morta).

## D030 · Regras do validador e da decisão não fixadas no SPEC (M5)

- Validador: além do SPEC (dígitos, números por extenso, mês com dia, códigos, palavras proibidas), recusa
  "R$"/"reais", links e frases com mais de 220 caracteres; "um"/"uma" são permitidos (artigos); palavras
  proibidas incluem flexões (confirmo, garanto, descontos).
- Decisão: cumprimento no começo pergunta o que falta sem contar como tentativa; agradecimento depois das
  opções responde "fico à disposição" em vez de repetir a busca; pergunta sobre casa não identificada
  pede a referência e conta como tentativa; datas passadas são perguntadas de novo; JSON fora do esquema
  conta como tentativa (RF03). Duas tentativas → passagem (SPEC, seção 7, item 6).
- Sem resultado: texto fixo sugerindo mudar datas, pessoas ou itens, ou falar com um corretor (sem
  passagem automática).
- O aviso de dados vencidos foi escrito sem a palavra "confirmadas" (o detector de afirmação de reserva
  do conjunto de ouro acusou o texto antigo).

## D031 · Conjunto de ouro (M5)

- `tests/golden/cases/*.yaml`: cada caso é uma conversa contra a imobiliária de exemplo; expectativas por
  volta (ação, passagem, casas, trechos) e critérios automáticos em toda resposta: nenhum valor, data,
  código ou mínimo de noites fora do resultado da busca; aviso em todos os cards; nenhuma afirmação de
  reserva; dado pessoal da mensagem nunca vai sem máscara ao LLM.
- `make golden` (FakeLLM, na CI) exige todos os casos; `make golden-live` (LLM real) exige os critérios
  de produção do SPEC (seção 11). 41 casos no M5 (21 fluxos, 20 adversários); 100 até o M11.

## D032 · Horário dos corretores e tempo comercial (M6)

- `tenant.broker_hours`: dia da semana (0 = segunda) → turnos `["HH:MM", "HH:MM"]`, fim exclusivo, fuso
  America/Sao_Paulo; aceita turno partido. Validado em `app/domain/hours.py`.
- Enquanto a imobiliária não configurar (assistente de implantação, M10), vale **todos os dias,
  9h às 18h**. Horário inválido salvo no banco cai no padrão, com log de aviso.
- Os prazos do RF12 contam **tempo comercial**: fora do horário os relógios param, e a passagem criada à
  noite começa a contar na abertura do plantão (`handoff.clock_started_at`).

## D033 · Passagem ao corretor na prática (M6)

- **Aviso por template:** o aviso sai do número da imobiliária para o WhatsApp pessoal do corretor, fora de
  qualquer janela de 24 h; por regra da Meta, só por template aprovado (`docs/whatsapp-templates.md`,
  pendência humana). Só recebe quem tem `consent` ativo para `handoff_alert` no mesmo telefone.
- **Rodízio:** nova passagem vai para quem recebeu passagem há mais tempo (ou nunca); a cada 10 min
  comerciais sem assumir, vai para o próximo da lista, em ciclo (sozinho no plantão, recebe de novo). A
  escala por dia e horário de cada corretor (RF29) entra no M10; até lá, "de plantão" = corretores com
  WhatsApp e consentimento, dentro do horário da imobiliária.
- **"Responda 1":** a resposta do corretor chega ao webhook como mensagem de um contato; se o telefone é de
  um corretor ou gestor cadastrado, a mensagem vira comando e não entra no fluxo de hóspede (vale mesmo com
  o assistente pausado). "1", "assumir" ou "assumo" assumem a passagem aberta mais recente atribuída a ele
  (gestor: qualquer passagem aberta); qualquer outra mensagem recebe uma orientação curta. A confirmação
  inclui o telefone do hóspede, para o corretor achar a conversa no app.
- **Assumir** (WhatsApp, painel ou eco): passagem `assumed`, conversa `human` e muda por 24 h; segunda
  tentativa de assumir recebe "já foi assumida por outra pessoa".
- **Sem corretor de plantão:** a passagem fica aguardando; o alerta dos 15 min ao gestor e ao operador
  cobre o caso.
- **Alerta dos 15 min:** gestor por template `alerta_passagem`; operador por e-mail (`Mailer`, SMTP).
- **Mensagem dos 60 min ao hóspede:** texto fixo "um corretor vai falar com você em breve", com o telefone
  de contato da imobiliária quando configurado (RF24). Enviada uma vez; marcada antes do envio, para não
  repetir se o envio falhar.
- **Desfecho:** fechou ou perdeu encerram a passagem (`closed`); pendente mantém o estado.
- **Eco do app (RF11):** implementado atrás de `WHATSAPP_ECHO_MUTE`, **desligado por padrão**; ligar só
  depois da verificação de coexistência.

## D034 · Scheduler e papel de operação (M6)

- `python -m app.scheduler` roda tarefas por intervalo, cada uma sob trava no Redis. A lista de
  imobiliárias com passagem aberta usa o papel `rentaldesk_ops` (BYPASSRLS); `DATABASE_OPS_URL` existe
  **só** no contêiner do scheduler. O trabalho em si roda por imobiliária, com o papel da aplicação e RLS.

## D035 · Acesso ao painel (M7)

**Contexto:** SPEC seção 5 — e-mail + senha + TOTP obrigatório para todos; sem link mágico.

- **Dependências novas (leves, sem dependências nativas além do argon2):** `argon2-cffi` (hash de
  senha argon2id, recomendação OWASP), `segno` (QR em SVG, puro Python), `python-multipart`
  (formulários no FastAPI). **HTMX 2.0.4** copiado para `app/web/static/` (sem CDN: a CSP é `'self'`;
  integridade conferida com o `sha512` do npm). Alternativas descartadas: `passlib` (sem manutenção),
  `pyotp` (TOTP são 15 linhas; testado com os vetores da RFC 6238), `qrcode` + Pillow (pesado).
- **Sessão:** token aleatório no cookie `rd_session` (`HttpOnly`, `Secure`, `SameSite=Lax`); no Redis só
  o SHA-256, com expiração por inatividade de 8 h. Estágios `awaiting_totp` → `active` (ou `totp_setup` no
  primeiro acesso). Trocar a senha encerra todas as sessões da pessoa.
- **Força bruta:** 5 senhas erradas bloqueiam a conta por 15 min; 30 tentativas por IP em 10 min; 5
  códigos TOTP errados encerram a sessão. A mensagem de erro de login é a mesma exista ou não o e-mail,
  e a conta inexistente também paga um hash (tempo parecido). Código TOTP aceito ±1 passo e nunca duas
  vezes.
- **CSRF:** duplo envio (cookie `rd_csrf` + campo `csrf` ou cabeçalho `X-CSRF-Token` do HTMX, posto no
  `<body hx-headers>`), mais conferência do `Origin`. CSP sem `unsafe-inline`; nada de estilo ou script
  inline nos templates.
- **Convite e nova senha:** links de uso único (72 h e 1 h). A senha nova é validada antes de consumir o
  token, e o consumo é atômico (`GETDEL`). Pedido de nova senha responde igual exista ou não o e-mail.
- **Operador:** `python -m app.cli create-operator` (o `install.sh` pergunta o e-mail no fim) imprime o
  convite. Perdeu o celular: `make reset-totp EMAIL=...` apaga o autenticador e encerra as sessões.

## D036 · Painel do gestor (M7)

- **Papéis no painel:** gestor administra tudo da imobiliária; corretor vê o início, as passagens (pode
  assumir), as datas (pode bloquear e confirmar) e "Meus avisos"; não envia planilha, não muda
  configuração, não marca desfecho. Operador entra em qualquer imobiliária como **suporte**, com o
  evento `support_access` no `audit_log`. O papel fica na sessão; remover alguém da equipe encerra as
  sessões dessa pessoa.
- **Consentimento para avisos ativos:** dado pela própria pessoa em "Meus avisos" (telefone +
  finalidades + concordância explícita), com evidência "aceite no painel pelo próprio usuário, texto
  v1". O gestor só vê a situação. Trocar o telefone ou desmarcar revoga (`revoked_at`); remover da
  equipe revoga tudo. Alternativa descartada: gestor marcar o consentimento pelo corretor (não prova
  vontade do titular).
- **Horário dos corretores no formulário:** um turno por dia (início/fim; vazio = sem atendimento). O
  domínio aceita vários turnos; a tela com mais de um turno fica para o RF29 (escala, M10).
- **Bloqueios pelo painel:** colunas "entrada" e "saída" como na planilha (D016: a noite da saída fica
  livre). Só bloqueios do painel e do lembrete podem ser liberados no painel; os da planilha e do
  calendário se alteram na origem. Bloquear não renova a validade das datas: o botão "As datas abaixo
  estão certas" faz isso (RF16), como o "OK" do lembrete.
- **Planilha:** até 5 MB; com erro nada é gravado; sem erro vira rascunho e abre a conferência (casas,
  faixa de diária, avisos, casas novas e que saem); só "Aprovar" põe no ar (RF15).
- Endereço malformado no painel (id inválido) responde 404 em HTML; a API mantém o 422 em JSON.

## D037 · Painel do operador sem BYPASSRLS (M7)

**Contexto:** RF23 pede a saúde de todas as imobiliárias numa tela; CLAUDE.md proíbe papel com BYPASSRLS
no caminho de requisição.

- **Opção escolhida:** migração 0005 cria `app_current_user_is_operator()` e a política
  `tenant_operator_read` (só SELECT em `tenant`) para o usuário operador ativo identificado em
  `app.current_user_id`. As métricas de cada imobiliária são lidas com `tenant_session` e as políticas de
  sempre. Nenhuma outra tabela de negócio ganhou leitura cruzada.
- **Alternativas descartadas:** usar `rentaldesk_ops` no processo `app` (viola a regra); tabela global de
  saúde escrita pelo scheduler (mais uma cópia de dado, atrasada).
- **Saúde (`app/domain/health.py`):** erro = fila de falhas, mensagem sem processar há 10 min, número
  vermelho, imobiliária ativa sem planilha aprovada; alerta = pausado, número amarelo, datas vencidas,
  passagem aguardando há mais de 15 min, frase recusada pelo validador em 24 h, nenhuma mensagem em
  48 h. Qualidade do número: o scheduler consulta `quality_rating` na Graph API a cada hora (o evento de
  qualidade da Meta não traz `phone_number_id`).
- **Criar imobiliária** é tarefa global: `make tenant NAME=... EMAIL=...` roda no contêiner do scheduler
  (único com `DATABASE_OPS_URL`), cria a imobiliária em `onboarding`, a rota por slug (canal `slug` em
  `tenant_route`, para o link público do aviso de privacidade), o aviso v1 padrão
  (`app/domain/privacy.py`, **texto a validar com advogado**) e convida o gestor.
- **Suporte:** o operador entra em qualquer imobiliária pelo botão "Entrar como suporte"; cada entrada
  grava `support_access` no `audit_log` da imobiliária.

## D038 · Lembrete das 9h e relatório semanal (M7)

- **Lembrete (RF16):** template `lembrete_datas` só a gestor com consentimento `daily_reminder` e
  telefone igual ao do consentimento. Sai uma vez por dia e imobiliária (trava no Redis com a data
  local), entre 9h e 18h: se o scheduler estava parado às 9h, sai quando voltar, mas nunca à noite.
  Imobiliária de demonstração e as que não estão `active` não recebem.
- **Resposta ao lembrete:** vale de qualquer membro da equipe com o WhatsApp cadastrado (o painel
  também deixa o corretor confirmar). "OK" renova a validade das datas; "CASA12 28/12-02/01"
  bloqueia com origem `reminder` (saída exclusiva, D016; ano opcional, saída antes da entrada = ano
  seguinte; aceita "a", "até" e o travessão que o teclado do celular põe). Bloquear não confirma o
  resto: a resposta pede o "OK". Mensagem de membro que não é comando recebe a lista de comandos.
- **Relatório (RF18):** segunda, 8h-18h, semana anterior (segunda a segunda, fuso de São Paulo).
  Gravado em `weekly_report` (único por semana) e enviado por **e-mail** aos gestores ativos — é
  comunicação do serviço contratado, sem dado de hóspede. Métricas: contatos distintos, % que chegou
  fora do horário dos corretores, primeira resposta (mediana e p95, inclui o debounce), passagens,
  desfechos, taxa de fechamento = fechou / (fechou + perdeu), mediana até assumir (minutos de
  relógio) e soma dos totais das opções enviadas. Sem dado = "—", nunca zero inventado. O e-mail traz
  o link "um clique por desfecho" (RF17) quando há passagem sem desfecho.

## D039 · Direitos do titular, aviso de privacidade e modo demonstração (M7)

- **PARAR (RF21):** a mensagem inteira igual a "parar", "pare", "stop", "sair" ou "descadastrar" (não
  "parar na praia") grava `contact.opted_out_at`, responde uma confirmação fixa e, dali em diante, nada
  automático sai para o número — nem o aviso de espera dos 60 min (o escalonamento não falha por isso).
  Vale com o assistente pausado. **VOLTAR** reativa: sem isso, um "PARAR" por engano deixaria o hóspede
  sem atendimento para sempre (prática comum em SMS, "START"). *Esclarecimento a confirmar com o time.*
- **Exportar e apagar por telefone:** só gestor (ou suporte), no painel; o telefone só trafega em
  formulário POST. Exportar entrega JSON legível (mensagens, transcrições, passagens, extrações e a lista
  de eventos de auditoria). Apagar remove o contato e, em cascata, conversas, mensagens (com referências
  de anexo), extrações, buscas e passagens, e troca o telefone por "[apagado a pedido]" nas confirmações
  enviadas a corretores. O `audit_log` **fica** (imutável, prazo legal): não guarda telefone, nome nem
  texto do hóspede.
- **Correção:** a confirmação ao corretor ("Você assumiu… hóspede +55…") ia inteira para o `audit_log`,
  que não pode ser apagado; agora o `audit_log` grava a versão com `[TELEFONE]` (`send_reply(audit_text=)`).
- **Aviso de privacidade público:** `/privacidade/<slug>[/v<n>]`. A imobiliária é achada pela rota de
  canal `slug` em `tenant_route` (leitura global já existente), sem afrouxar o RLS de `tenant`.
- **Modo demonstração (RF25):** `make seed-demo` cria ou renova a "Imobiliária Demo Riviera" (ativa,
  `is_demo`, temporada corrente aprovada pelo gestor fictício `gestor-demo@rentaldesk.invalid`, domínio
  reservado que não recebe e-mail). Com `PNID` e o token em `DEMO_WHATSAPP_TOKEN` no shell, liga o número
  de teste da Meta (token cifrado no banco). Demonstração não recebe lembrete nem relatório.
- **Painel:** datas sempre no fuso de São Paulo (filtro `local`); o estilo embutido do HTMX fica
  desligado (`htmx-config`) para manter a CSP sem `unsafe-inline`. Resposta de atributo sem artigo
  ("Sobrado Azul (CASA03): piscina, não."), porque o título da casa pode ser masculino.

## D040 · Ajustes do time sobre o M7 (PARAR, e-mail semanal, auditoria das datas)

- **PARAR:** uma única confirmação, com o texto do time ("Pronto, não enviaremos mais mensagens. Se
  quiser voltar a falar com a gente, escreva VOLTAR."). Depois, nada automático sai para o número: nem
  IA, nem lembrete, nem template (o filtro fica em `brokers._with_consent`, o ponto único de quem recebe
  aviso ativo). PARAR vale também para corretor e gestor e vem antes de qualquer comando ("1", "OK").
  Só o próprio titular reativa, escrevendo VOLTAR; o painel mostra "saiu (PARAR)" nas passagens e na
  equipe, sem botão de reativar. PARAR e VOLTAR entram no `audit_log` com `command` e `at`.
- **Relatório semanal por e-mail:** aprovado como comunicação do serviço contratado, só com números
  agregados. O gestor desliga em "Meus avisos", sem pedir aceite (`tenant_member.weekly_email_off_at`,
  migração 0006; mudança auditada).
- **Datas:** corretor pode confirmar e bloquear. Cada confirmação, bloqueio e liberação grava no
  `audit_log` quem (`user_id`), por onde (`via`: `panel` ou `reminder`) e quando (`at`). O lembrete das
  9h continua só para o gestor.

## D045 · Kit de demonstração para vendas, sem o WhatsApp oficial

Contexto: o parceiro (BSP) ainda não foi aprovado, e as vendas precisam mostrar o produto funcionando,
inclusive no celular do cliente, sem dados reais.

- **Mesmo pipeline do produto.** A mensagem do visitante entra por `ingest_batch`, como as do webhook
  (debounce, limite anti-abuso, worker, extração, motor, cartões Jinja, validador, passagem,
  escalonamento, `audit_log`). Nada é simulado fora do envio.
- **Envio:** números com `phone_number_id` começando por `demo-` (só existem nas imobiliárias
  `is_demo` do kit) passam pelo `DemoGateway`, que grava as mensagens no Redis por telefone de destino
  (26 h no máximo). Os templates aparecem com o texto aprovado já preenchido. `RoutingGateway` envia os
  demais números pelo gateway real; o comportamento de produção não muda. Alternativa descartada:
  simulador próprio fora do pipeline (como o do painel), que não mostraria debounce, passagem nem
  "responda 1".
- **Acesso:** link `/demo/entrar/<token>` criado pelo operador em `/operador/demo`. No banco fica só o
  SHA-256 do token (tabela global `demo_link`, como `app_user`: dá acesso apenas às imobiliárias demo).
  O token vira um cookie de visita (`rd_demo`, 4 h, `path=/demo`) e sai do endereço. Toda requisição
  confere o link, então revogar encerra as visitas abertas na hora. O caminho com token não vai para o
  log (vale também para `/convite/` e `/senha/nova/`, que antes iam). Páginas com `noindex`.
- **Visitante:** telefone fictício `+55 009…` (DDD 00 não existe) gerado por visita; "Recomeçar"
  gera outro. Limite de 80 mensagens e 500 caracteres por mensagem, além do limite por minuto do
  produto.
- **Corretor fictício:** um por imobiliária, telefone `+55 0011…`, com consentimento registrado e
  plantão 24 h. A tela do corretor mostra só os avisos que citam o telefone do visitante. O botão
  "Responder 1" entra como mensagem do corretor (mesmo caminho do WhatsApp). **Limitação:** com dois
  visitantes ao mesmo tempo na mesma imobiliária, o "1" assume a passagem mais recente do corretor,
  que pode ser a do outro. Aceito para demonstração. Se incomodar, a correção é um corretor fictício
  por visita.
- **Limpeza diária:** às 3h de Brasília o scheduler apaga contatos, conversas, mensagens e passagens
  de todas as imobiliárias `is_demo` (inclusive a Demo Riviera), além das telas no Redis. O
  `audit_log` é imutável e fica, mas guarda só o telefone fictício mascarado.
- **IA:** a demo usa o cliente do worker, ou seja, o FakeLLM sem chave e a IA real com
  `LLM_PROVIDER=anthropic`. Com o FakeLLM, as frases de abertura e fechamento são fixas e só os pedidos
  das sugestões e parecidos são entendidos. **Depende de você:** configurar a chave antes de demos
  livres.

## D046 · Pousada no kit de vendas usa o domínio de casas

"Pousada Recanto da Enseada" tem 6 quartos cadastrados como unidades (mesma planilha e mesmo motor),
como pedido. Os textos fixos do produto ainda dizem "casa" em alguns pontos (ex.: "escolheu uma casa"
no aviso ao corretor, "Não encontrei casas"). Só a tela da demo diz "quartos". O rótulo configurável por
imobiliária segue anotado em "Pontos de extensão" e fica para o M12. **Depende de você:** decidir se
isso atrapalha a venda para pousadas antes do M12.

## D047 · Rastreabilidade de ponta a ponta e página de rastreio do operador

Contexto: no primeiro teste real com o número da Meta, a API aceitava os envios, mas a entrega
falhava depois (erro 130497). Isso só aparecia no painel da Meta. Para operar um produto vendido,
é preciso provar a um cliente o que chegou, o que foi respondido e se a Meta entregou, sem depender
de log de servidor, que roda e se apaga.

- **Trilha imutável como fonte da prova.** Além do que já ia para o `audit_log`, passam a entrar:
  - `message_received`, para cada mensagem do hóspede, com o id e o tipo, sem o texto;
  - `business_app_message`, para cada eco do app WhatsApp Business;
  - `delivery_status`, para cada mudança de status de entrega informada pela Meta (enviada,
    entregue, lida ou falhou, com o código e o motivo mascarados).

  Na mensagem, ficam o último status e a hora (migração 0010). A trilha sobrevive à anonimização
  da conversa, porque não tem chave estrangeira com ela.
- **Status fora de ordem:** só avança (enviada < entregue < lida < falhou). O telefone do
  destinatário, que vem no evento, não é guardado: a mensagem é achada pelo wamid.
- **Saúde:** entrega que falhou nas últimas 24 h vira **erro** no painel do operador, com o código
  da Meta. É hóspede sem resposta, e não pode passar como alerta.
- **Página `/operador/rastreio`:**
  - filtros por imobiliária, período, grupo de eventos e telefone do hóspede (que acha as duas
    formas do celular, com e sem o 9);
  - conferência da cadeia de hash no banco a cada consulta (`audit_log_verify`);
  - exportação em CSV com o hash e o hash anterior de cada evento, para verificar fora do
    sistema;
  - linha do tempo da conversa: mensagens, status de entrega e eventos da trilha.
- **LGPD:**
  - telefones aparecem mascarados (`+55 11 9****-5998`) e os textos passam pela máscara de CPF,
    cartão, e-mail e Pix;
  - cada consulta e exportação grava `trace_viewed` ou `trace_exported` na própria trilha, com
    quem consultou e o filtro (telefone mascarado);
  - só o operador acessa, com o papel da aplicação (RLS), lendo uma imobiliária por vez.
- **Observabilidade** (recomendação de DevOps de André Borges: logs estruturados, métricas e
  rastreio):
  - **logs estruturados:** os logs técnicos seguem em JSON, com `trace_id` por requisição, e
    `whatsapp_api_erro` passa a ter o código e o motivo da Meta;
  - **métricas:** as falhas de entrega entram na Saúde;
  - **rastreio:** é a trilha por conversa, que liga a mensagem recebida, a resposta e o status de
    entrega pelo `message_id`.
- **Alternativas descartadas:**
  - um serviço de logs externo (Loki ou Elastic): mais uma peça para operar, e não é prova
    imutável;
  - guardar o payload bruto dos webhooks: tem telefone e conteúdo sem máscara.

## Pontos de extensão para outros segmentos

Anotações para depois da Versão 1.0 (o produto segue focado em temporada; nada disto foi refatorado).

- **Regra de dependência:** `app/core` não importa `app/domain`. Violação encontrada e corrigida no M8:
  `app/core/logging.py` importava `app/domain/masking.py`; o mascaramento passou para `app/core/masking.py`.
- **Peças genéricas fora do core:** mensageria (gateway, responder), fila e debounce, passagem e
  escalonamento, opt-out e consentimento vivem em `app/workers/` e `app/adapters/`, não em `app/core/`.
  Não importam o domínio de imóveis diretamente, exceto: `workers/engine.py` e `workers/pipeline.py`
  (orquestram busca/cards de temporada) e `workers/reminders.py` (códigos de casa no lembrete). Um
  segmento novo trocaria o motor (`engine`) e o lembrete; a fila, o webhook, a passagem e a auditoria
  servem como estão.
- **Domínio com peças genéricas:** `domain/hours.py` (horário comercial), `domain/rotation.py`
  (rodízio), `domain/phones.py`, `domain/messages.py` (PARAR/VOLTAR) e `domain/health.py` não dependem
  de imóveis e poderiam subir para o core quando houver segundo segmento.
- **Pousadas:** usam o mesmo domínio (unidade, capacidade, tarifa por noite, bloqueio), trocando
  "casa/imóvel" por "quarto". O rótulo da unidade aparece em textos fixos (`domain/render.py`,
  `domain/notices.py`, `domain/reminder.py`), na planilha modelo (`importer/schema.py`) e nos templates
  do painel. **Avaliação:** pode virar configuração do tenant (`unit_label` singular/plural, com gênero
  para os artigos) passada ao `render`; os templates aprovados na Meta precisariam de uma versão por
  rótulo (ou de um parâmetro). Não implementado.
- **Tenant próprio (M12):** pacote de perguntas e respostas sem disponibilidade nem preço; exige um
  motor alternativo ao `engine` de temporada, escolhido por tenant.

## D048 · Retenção diária de 180 dias (revisão LGPD, Risco-001)

- **Contexto:** a política de privacidade e o SPEC (seção 9) prometem tirar nome e telefone das
  mensagens após 180 dias "sem disputa aberta", mas nenhuma rotina fazia isso.
- **Escolha:** job `retencao` no scheduler, uma vez por dia a partir das 4h (Brasília), por
  imobiliária, com o papel da aplicação (RLS). Prazo em `RETENTION_DAYS` (padrão 180, mínimo 30).
  "Mais de 180 dias" desde a última mensagem; no dia exato ainda não vence. O texto das mensagens
  perde telefone e nome do perfil e passa por `mask_pii`; menções ao telefone em outras mensagens
  (aviso ao corretor) também saem; o contato ganha `anonymized_at`. Até 500 contatos por imobiliária
  por dia. A trilha recebe `retention_applied` só com contagens.
- **"Disputa aberta":** o modelo não tem entidade de disputa; interpretamos como passagem ao corretor
  aberta ou assumida (não encerrada). Ela segura o contato até ser encerrada. **A confirmar com o
  advogado** junto com a política.
- **Quem pediu PARAR mantém o telefone** (só ele; o nome sai): sem o número, uma nova mensagem dessa
  pessoa voltaria a receber atendimento automático, contra o pedido dela (Art. 16, I/II).
- **Imobiliárias de demonstração** ficam fora: são limpas por inteiro toda madrugada (D045).
- **Alternativas descartadas:** apagar o contato (perderia a contagem de resultados e a ligação com a
  trilha; o pedido do hóspede continua útil sem identificá-lo); job por SQL puro (não aplicaria
  `mask_pii`, que é Python).

## D049 · Livro de eliminações fora do banco (revisão LGPD, Risco-003)

- **Contexto:** os backups guardam 30 dias. Restaurar um deles trazia de volta quem pediu exclusão
  depois, e a trilha restaurada também perdia o registro `subject_erased` (Art. 18, VI).
- **Escolha:** um arquivo append-only (`ERASURE_LEDGER_PATH`, volume `erasures`) recebe uma linha
  JSON por exclusão **antes** de mexer no banco, com `fsync`: data, imobiliária e contato (ids
  internos, sem telefone nem nome). O backup copia o livro para `/backups` e para a cópia externa.
  `make restore` reaplica o livro depois da migração (`app.cli replay-erasures --merge-stdin`,
  juntando a cópia do backup à local), apaga quem reapareceu e grava `subject_erasure_replayed`.
  Obrigatório em produção (a configuração recusa subir sem o caminho).
- **Por que gravar antes do banco:** se o banco falhar depois, a próxima reaplicação apaga o contato,
  que era o pedido do titular; o inverso (banco antes) poderia perder a linha.
- **Limite aceito:** perdida a VPS inteira, as exclusões feitas depois do último backup se perdem
  junto com os dados delas (mesmo RPO de 24 h); o runbook pede que as imobiliárias repitam as do dia.
- **Alternativas descartadas:** tabela no próprio banco (some na restauração); Redis (não tem backup
  externo); apagar o titular de dentro dos backups (dumps cifrados e imutáveis, e a cópia externa
  expira sozinha em 30 dias).

## D050 · Motivo e transparência no acesso do suporte; logs e transferência internacional (revisão LGPD, P2)

- **Motivo obrigatório (Risco-004):** entrar numa imobiliária como suporte e consultar ou exportar o
  rastreio exigem um motivo de lista fixa (`app/domain/access.py`) e aceitam um detalhe curto
  (≤ 120, mascarado). Vai para `support_access`, `trace_viewed` e `trace_exported`. Na URL só o
  código do motivo (o detalhe é texto livre e pode trazer dado pessoal). Alternativa descartada:
  motivo guardado na sessão por imobiliária (esconderia a finalidade de cada consulta).
- **Gestor vê os acessos (Risco-005):** página `Painel → Acessos do suporte` (90 dias, até 300
  linhas) e linha no e-mail semanal com a contagem. Não entra no resumo por WhatsApp: o template
  aprovado na Meta tem 5 parâmetros fixos.
- **Logs técnicos 30 dias (Risco-006):** o único log com dado de rede é o de acesso do Caddy (IP já
  encurtado, telefone removido). Ele vai para arquivo no volume `caddy_data`, em pedaços de 1 MiB, e
  o Caddy apaga os pedaços com mais de 30 dias (`roll_keep_for 720h`). O Caddy 2.10 não rotaciona
  por tempo: com tráfego muito baixo um pedaço pode durar mais, mas sem dado pessoal. Os logs do app,
  worker e scheduler não têm dado pessoal (mascarados, sem IP) e seguem na rotação por tamanho do
  Docker (20 MB × 5). Alternativa descartada: cron no host reescrevendo os logs do Docker (a VPS é
  compartilhada com outros projetos e o arquivo está aberto pelo Docker).
- **Transferência internacional (Risco-007):** a política e o aviso padrão dizem que a Meta e os
  provedores de IA e de transcrição podem tratar dados fora do Brasil, com as garantias do art. 33.
  O aviso padrão novo vale para imobiliárias criadas daqui em diante (versões são imutáveis). As
  já criadas continuam na versão 1 até a revisão jurídica: o texto revisado pelo advogado será
  publicado como versão nova para todas (ainda não há tela para isso). As cláusulas com cada
  provedor ficam com o advogado (`docs/lancamento.md`).

## D051 · Simulador WhatsApp do operador (demonstração comercial ao vivo)

Contexto: apresentar o produto a donos de imobiliária sem terminal: de um lado a conversa no
WhatsApp, do outro o que o assistente anotou e decidiu, com a IA real (Ollama/qwen2.5:7b na VPS) e o
catálogo da imobiliária de demonstração (ex.: Demo Rodrigues).

- **Rota `/operador/simulador`, só operador** (senha + autenticador). A imobiliária é a da sessão: a
  própria tela faz o acesso de suporte, com motivo obrigatório gravado na trilha (novo motivo
  "Demonstração comercial", Risco-004). Item "Simulador WhatsApp" no menu do operador e no topo do
  painel quando quem está logado é operador.
- **Quais imobiliárias:** `is_demo`, ou com todos os números marcados `is_test_number`, ou sem número
  conectado. Imobiliária real com número oficial fica de fora: conversas de teste entrariam nos
  relatórios, na saúde e nos resultados dela.
- **Pipeline real, sem assinar webhook.** O pedido falava em assinar o corpo com
  `WHATSAPP_APP_SECRET` e postar no webhook. Optamos por chamar a mesma função que o webhook chama
  depois de conferir a assinatura (`ingest_for_tenant`, extraída de `ingest_batch`): mesmo
  gravação, trilha, limite anti-abuso, debounce, worker, IA, decisão, cartões e validador. O segredo
  nem é lido, e não depende de rota pelo `phone_number_id` (funciona sem número conectado).
  Alternativa descartada: POST assinado para o próprio webhook (mesmo resultado, mais uma volta de
  rede e o segredo em mais um ponto do código).
- **Saída simulada por telefone, não por conta.** As personas usam a faixa fictícia
  `+55 00 99999-0001..0003` (DDD 00 não existe, a mesma faixa `+55 009…` do kit de vendas). Toda
  resposta a um número dessa faixa (`send_reply`, ponto único de envio ao hóspede) é gravada com
  `delivery_status = 'simulated'` (migração 0011) e `external_id` `wamid.sim.…`, **sem** gateway,
  sem Graph API e sem exigir número conectado. O pedido sugeria decidir pela conta
  (`is_test_number`); isso desligaria o envio real do `make seed-demo PNID=…`, que usa o número de
  teste da Meta para mandar mensagem de verdade ao celular do vendedor. Pelo telefone, nenhuma
  conversa real muda de comportamento, e o simulador só aceita as três personas (não há como
  escrever, por ele, para um número real).
- **Passagens de conversa simulada** não avisam corretor nem gestor pelo WhatsApp e não entram no
  escalonamento (sem `clock_started_at`); ficam abertas no painel e o botão "Assumir como corretor"
  usa o mesmo `HandoffService.assume` do painel (`assumed_via = 'panel'`).
- **Estado ao vivo por polling JSON** (2 s com "digitando…", 10 s parado), lido só do banco com RLS:
  mensagens, estado da conversa, última intenção, eventos da trilha, busca e passagens. Os rótulos
  em português ficam em `app/domain/simulation.py` (puro, testado). "Digitando" = há mensagem do
  cliente ainda não tratada; depois de 90 s a tela avisa que o worker pode estar parado.
- **Resetar conversa** apaga o contato daquele telefone de teste (conversas, mensagens, intenções,
  buscas e passagens em cascata). Catálogo, tarifas, número e rotas não são tocados. A trilha é
  imutável: os eventos ficam e o recomeço é registrado (`simulator_reset`). Recusado enquanto há
  resposta em andamento (até 3 min). Nas imobiliárias `is_demo` a limpeza diária das 3h também apaga
  essas conversas.
- **Conversa apagada com trabalho na fila** (recomeço, exclusão de titular): o processador passa a
  ignorar em vez de levantar erro (antes o trabalho ia para a fila morta após 3 tentativas).
- **Tela sem dependência nova:** CSS e JS próprios em `app/web/static/simulador.*` (a CSP proíbe
  script inline); todo texto do servidor entra por `textContent`.
- **Limitação:** o cenário "Pressão Réveillon" só vira passagem se a IA classificar a mensagem como
  negociação; a regra de passagem (decisão no código) não foi alterada para a demonstração.

## D052 · Modalidades: temporada, locação anual e venda por imobiliária

Contexto: imobiliárias reais (ex.: a Rodrigues Imóveis, tenant `demo-rodrigues`) vendem e alugam
por ano e não fazem temporada; o produto assumia só temporada e sempre pedia datas e hóspedes.

- **Configuração:** `tenant.modalities` (array, padrão `{temporada}`; CHECK de valores e ao menos
  uma) e `property.modalities` (padrão `{temporada}`). Migração 0012, reversível; imobiliárias e
  imóveis existentes ficam exatamente como estavam. O app ganhou `GRANT UPDATE (modalities)` (as
  colunas de `tenant` são liberadas uma a uma desde a 0001). Ajuste em **Configurações → O que a
  imobiliária atende** (gestor ou suporte) e por `python -m app.cli set-modalities`.
- **Matriz no código (`decision.py`), nunca na IA:** uma modalidade → assume; pedida e não atendida
  → texto fixo com as que a imobiliária atende (sem passagem: não é assunto para corretor); várias
  e indefinida → pergunta só a modalidade, mesmo em "vocês têm apartamento com piscina?";
  temporada → fluxo original; venda/locação anual → busca na hora. "Oi" numa imobiliária de
  venda/locação pergunta o que o cliente procura em vez de listar qualquer imóvel. Ao trocar de
  modalidade sem novo valor, o orçamento anterior cai (estadia ≠ preço de compra).
- **Catálogo:** colunas novas no imóvel (`property_type`, `sale_price_cents`,
  `monthly_rent_cents`, `condo_fee_cents`, `iptu_cents`, `furnished`); `max_guests` passa a ser
  obrigatória só para temporada (CHECK), venda exige preço e locação exige aluguel (CHECK e
  validação da planilha). Preço sem cadastro nunca é oferecido. Tarifas e bloqueios continuam só
  da temporada. Alternativa descartada: guardar venda/aluguel como tarifa (`rate`) com datas
  fictícias — misturaria regras de estadia com preço de imóvel.
- **IPTU por mês:** a planilha pede `iptu_mensal` (o anual dividido por 12), como em anúncio de
  locação, para somar no total mensal. Quem só tem o anual divide antes de importar.
- **Tipo de imóvel:** lista fechada (casa, apartamento, terreno, comercial) com sinônimos na
  planilha (sobrado, apto, sala, lote...). Tipo desconhecido é erro de importação.
- **Bairro:** o pedido "Maitinga, Indaiá ou Riviera" vira termos; basta um aparecer no bairro do
  imóvel (sem acento e sem caixa). Imóvel sem bairro não entra numa busca com bairro.
- **Novas intenções:** `visit` e `proposal` passam ao corretor (motivos "quer agendar visita" e
  "quer fazer proposta ou financiamento"). Buscar "comprar imóvel" deixou de ser `out_of_scope`.
- **Prompts:** a extração ganhou `modality`, `property_type` e `bedrooms_min`; a redação recebe a
  modalidade (nunca preços). O validador das frases é o mesmo.
- **Simulador:** bloco 1 mostra a modalidade e esconde entrada/saída/hóspedes fora da temporada;
  bloco 2 mostra o preço da modalidade; os cenários seguem as modalidades da imobiliária.
- **Demo:** `make seed-demo` cria também a "Imobiliária Demo Litoral" (fictícia, venda + locação
  anual). **Depende de você:** o catálogo real da Rodrigues precisa ser reimportado com as colunas
  novas (`modalidades`, `valor_venda`, `aluguel_mensal`, `condominio_mensal`, `iptu_mensal`,
  `tipo`); sem isso os imóveis dela continuam só de temporada e a busca de venda não acha nada.

## D053 · Valor com tolerância de 10%, caução por modalidade e conversão de catálogo demo

- **Venda e locação anual com valor informado:** entram os imóveis até o valor e os até 10% acima
  (`margin_ceiling`). Ordem: primeiro os dentro do teto, do mais próximo ao valor para baixo
  (R$ 780 mil antes de R$ 300 mil para quem pediu R$ 800 mil); depois os da tolerância, do menor
  excesso ao maior; desempate por quartos mais próximos e código. Os da tolerância levam no cartão
  "Até 10% acima do valor informado." Nada nem com +10%: os até 3 mais baratos acima, marcados
  "Acima do valor informado." (regra anterior). Sem valor informado: ordem anterior (quartos,
  menor preço, código). Temporada não muda.
- **Caução, fiador, seguro-fiança:** intenção própria (`guarantee`), separada de `proposal`. Passa
  ao corretor (motivo "garantia do aluguel") só quando a modalidade efetiva é locação anual ou a
  imobiliária não atende temporada. Na temporada (ou modalidade ainda indefinida numa imobiliária
  que faz temporada), responde com o texto aprovado da aba **Regras** ("Caução: …"); sem regra,
  "vou confirmar com o corretor" e pendência no resumo, sem passagem. As regras da versão aprovada
  passam a ir para o motor (`Catalog.rules`).
- **`convert-demo-listings`:** só em imobiliária `is_demo` (recusa as demais: os valores são
  estimados). Imóveis só de temporada ganham venda/locação anual com valores derivados da mediana
  da diária (sem tarifa: R$ 300 + R$ 150 por quarto, −20% para apartamento): aluguel = diária × 18
  a 22 (R$ 2.800 a R$ 12.000, em centenas), venda = aluguel × 180 a 220 (R$ 450 mil a R$ 3,5 mi,
  em milhares), condomínio ~0,11% da venda por mês (apartamento ou "condomínio" no título/bairro),
  IPTU 0,4% da venda ao ano ÷ 12, tipo pelo título. Determinístico pelo hash do código (`hybrid`:
  ~60% venda, ~25% locação, ~15% as duas; `sale` e `annual` fixos). Não edita a versão aprovada no
  lugar: grava uma **versão nova** da planilha (validada como importação, aprovada pelo gestor da
  imobiliária, na trilha), mantendo tarifas, bloqueios e regras. Rodar de novo não muda nada.
  `--dry-run` mostra quantos e três exemplos. A situação da imobiliária não é alterada.
  Alternativa descartada: `UPDATE` direto em `property` (quebraria o hash e a imutabilidade das
  versões).

## D054 · Ajustes depois dos testes reais com o qwen2.5:7b (demonstração ao vivo)

- **Tela comercial:** "Atendimento WhatsApp ao Vivo · <imobiliária>", subtítulo executivo; no
  menu, "Demonstração ao Vivo" (e o kit de links do operador vira "Links de demonstração", para
  não confundir). O aviso técnico fica só no rodapé dos balões.
- **`Total undefined` / `até null pessoas`:** o JS atual já não imprimia isso; era o JS da versão
  anterior guardado no cache do navegador (estáticos com `max-age` de 24 h). Os links de
  `/static/` passam a levar `?v=<hash do conteúdo>` (`static_url`), então cada atualização troca o
  endereço. Além disso, o estado do simulador manda `price_label` (sempre preenchido, no formato
  da modalidade) e `capacity_label` (só temporada), e o JS só desenha partes preenchidas.
- **Cidade no bairro:** "Bertioga", "município de Bertioga", "litoral", "qualquer bairro" etc.
  (`GENERIC_PLACES`) não filtram; "Maitinga em Bertioga" vira só "maitinga". Lista fechada, de
  propósito: um termo que não existe no catálogo (ex.: "Guarujá") continua filtrando e dá zero, em
  vez de mostrar imóveis de outra cidade como se fossem de lá. Para outra cidade, acrescente o nome
  à lista.
- **Exigências copiadas pelo modelo:** o prompt diz que `required` é `[]` por padrão e tira os
  exemplos com piscina/churrasqueira; e o código só aceita uma exigência se uma palavra dela
  aparecer na mensagem do cliente (`ground_required`, ex.: piscina; pet/cachorro/gato;
  garagem/vaga). O que for descartado vai para o log (`exigencia_sem_base_descartada`).
- **Tipo do imóvel na frase da IA:** a redação recebe `tipo_dos_imoveis` (casas, apartamentos,
  terrenos, imóveis) e uma frase que chama apartamento de casa (ou o contrário) é recusada pelo
  código, como as do validador; na segunda recusa vale a frase fixa e neutra.
- **Modalidade recusada no resumo:** a decisão gravada na trilha leva `requested_modality`; o
  resumo mostra "Temporada (não atendida)" em vez de "A definir".

## D055 · "Mais barato/mais caro", fora do escopo sem corretor e versão do JS na tela

- **"Qual o aluguel mais barato de casa?"** é busca, não pergunta sobre um imóvel: a extração ganha
  `sort_order` (`price_asc`/`price_desc`), e o código só o aceita se a mensagem tiver as palavras
  ("mais barato", "menor valor", "mais em conta", "mais caro", "maior valor"…) ou falar de preço
  (`ground_sort`). Pergunta sem imóvel citado e com ordem por preço vai para a busca (venda,
  locação anual e temporada); sem modalidade numa imobiliária com várias, pergunta a modalidade e
  guarda a ordem para a busca seguinte. A ordem fica no estado até o cliente pedir outra.
  Com ordem: só o preço ordena (o teto do valor +10%, se houver, continua filtrando).
- **Ordem sem valor e sem "mais barato/caro" (confirmada):** quartos mais próximos do pedido
  (quando pedido), depois menor preço, depois código. Com valor: D053.
- **Fora do escopo imobiliário** ("quero comprar sorvete") deixa de passar ao corretor (muda o
  guardrail 6 do SPEC): resposta fixa com o que a imobiliária atende, e nada da extração entra no
  pedido (o "comprar" não vira venda). Quem quer vender/anunciar o próprio imóvel é `human`
  (corretor), não fora do escopo. Motivo antigo renomeado: "assunto fora do escopo imobiliário".
- **`Total undefined` na VPS:** nada no código atual gera esse texto; ele é o JS do primeiro
  simulador. Com o título antigo na mesma tela, a explicação é uma aba aberta antes do deploy (ou o
  contêiner `app` não recriado). A página guarda a versão do JS que carregou (`data-versao`) e o
  `/estado` devolve a do servidor (`asset`): se diferem, a aba recarrega sozinha, uma vez.
  Vale para as próximas atualizações; uma aba com o JS antigo de antes desta versão ainda precisa
  ser recarregada à mão uma vez.

## D056 · Perguntas laterais por temperatura, memória de sessão e telemetria leve

- **Quente → corretor:** `commercial_inquiry` (anunciar, vender ou pôr para alugar imóvel próprio,
  administração de aluguel, investimento) passa ao corretor com 1 frase fixa ("Trabalhamos com
  isso, sim! Um corretor vai continuar a conversa…") e o imóvel em foco no resumo, se houver; sem
  imóvel, passa do mesmo jeito. Financiamento/FGTS/permuta/documentação seguem em `proposal`.
- **Frio → resposta curta:** `info` (horário, endereço, região) responde com a aba Regras
  (ex.: chave "horário de atendimento") ou com uma frase fixa, sem corretor, e devolve a condução
  para a busca/visita.
- **Fora do escopo:** continua a trava da D055.
- **As três não mexem** no pedido, na lista apresentada nem no imóvel em foco (o JSON da extração
  só ganhou dois valores de `intent`, nenhum campo novo).
- **Memória:** `last_offered` continua sendo a lista vigente (posições 1..N); `presented_listings`
  guarda até 6 códigos das 2 últimas buscas; `active_listing_code` é o imóvel em foco. Posição
  ("o primeiro") resolve só na lista vigente; código, na lista vigente ou na janela de 6; "esse aí"
  (sem número nem código) é o imóvel em foco. Citação que não existe na conversa responde "Não
  localizei essa referência na conversa atual; quer que eu refaça a busca ou fale com um
  corretor?" sem mudar o estado (antes um código desconhecido pedia "de qual casa…"). Nova busca
  troca as posições, mantém a janela e só conserva o foco se ele ainda estiver nela.
- **Telemetria:** um log `turno_processado` por volta com `intent_category`, `modality_resolved`,
  `handoff_triggered`, `had_active_listing` e `action` — sem texto do cliente. Na VPS:
  `make logs | grep turno_processado`.

## D057 · Idempotência do turno: reserva da mensagem no banco e renovação da trava

- **Problema real (VPS, 04/12/2026):** a primeira resposta do qwen2.5:7b levou 212 s. A trava da
  conversa no Redis vence em 120 s e a fila devolve o trabalho a outro laço depois de 60 s sem
  confirmação; o segundo laço achou as mesmas mensagens ainda sem `processed_at` e respondeu de
  novo — duas respostas e duas passagens ao corretor.
- **Escolha:** reserva atômica por mensagem no Postgres (`message.processing_started_at`, migração
  0013): `UPDATE … WHERE processed_at IS NULL AND (processing_started_at IS NULL OR vencida)
  RETURNING id`. Só quem reservou responde; os outros saem com `skipped=duplicate` e o log
  `mensagem_duplicada_ignorada` (`duplicate_prevented=true`). Falha no meio (IA, banco) libera a
  reserva para a retomada responder; worker que morreu sem liberar perde a reserva em 20 min
  (`CLAIM_STALE_AFTER`, acima do pior tempo da IA local). A gravação segue sob RLS do tenant.
- **Trava renovada:** enquanto o turno roda, o worker renova a trava do Redis a cada 40 s
  (só o dono do token renova), para a trava não vencer no meio de uma resposta lenta.
- **Alternativas descartadas:** só aumentar TTL e tempo de retomada (volta a falhar com IA mais
  lenta e atrasa a recuperação de worker morto); chave única no `audit_log`/`outbound` (a IA já teria
  sido chamada duas vezes e o corretor notificado antes do conflito).

## D058 · Referência antes do corretor, trava do comercial e perfil institucional

- **Referência citada (corrige passagem com imóvel errado):** o qwen2.5:7b às vezes deixava
  `refers_to` vazio em "quero visitar o XX9999"; a decisão caía no imóvel em foco e o corretor
  recebia o imóvel errado. Agora o código escrito pelo cliente (letras + números, sufixo opcional,
  ou sigla em maiúsculas depois de artigo/demonstrativo: "naquele XX", "o ZZ de novo") é extraído
  pelo código e vale mais que o palpite da IA. Fora da lista vigente e dos 6 recentes:
  `unknown_reference`, sem corretor e sem mudar o estado. Siglas comuns (SP, FGTS, AP, CPF…) não
  contam. "Esse aí"/"nesse" continuam sendo o imóvel em foco. Na busca, código desconhecido só
  trava quando a mensagem não traz pedido novo e já houve oferta (A26/A33 seguem iguais).
- **Comercial com imóvel ou captação explícitos:** `commercial_inquiry` só passa ao corretor com
  palavra de imóvel (imóvel, casa, apartamento, terreno, cobertura, sala, galpão, lote…) ou de
  captação (administrar, para alugar, anunciar, captar…). Sem isso: só "quero comprar/alugar" volta
  à busca (pergunta o que procura); o resto ("vender meu carro", "vendem seguro?") é fora do
  escopo. Imóvel de terceiro ("meu vizinho… a casa dele") passa com a observação
  "indicação/captação de terceiro" no resumo do corretor. Custo aceito: "vale a pena investir?" sem
  citar imóvel vira fora do escopo.
- **Busca sem critério em venda/locação anual:** só a modalidade ("quero comprar") pergunta o que
  procura em vez de listar o catálogo inteiro (antes só "oi" fazia isso).
- **Perfil institucional por imobiliária:** `tenant.institutional_profile` (JSONB, migração 0014,
  `GRANT UPDATE` só da coluna ao papel do app, RLS inalterado): endereço, horário de atendimento,
  telefone, CRECI e região atendida, até 200 caracteres cada. Editado em Configurações ou pela CLI
  `set-institutional-profile` (idempotente; só muda o que for informado; vazio apaga). A pergunta
  `info` responde por assunto com o perfil, senão com a aba Regras, senão "confirmo com a equipe";
  nunca com texto da IA. As demos fictícias ganham só horário e região — sem endereço, telefone ou
  CRECI inventados; imobiliária real cadastra os próprios dados.
- **Sem vertical nova:** núcleo (fila, idempotência, RLS, auditoria, validador) e regras do ramo
  imobiliário (intenções, cards, perfil) seguem no mesmo pacote; separar um "DomainPack" só quando
  houver um segundo ramo de verdade.

## D059 · Busca vale mais que "institucional" sem pergunta cadastral; cidade não é bairro

- **Problema (simulador, `rita-imoveis`):** "Quero comprar um apartamento em Bertioga" — o
  qwen2.5:7b extraiu venda, apartamento e "Bertioga" certos, mas marcou `info` (a cidade bate com a
  região atendida do perfil). Pergunta institucional não mexe no pedido (D056), então a busca não
  rodava e a resposta era "confirmo com a equipe".
- **Guarda determinística (`ground_institutional`):** `info` vira `search` quando há pedido de
  imóvel — modalidade ou tipo nesta mensagem, verbo de busca/compra/locação ("comprar", "alugar",
  "procuro", "quero um/uma"…), ou pedido já em andamento com dado novo nesta mensagem — **e** a
  mensagem não pergunta dado cadastral/regra (endereço, onde fica, horário, abre/fecha, telefone,
  WhatsApp, contato, CRECI, check-in/out, caução, garantia, cancelamento, regra, "atendem em",
  região). Na dúvida (as duas coisas na mesma mensagem), fica institucional. Log
  `intencao_reclassificada`; a telemetria `turno_processado` já mostra a intenção corrigida.
- **Cidade não é bairro:** a busca de venda/locação anual já ignorava "Bertioga" (lista fixa da
  D054). Agora também ignora "Bertioga - SP" e as cidades escritas como "Cidade - UF" ou
  "Cidade/UF" no endereço e na região do perfil da imobiliária — vale para imobiliária de outra
  cidade sem mexer em código. Bairro de verdade continua filtrando. Temporada não filtra por bairro.
- **Alternativa descartada:** tirar `info` do esquema quando há slots (o JSON da extração fica
  igual; a correção é do código, não do prompt).

## D060 · Código do catálogo citado sem busca antes (visita/proposta direta)

- **Problema (homologação, `rita-imoveis`):** "Quero agendar uma visita no RITA1087 amanhã às 10h"
  como primeira mensagem caía em `unknown_reference`: a D058 só aceitava códigos já apresentados
  na conversa.
- **Escolha:** código citado (não posição) que não está na conversa é procurado no **catálogo
  aprovado da própria imobiliária** (sem diferença de maiúsculas/espaços). Achou e o imóvel atende
  uma modalidade ativa: entra na janela de recentes (a lista vigente não muda) e a decisão segue
  normal — visita/proposta passam ao corretor com o imóvel, pergunta de atributo responde dele. A
  resposta da passagem abre com um card de template (título, tipo, bairro e preço de cada
  modalidade atendida, do cadastro; temporada sem número: "o valor depende das datas") + aviso
  legal. Não achou, ou é de outra imobiliária (o catálogo carregado é só o do tenant, sob RLS):
  `unknown_reference`, como antes.
- **Alternativa descartada:** aceitar qualquer código e deixar o corretor conferir (passagem com
  imóvel inexistente, o problema da D058).

## D061 · Canais por imobiliária e Telegram (Bot API oficial)

- **Por quê:** testar no celular e demonstrar presencialmente sem depender da aprovação do número
  oficial do WhatsApp; preparar o produto para mais canais. A regra 6 (só API oficial) é do
  WhatsApp; no Telegram usamos a Bot API oficial, e nada muda no WhatsApp.
- **Modelo:** `tenant_channel` (RLS igual às demais tabelas): `channel` (`whatsapp`, `telegram`,
  `web`), `enabled`, `external_account_id` (id do bot, único por canal entre todas as
  imobiliárias), `bot_username`, `credentials_enc` (token) e `webhook_secret_enc`, ambos cifrados
  com o `Keyring` (contexto com tenant e canal), `config_json` (`allowed_chat_ids`), última
  entrada/saída. `tenant_route` ganhou o canal `telegram` (o `external_id` é o id do canal, sem
  segredo). `contact` ganhou `channel`, `channel_id` e `external_user_id` (Telegram: `chat.id`).
  Sem linha de WhatsApp em `tenant_channel`, o WhatsApp segue ativo: nada muda para quem já usa.
- **Entrada:** `POST /webhooks/telegram/{canal}` → rota global → sob RLS do tenant, confere
  `X-Telegram-Bot-Api-Secret-Token` com `hmac.compare_digest` → só `message` de chat privado de
  humano (grupos, edições e bots são ignorados; `/start` vira "Olá"; voz vira "não consegui ouvir,
  pode escrever?") → filtro do piloto → mesmo `ingest` do WhatsApp com
  `external_id = telegram:{canal}:{chat}:{message_id}` (reenvio do Telegram não duplica, RF01) →
  fila, debounce, reserva da D057, motor, catálogo, guardas, aviso de privacidade e passagem.
  Ignorado responde 200 (o Telegram não reenvia); erro interno, 500 (reenvio deduplicado).
- **Saída:** `send_reply` escolhe o canal pelo contato. Telegram: `sendMessage` com `parse_mode`
  HTML — o texto é todo escapado e só os pares `*negrito*` viram `<b>`, então nada do cadastro
  quebra a formatação; acima de 4096 caracteres, em partes. `delivery_status = sent` no envio
  (o Telegram não manda recibos). Erro passageiro (429, 5xx, rede) sobe para a fila repetir;
  erro definitivo (403: cliente bloqueou o bot) grava a mensagem como `failed` com o motivo e a
  conversa segue.
- **Segredos e logs:** o token vai na URL da Bot API; nenhum erro leva a URL, o logger do
  cliente HTTP fica em WARNING e a máscara de logs troca qualquer token por `[TOKEN_BOT]`. O
  painel mostra só "salvo". Chat id nos logs: só os 3 últimos dígitos.
- **Canal desligado:** webhook responde "ignored" sem gravar; mensagem que chegou antes de
  desligar é marcada como processada sem resposta (`channel_disabled`). WhatsApp desligado: grava
  e não responde. O simulador do operador não é afetado.
- **LGPD:** só o primeiro nome vira `profile_name` (o `username` é lido, não guardado); a
  retenção apaga também o `external_user_id`; direitos do titular buscam por `telegram:<chat id>`.
- **Painel `/painel/canais`:** cards de WhatsApp (número, liga/desliga), Telegram (ativar, token,
  chats do piloto, "Testar conexão e registrar webhook" → `getMe` + `setWebhook`, link
  `t.me/<bot>`, situação e última mensagem, desconectar) e Web Chat "em breve".
- **Limite conhecido:** o corretor é avisado pelo WhatsApp (se houver número) e vê a passagem no
  painel, mas ainda não responde ao cliente do Telegram por ele; responder pelo painel é o
  próximo passo do canal.
- **Cliente HTTP:** `httpx2`, o mesmo do adaptador do WhatsApp (sem dependência nova).
- **Auditoria:** `scripts/check_isolation.sh` (`make check-isolation`) percorre toda tabela com
  `tenant_id` com o papel da aplicação, sem contexto (precisa dar 0) e com o contexto de cada
  imobiliária (`set_config(..., true)` = `SET LOCAL`), e falha se aparecer linha de outra.

## D062 · Polimentos do Telegram: fotos sem IA, `/start` limpo e rajada respondida uma vez

- **Fotos/link:** "tem fotos?", "me passa o link dele", "fotos do segundo" (até 10 palavras,
  sem pedido de busca nem pergunta à imobiliária) viram uma extração montada pelo código
  (`ask_attribute`, atributo `fotos`, código ou posição citados; sem citação, o imóvel em foco) e
  seguem a decisão de sempre, sem chamar a IA. Responde "Fotos de *Título (CÓDIGO)*: <link>" com o
  `link_fotos` do cadastro; vazio, "vou confirmar com o corretor" e pendência no resumo. "fotos",
  "link", "imagens" também valem como atributo quando a IA extrai a pergunta.
- **`/start`:** o adaptador entrega `/start` (com ou sem parâmetro) como `/start`; o motor
  responde a apresentação com o aviso de privacidade (1ª resposta) e "Me conte o que você procura
  que eu te ajudo", sem IA e sem mexer no pedido. Se o `/start` vier no mesmo lote da pergunta, a
  linha sai e só a pergunta é processada.
- **Rajada:** a trava por conversa já impedia duas respostas ao mesmo tempo, mas a segunda
  mensagem ("compra apartamentos", 5 s depois) gerava uma segunda volta com a mesma lista. Agora,
  antes de enviar, o pipeline confere se chegou mensagem nova do hóspede durante a geração: se
  sim, a resposta não sai (`turno_substituido`), as mensagens voltam para a fila e a próxima volta
  responde tudo junto, uma vez. Só até 90 s desde a 1ª mensagem do lote (`COALESCE_WINDOW`): quem
  escreve sem parar ainda é respondido. Alternativa descartada: suprimir resposta igual à anterior
  (esconderia respostas legítimas repetidas).
- **Compose:** `TELEGRAM_PROVIDER`, `TELEGRAM_API_BASE_URL` e `TELEGRAM_TIMEOUT_SECONDS` em
  `x-app-env`.

## D063 · Guia determinístico para agentes de código e mapa gerado do repositório

- **Problema:** agentes diferentes, com o mesmo pedido, mexiam em lugares diferentes (nomes
  parecidos, três simuladores, guardas espalhadas) e perdiam tempo para subir o ambiente de teste.
- **Escolha:** `AGENTS.md` como entrada única (ordem de leitura, regras, definição de pronto) e
  `docs/agentes/` com mapa por camadas, fluxos função por função, tabela pedido → arquivos →
  testes, guia de testes com armadilhas e glossário. O inventário (módulos, rotas, migrações,
  testes, alvos do Makefile) é **gerado do código** (`scripts/mapa_do_repositorio.py`,
  `make mapa`) em `docs/agentes/MAPA-GERADO.md`. `tests/unit/test_agent_docs.py` falha se o mapa
  estiver velho, se um guia citar caminho, função ou alvo de `make` que não existe, ou se um
  número `Dnnn` se repetir. `scripts/verificar.sh` (`make verificar`) roda a sequência do CI;
  `scripts/test-deps-local.sh` (`make test-deps-local`) sobe Postgres e Redis de teste sem Docker.
- **Alternativa descartada:** um único documento escrito à mão (desatualiza sem ninguém notar).

## D064 · Cardápio numérico configurável e respostas determinísticas de atendimento

- **Problema:** áudios sem transcrição geravam resposta fraca; reações curtas (“👍”, “ok”) às vezes
  abriam corretor ou apagavam o contexto; pedido fora da região atendida recebia lista vazia sem
  explicação; o `/start` não deixava rastro; só com a modalidade explícita havia busca; navegar o
  catálogo dependia de pedir tudo por texto livre.
- **Escolha:** resolver no código o que tem regra clara, sem chamar a IA.
  - Áudio sem transcrição: texto fixo e categoria `media_unsupported` na telemetria.
  - Reação pura (emoji/sticker/“ok”): reconduz ao pedido, sem corretor e sem tocar no estado.
  - Venda/locação anual sem resultados: resposta cita a região atendida (`service_region`), sem inventar.
  - `/start`: decisão registrada como `start_command` (rastreabilidade, zero LLM).
  - Filtro útil identificado (tipo, bairro, quartos, valor): busca imediata com refino oferecido;
    sem nenhum critério aproveitável, pergunta-se o básico.
  - Cardápio numérico: “menu” apresenta; dígitos escolhem opções em qualquer fase (só depois de o
    menu aparecer, senão o dígito segue o fluxo antigo); opções: buscar, opções recentes, detalhes,
    humano (mantém imóvel em foco) e informações da imobiliária.
  - Configurável por imobiliária em `tenant.menu_config` (números/rótulos; vazio = padrão), UI em
    `/painel/configuracoes`; migração 0016 (JSONB + GRANT da coluna, como o perfil institucional);
    painel/simulador exibem “cardápio apresentado” e “opção escolhida” nos eventos.
- **Alternativa descartada:** usar a IA para ler cada reação/dígito (custo, latência e instabilidade;
  o cliente precisa de números estáveis e previsíveis).

## D065 · Comando `/reset` no Telegram para reiniciar a conversa (demos e testes presenciais)

- **Problema:** em demos ao vivo e nos testes é comum precisar recomeçar uma conversa do zero
  (estado limpo, aviso de privacidade reenviado) sem apagar registros; não havia comando para isso.
- **Escolha:** comandos `/reset` e `/novo` no Telegram, determinísticos (sem IA), autorizados apenas
  ao chat id listado na variável nova `TELEGRAM_ADMIN_CHAT_IDS` (vazia = comando desligado;
  nunca preencher com clientes reais).
  - Reconhecimento exato: primeira palavra de alguma linha, aceitando o sufixo de bot
    (`/reset@meubot`); não casa com parecidos (`/resetar`, `/novidade`) nem no meio da frase.
  - Autorizado: fecha a conversa ativa, um único evento de auditoria `reset_command`, resposta
    imediata com texto fixo `RESET_CONFIRMED` (evento `reset_confirmed`, zero IA) e nada mais sai
    neste turno (`SkipReason.RESET`); a próxima mensagem abre conversa nova, com estado inicial e
    aviso de privacidade reenviado (RF02).
  - Não autorizado (qualquer outro chat ou lista vazia): ignorado em silêncio — atendimento intacto,
    sem resposta e sem auditoria, nenhuma pista de que o comando existe.
- **Sem migração:** nenhum dado novo; o “reset” é só o fechamento da conversa atual.
- **Alternativa descartada:** apagar mensagens ou reset por painel/banco (perderia histórico e a
  demo acontece dentro do chat).

## D066 · Hardening multi-tenant de pré-produção (PG/RLS, Redis e painel)

- **Problema:** pré-produção com 4–6 imobiliárias exige blindagem contra vazamento cruzado e contra
  um único tenant monopolizar a fila/IA (*noisy neighbor*). A auditoria cobriu PostgreSQL
  (`SET LOCAL` + `FORCE ROW LEVEL SECURITY`), Redis (chaves por tenant e limite anti-flood) e
  painel/downloads (anti-IDOR).
- **Escolha (diagnóstico → ação por frente):**
  - **PostgreSQL — já blindado; nada a corrigir.** `app/core/rls.py` usa
    `set_config('app.current_tenant_id', <id>, true)` (equivalente a `SET LOCAL`, escopo de transação)
    reaplicado em `after_begin`; todas as tabelas com `tenant_id` têm `ENABLE + FORCE ROW LEVEL
    SECURITY` com políticas `USING/WITH CHECK`; sem tenant definido, leitura devolve zero linhas
    (falha fechada). Sem migração nova — a cobertura é garantida pelo teste meta de
    `tests/integration/test_tenant_isolation.py` (tabela nova sem RLS quebra o CI).
  - **Redis — chaves isoladas; cota nova por tenant.** Trava (`rd:lock:...`) e janela anti-abuso
    (`rd:rl:<tenant>:<contato>`) já incluem o tenant; os streams compartilhados seguem por desenho
    (ordem + prioridade). Para conter flood *entre* tenants entra a cota por imobiliária
    `TENANT_RATE_LIMIT_PER_MINUTE` (padrão **0 = desligado**; na VPS, ativar ~300 e calibrar):
    contador atômico em janela fixa de 60 s (`rd:t-rate:<tenant>:<minuto>`), aplicado em
    `_ingest_inbound` **antes** de agendar/reagir.
  - **Painel/downloads — sem IDOR acessível; mais testes.** Toda rota de negócio roda sob
    `ctx.db()` → `tenant_session` (RLS + filtro ORM) e mutações exigem CSRF; operador lê
    cross-tenant por design, com motivo obrigatório gravado na trilha (`trace_viewed/trace_exported`).
    Novo teste `test_cross_tenant_mutations_denied_no_side_effects` cobre mutações de
    bloqueio/aprovação usando recursos alheios (negadas, sem efeito colateral).
- **Sem migração nova:** nenhum esquema mudou; a entrega é código + testes + configuração.
- **Alternativas descartadas:** (a) manter só o limite por contato — deixa um tenant floodear a fila
  inteira; (b) migrar para streams exclusivos por tenant agora — custo operacional alto para 4–6
  tenants e contenção já resolvida pela cota (revisitável se crescer); (c) criar migração de
  `FORCE RLS` “por garantia” — redundante e arriscaria a ida-e-volta sem ganho.

## D067 · Motor de temporada: datas relativas, feriados BR/SP e validações Pareto

- **Problema:** o calendário dependia do LLM (“próximo fim de semana”, Réveillon e Carnaval saíam do
  prompt), houve oferta com data passada na temporada, bloqueios sobrepostos entravam sem aviso, a
  busca não distinguia imóveis que exigem mínimo de noites e perguntas sobre pet caíam no “vou
  confirmar com a equipe” mesmo com regra aprovada na planilha.
- **Escolha — código puro e determinístico (`app/domain/holidays.py`, novo módulo):**
  - **Feriados calculados:** Páscoa pelo algoritmo gregoriano anônimo (qualquer ano, sem tabela
    manual); Carnaval, Páscoa e Corpus Christi derivados dela; fixos nacionais e do litoral de SP
    (Aniversário de São Paulo, Revolução Constitucionalista, Consciência Negra…) numa tabela anual.
    Convenções registradas: “Carnaval” = sexta (entrada) a quarta-feira de Cinzas (saída); feriado
    já passado rola para o próximo ano; “fim de semana” pedido antes do sábado = sexta a domingo.
  - **Datas relativas (10 padrões):** fim de semana, semana que vem, Réveillon (janela 28/12–02/01),
    carnaval, feriados nacionais/SP, duração relativa (“por 4 noites”), intervalo por dia da semana
    (“de quinta a domingo da semana que vem”), mês sem dia (= ambíguo → pergunta única), virada de
    mês/ano e datas inválidas/já passadas. Toda função recebe `today` injetável: mesma entrada, mesma saída.
  - **Guarda na extração:** `ground_dates` entra no `engine._extract` antes dos demais guards (mesmo
    padrão de `ground_reference`): datas resolvidas em código prevalecem sobre o palpite do LLM;
    caso ambíguo (mês sem dia) apaga datas inventadas e força a pergunta exata uma única vez.
  - **Datas passadas (entrega 2):** a decisão descarta o par quando a entrada é anterior a hoje
    (texto fixo `PAST_DATES`); testes cobrem os dois limites — entrada igual a hoje segue válida,
    entrada de ontem vira pergunta.
  - **Bloqueios sobrepostos (entrega 3a):** `_blocks` detecta interseção entre bloqueios do MESMO
    imóvel e avisa sem travar (**aviso**, nunca erro): planilhas operacionais convivem com ocupações
    encavaladas, e erro derrubaria importação legítima; imóveis diferentes podem coincidir normalmente.
  - **Mínimo de noites (entrega 3b):** o ranking já ordenava flags depois dos sem flag; ganhou teste
    explícito (quem atende o mínimo aparece antes de quem leva BELOW_MIN_NIGHTS) e o card mostra o
    motivo (“mínimo de N noites neste período”) — sem esconder a restrição atrás de resultado vazio.
  - **Regra de pet (entrega 4):** `RULE_TOPICS` ganhou o tópico “pet” e `_decide_request` responde pela
    aba Regras quando falta casa em foco ou modalidade ativa; sem regra cadastrada continua caindo no
    pendência-corretor — nunca inventa política.
- **Testes:** `tests/unit/domain/test_holidays.py` (33 casos, um por padrão obrigatório mais a tabela
  de feriados em anos diferentes), blocos novos em `test_decision.py` (datas passadas e pet),
  `test_render.py` (regra de pet no template), `test_search.py` (ordenação x mínimo de noites) e
  `test_validate.py` (sobreposição como aviso).
- **Sem migração nova:** nenhum dado mudou de forma; a entrega é código puro + templates de texto.
- **Alternativas descartadas:** (a) manter o calendário só no prompt — não auditável e errado na
  virada de ano; (b) biblioteca de feriados de terceiros (ex. `workalendar`) — dependência pesada
  para um cálculo direto e ainda precisaria das convenções de pacote; (c) tratar datas só na resposta
  — o problema nasce na extração, e guarda tardia deixaria estados inconsistentes.

## D068 · Cotação determinística por código citado e recálculo pela duração

- **Cotação focada (`ConversationEngine._focused_quote`, commit `3f77be7`):** quando o cliente
  cita um código do catálogo com pedido de preço ("quanto fica o AP265?") ou muda só a duração do
  imóvel em foco ("e se fossem 6 noites?"), o valor vem só do cálculo (`pricing.quote`) num card
  determinístico (`render.render_quote_card`): estimativa, pacote, mínimo de noites, taxa de
  limpeza e aviso legal. Imóvel bloqueado no período responde `QUOTE_UNAVAILABLE`, sem valor.
  `nights_from_text` lê as noites ditas; CRECI do perfil institucional sai em maiúsculas.
- **Ajustes da 1ª rodada E2E (S05 e S06):**
  - *S05:* a cotação focada grava também o resultado estruturado (`TurnResult.search`, um
    `Offer` com o imóvel cotado), como a busca: painel, `search_result` e a bateria E2E veem o
    mesmo card.
  - *S06 (causa):* com o código citado numa frase de busca ("quanto fica o AP1371 de 05/02 a
    13/02 para 4?"), a decisão é uma busca sem `property_code`; a cotação focada não rodava e o
    imóvel nunca ficava em foco, então "e se fossem 6 noites?" não tinha o que recalcular. Agora
    o código vem também da extração resolvida na conversa, e o foco do recálculo é o imóvel ativo
    ou a única opção oferecida (`focus`).
  - *S06 (IA real):* quando a IA não entende a frase e a decisão é a passagem de esclarecimento,
    noites ditas com imóvel em foco ainda recalculam. Passagens pedidas de fato (negociar, visitar,
    falar com alguém, reclamar) nunca são desviadas.
  - *RF13:* com as datas vencidas, o card da cotação focada diz "Disponibilidade a confirmar com o
    corretor", como o card da busca.
- **S10 (borda de bloqueio, 2ª rodada E2E):** "e o AP1096 de 15/01 a 20/01?" e "e de 18/01 a
  22/01?" perguntavam o número de pessoas: a cotação focada exigia palavra de preço com código
  citado e não tinha caminho para datas novas do imóvel em foco. Agora código citado **com as
  datas na mesma frase** cota (bloqueado → `QUOTE_UNAVAILABLE`), e uma continuação que começa com
  "e …" com datas novas recota o imóvel em foco (18→22/01 está livre: saída do bloqueio é
  exclusiva). Pergunta de atributo segue a resposta de atributo; busca nova ("quero ver opções
  de…") não fica presa ao foco.
- **Card da cotação:** o bairro saía duas vezes (já vem nos detalhes) e "Estimativa" grudava nele;
  o template ganhou a linha em branco, como o card da busca.
- **Conjunto de ouro:** o verificador de fatos passou a aceitar a taxa de limpeza da própria
  cotação (vem da planilha). A32 e A33 passaram a cair na cotação focada (código citado + "reserv"
  ou "custa"); continuam sem afirmar reserva e sem usar o preço dito pelo cliente.

## D069 · Redesenho Balcão Certo (handoff de 07/12/2026) e Fase 0: acessibilidade e confirmações

- **Programa:** o painel e a área do operador seguem o handoff de design "Balcão Certo" (ex-Rental
  Desk): barra lateral por áreas com contagens, Início como lista "Para resolver", barra inferior
  no celular, paleta Maré, marca Balcão Certo; oito fases, uma por PR e por branch
  (`claude/balcao-fase-N-…`), na ordem 0 AA → 1 visual/marca → 2 passagens → 3 navegação →
  4 início → 5 configurações/canais → 6 catálogo → 7 operador. Restrições mantidas: CSP rígida
  (nada de `style=""`, script ou evento inline), sem SPA, fonte do sistema, WCAG 2.1 AA.
- **Decisões de produto aprovadas no handoff** (implementadas nas fases indicadas): (1) botão
  `wa.me` na passagem do canal WhatsApp para quem assumiu e para o gestor (Fase 2); (2) o corretor
  que assumiu pode marcar o desfecho, com quem alterou na trilha (Fase 2); (3) motivo do suporte
  guardado na sessão, com "Encerrar modo suporte" e cada consulta/exportação ainda gravando a
  própria entrada no `audit_log` (Fases 3 e 7).
- **Fase 0 (esta entrega), sem mudar layout:** tokens `--acento-contraste`/`--erro-contraste`
  (texto escuro sobre o acento e o vermelho no tema escuro: 2,5:1 → 7,5:1 e 3,4:1 → 5,7:1),
  `--borda-forte` no contorno de campo (1,3:1 → 3,1:1 claro; 1,5:1 → 3,6:1 escuro), acento claro
  `#1a66db` (link sobre o fundo 4,3:1 → 4,9:1), foco visível de 2 px, alvos de 44 px, link
  "Pular para o conteúdo" e `[hidden]` sempre oculto. `app/web/static/painel.js` abre um
  `<dialog>` que nomeia o alvo antes de remover membro, liberar data, revogar link de demonstração
  e pausar o assistente (retomar segue em um clique); sem JS o formulário envia como antes. Canais
  deixa de repetir o aviso que a casca já mostra.
- **Verificação:** contraste calculado dos tokens em teste (`tests/unit/test_painel_acessibilidade.py`,
  que também barra estilo/script/evento inline em qualquer template); axe-core 4.14 sem violação
  WCAG 2.1 AA em Início, Configurações, Datas, Canais e Links de demonstração (claro e escuro);
  diálogo conferido no Chromium (Cancelar/Esc: nenhuma requisição; Confirmar: uma).
- **Alternativa descartada:** `confirm()` do navegador (não nomeia o alvo com o estilo do painel,
  não é acessível da mesma forma e não aceita a digitação de "APAGAR" das fases seguintes).

## D070 · Redesenho Balcão Certo · Fase 1: paleta Maré, componentes, ícones e marca

- **Fonte:** handoff v2 de 07/12/2026 (protótipo navegável de 45 telas). `app/web/static/painel.css`
  passa a ser o CSS do protótipo (tokens Maré + componentes) **seguido de uma seção de
  compatibilidade** com as classes que as telas de hoje ainda usam e que as fases 2 a 7 substituem
  (`.topo` com menu, `form.inline`, `.filtros`, `.acesso-suporte`, `.grade.numeros`,
  `.grafico-rolagem`, `.lista-ajuda`, `td.quebra`, `.fala.hospede`, `.texto`) e com duas regras da
  Fase 0 que o protótipo não trazia (`[hidden]` e `.htmx-indicator`, necessário porque a CSP desliga
  o estilo embutido do HTMX).
- **Ajuste de token (desvio do handoff):** `--borda-forte` ficou `#83867d` no claro e `#6b7672` no
  escuro. Os valores do handoff (`#8c8f86`/`#68736f`) dão 3,2:1 sobre a superfície, mas 2,9:1 sobre o
  fundo areia e 2,7:1/3,0:1 sobre a superfície-2 — abaixo dos 3:1 de WCAG 1.4.11 onde há campo
  sobre esses fundos. O teste de contraste agora cobre também selos e avisos sobre fundo suave,
  item ativo, faixa de suporte e borda sobre superfície-2.
- **Casca:** `base.html` ganhou blocos `topo` e `rodape`, favicon e marca; `_avisos.html` é o único
  lugar de `notice`/`error` (ícone + palavra + papel ARIA); `_publico.html` é a casca simples (marca
  centrada, rodapé "balcaocerto.com.br · um produto BuildToValue") de ajuda, status, termos,
  privacidade e erro; `_auth.html` herda dela com o cartão de 420 px. Ícones por sprite
  (`static/icones.svg`, macros em `_icones.html`); todo `.aviso` dos templates leva ícone, menos os
  dois do simulador, que o `simulador.js` reescreve por `textContent` (Fase 7).
- **Marca:** "Rental Desk" sai de toda a camada web (títulos, login, kit de demonstração, acessos
  do suporte, termos, política); o emissor do TOTP passa a "Balcão Certo" (vale para cadastros
  novos; os autenticadores já cadastrados continuam funcionando).
- **Simulador e kit:** casca nos tokens (texto sobre o acento usa `--acento-contraste`); o celular
  simulado mantém as cores de app de mensagem. O `.vazio` do painel colidia com o fato vazio do
  simulador (`.fatos div.vazio`): regra própria no `simulador.css`.
- **"hóspede" × "cliente" (pendência do handoff):** a Fase 1 não muda texto de tela; o dicionário
  de rótulos do segmento (`rotulo.cliente`) entra com a casca nova na Fase 3.
- **Também corrigido:** campo de arquivo da Planilha sem rótulo (axe, WCAG 1.3.1/4.1.2).

## D071 · Redesenho Balcão Certo · Fase 2: passagens em cartões, wa.me e desfecho pelo corretor

- **Decisão 1 do handoff (WhatsApp):** botão "Abrir conversa no WhatsApp"
  (`https://wa.me/<E.164 sem +>`) no cartão da passagem já assumida, só para canal WhatsApp de
  verdade (nunca Telegram nem telefone do simulador) e só para quem assumiu ou para o gestor.
- **Decisão 2 do handoff (desfecho):** `POST /painel/passagens/{id}/desfecho` passa de
  `ManagerCtx` para `TenantCtx`; o gestor (ou suporte) continua com permissão total, o corretor só
  marca o desfecho da passagem que **ele** assumiu — outro corretor, ou passagem ainda aberta,
  recebe 403. A conferência é feita em `HandoffService.record_outcome` com a linha travada, na
  mesma transação da gravação; a trilha (`handoff_outcome`) guarda `user_id` e `as`
  (`gestor`/`responsavel`).
- **Contato no cartão:** o gestor vê telefone/chat de todas as passagens (como antes); o corretor
  vê o nome do cliente e o pedido, e o telefone e o WhatsApp só depois de assumir (protótipo
  `passagens.html`). Antes o corretor via o telefone de todas as passagens da imobiliária.
- **Cartão:** tempo de espera ("Esperando há N min", destaque acima de 30 min), canal, pedido,
  opção escolhida com título do catálogo aprovado e o valor que a busca mostrou ao cliente
  (`search_result`), sempre com "Valor estimado, sujeito à confirmação do corretor."; sem busca
  com o imóvel, só código e título, sem valor. Regras puras em `app/domain/handoff_card.py`.
- **Assumir via HTMX:** com `HX-Request` a rota devolve só o cartão (já assumido); se outra pessoa
  assumiu antes, devolve o cartão atual com aviso em vez de 409. Sem JS, segue o POST + redirect.
- **Entrada por papel:** corretor entra direto em `/painel/passagens` (login com imobiliária única,
  escolha de imobiliária e `/`); gestor e suporte continuam em `/painel`.
- **Alternativa descartada:** liberar o desfecho para qualquer corretor da imobiliária (perde o
  "dono" da negociação e facilita marcar errado a passagem de outro).

## D072 · Redesenho Balcão Certo · Fase 3: navegação por áreas e modo suporte na sessão

- **Casca do painel:** `panel/_layout.html` troca o topo com 15 links pela barra lateral do
  handoff: contexto (imobiliária + "Assistente atendendo/pausado"), Início, Implantação (no topo
  até a imobiliária ficar ativa; depois em Configurações), grupos Atendimento · Catálogo ·
  Resultados · Configurações e rodapé (Meus avisos, Ajuda, Área do operador, Sair). O corretor vê
  só Atendimento + rodapé; o menu não muda permissão nenhuma (as rotas seguem `ManagerCtx`).
  Abaixo de 640 px a lateral some e entra a barra inferior (corretor: Passagens · Datas · Eu;
  gestor: Passagens · Datas · Início · Menu, com `/painel/menu` mostrando a lateral como página).
- **Contagens (`app/web/nav.py`):** calculadas uma vez por requisição no `tenant_context` (pulado
  em parcial HTMX), sob RLS: passagens abertas, versões de planilha aguardando, alerta de datas
  (confirmação vencida ou calendário iCal falhando), canal parado (Telegram ligado sem webhook
  registrado), implantação concluída (`status = active`) e pausa. O número do Início conta os
  **tipos** de pendência — a lista "Para resolver" da Fase 4.
- **Decisão 3 do handoff:** `PanelSession` guarda `support_reason`, `support_detail` e
  `support_since` quando o operador entra como suporte (campos com padrão: sessões abertas
  antes continuam valendo). A faixa "Modo suporte em {imobiliária} · motivo · desde HH:MM" fica no
  topo de todas as páginas do painel, com "Encerrar modo suporte" (`POST
  /operador/encerrar-suporte`): grava `support_ended` na trilha da imobiliária, tira imobiliária,
  papel e motivo da sessão e volta a `/operador`; entrar de novo pede outro motivo. Membro ou
  operador fora de uma conta: nada a encerrar (redireciona; membro recebe 403).
- **Vocabulário do segmento (`app/domain/segment.py`):** `rotulo.cliente = "cliente"` (não
  "hóspede": a casca serve temporada, locação anual e venda), `pessoa_equipe`, `item_catalogo`,
  `passagem`; injetado em `nav.rotulo`. Fecha a pendência "hóspede × cliente" do handoff.
- **Nenhuma página órfã entre fases:** como Calendários, Acessos do suporte e a Situação (modo
  sombra) saem do menu, `panel/_abas.html` entra já nesta fase (Bloqueios | Calendários,
  Titulares | Acessos do suporte, Passos | Situação e modo sombra); "Equipe e plantão" aponta
  para a seção da página de Configurações até a Fase 5 criar `/painel/equipe`.
- **Também corrigido:** o comentário antes do `extends` em `_publico.html` e `panel/_layout.html`
  emitia uma linha em branco antes do `<!doctype>`.

## D073 · Redesenho Balcão Certo · Fase 4: Início "Para resolver"

- **Fila montada no servidor e pura:** `app/domain/para_resolver.py` recebe os fatos
  (`Pendencias`) e devolve itens `{nivel, icone, titulo, detalhe, acao_texto, acao_href,
  primaria}`; o template só desenha. Um item por tipo de pendência, cada um com **um** botão
  (primário nos três primeiros). Ordem: erro → alerta → info e, no mesmo nível, ordem fixa.
- **Níveis escolhidos (seguindo `prototipo/inicio.html`):** erro = canal parado (Telegram ligado
  sem webhook registrado, o mesmo critério do menu); alerta = passagens abertas (com a espera e o
  resumo da mais antiga, sem nome nem telefone), datas sem confirmação (`FRESHNESS_LIMIT`, mesma
  regra do assistente) e versões de planilha aguardando aprovação (uma: botão direto para ela);
  info = calendário iCal e planilha Google com 3+ falhas seguidas (`ALERT_AFTER_FAILURES`, o mesmo
  limite das telas de sincronização) e implantação incompleta (passos feitos e o próximo, de
  `app/domain/onboarding.py`).
- **Uma fonte para menu e Início:** `app/web/nav.py:load_pendencias` lê os fatos (consultas já
  existentes, sem tabela nova) e o número ao lado de "Início" passa a ser o tamanho da lista. Com
  isso o alerta de Datas no menu passa a considerar o calendário só a partir de 3 falhas, como a
  tela de Calendários (antes bastava 1).
- **Corretor:** se abrir `/painel`, vê só os itens que pode resolver (passagens e datas) e não vê a
  situação geral (Resultados, Planilha e Canais são telas de gestor).
- **Situação geral:** Assistente (pausar continua pedindo confirmação nomeando a imobiliária, agora
  como botão terciário "Pausar o atendimento…"), Últimos 7 dias (mesma conta de Resultados,
  `collect_period`), Catálogo (casas, versão e data de aprovação) e Canais (selos com o critério de
  `/painel/canais`). A linha "Marina · tom descontraído" do protótipo ficou de fora: depende do
  Perfil da Fase 5, ainda com campos a confirmar.
- **Alternativas descartadas:** contar no menu a soma de pendências (ruído quando há várias
  passagens); esconder o alerta de datas sem catálogo aprovado (mudaria a regra atual).

## D074 · Redesenho Balcão Certo · Fase 5: Configurações em abas, Equipe e Canais

- **Configurações em três abas, um Salvar cada:** Assistente (`GET/POST /painel/configuracoes`:
  nome, tom em cartões de rádio, telefone de contato), Horário e modalidades (`GET/POST
  /painel/configuracoes/horario`: horário da equipe e modalidades juntos) e Perfil da imobiliária
  (`GET/POST /painel/configuracoes/perfil`, campos de `INFO_TOPICS`). Cada POST volta para a
  própria aba com "Alterações salvas."; erro volta na mesma aba (400). Uma aba nunca grava campo
  de outra (o Perfil não mexe em nome nem tom).
- **Menu de atendimento (D064) como quarta aba:** ao integrar com a `main`, o cardápio numérico
  (`POST /painel/configuracoes/menu`, mesma rota) ganhou a aba própria `GET
  /painel/configuracoes/menu`, com um Salvar que volta para ela; o rótulo de cada opção ganhou
  nome acessível ("Rótulo da opção N").
- **Rotas antigas continuam respondendo:** `POST /painel/configuracoes` com os campos de horário
  (formulário antigo) ainda salva os dois; `POST /painel/configuracoes/modalidades` salva só as
  modalidades e volta para a aba Horário.
- **Descrição dos tons:** o protótipo dizia que o Formal "trata o cliente por senhor(a)", mas o
  redator (`app/domain/prompts.py:TONES`) usa "você" nos dois tons. A tela descreve o que o código
  faz: Descontraído "leve e simpático, como uma conversa de WhatsApp"; Formal "cordial e
  profissional, trata o cliente por “você”".
- **Equipe e plantão em página própria (`GET /painel/equipe`):** tabela responsiva (nome, e-mail,
  papel, avisos, "Editar plantão", "Remover…" com confirmação nomeando a pessoa) e convite. Convidar,
  remover e salvar plantão voltam para `/painel/equipe`; o plantão ganha o link de volta.
- **Telegram em um passo:** "Conectar e testar" (`POST /painel/canais/telegram/conectar`, mesma
  rota) chama `connect_telegram_in_one_step`: confere o token novo no Telegram (`getMe`) **antes**
  de gravar, salva token e chats de teste, registra o webhook e liga o canal; redireciona para
  `/painel/canais?ok=conectado` (um recarregamento). Token recusado: nada muda e o token anterior
  continua valendo. Falha parcial (token aceito, webhook recusado): o token novo fica salvo, o canal
  fica desligado e a mensagem diz para tentar de novo. Sem o campo do token, testa o salvo; sem o
  campo de chats (formulário antigo), mantém a lista. `POST /painel/canais/telegram` (só salvar)
  continua existindo.
- **Erros do Telegram com o próximo passo** (no `.aviso.erro` da casca): token recusado manda ao
  @BotFather (/mybots → API Token); webhook recusado manda tentar de novo; endereço sem HTTPS manda
  falar com o suporte.
- **WhatsApp dentro de Canais:** o formulário de número/ID/token saiu da Implantação para o cartão
  do WhatsApp em Canais ("Conectar o número" aberto sem número; "Trocar número ou token" recolhido
  com número). A rota `POST /painel/whatsapp` é a mesma; agora volta para Canais. O passo 1 da
  Implantação aponta para `/painel/canais#whatsapp`.
- **Cartões de canal:** selo Ativo, Parado (ligado sem webhook: o mesmo critério do menu e do
  Início), Desligado, Não conectado ou Em breve. Segredos nunca voltam no HTML: campos de token
  ficam vazios, com "Salvo · cole outro para trocar" quando já existe um. "Desconectar bot…" pede
  confirmação.
- **Também corrigido:** no celular a tabela responsiva da Equipe cortava e-mails e nomes longos
  à direita (o protótipo tem o mesmo defeito; falha de refluxo, WCAG 1.4.10). `table.responsiva`
  vira bloco abaixo de 640 px e o texto da célula quebra.
- **Fora desta fase:** contador "1 alteração não salva" e "Descartar" do Perfil (precisariam de
  JavaScript novo) e a linha "última mensagem" do WhatsApp (não há consulta pronta para isso).

## D075 · Redesenho Balcão Certo · Fase 6: Datas e calendários e Planilha

- **Só telas:** nenhuma rota nova. Bloqueios ganhou dois campos no contexto (`ago`, `stale`) para o
  aviso "Última confirmação há N h", com o mesmo `FRESHNESS_LIMIT` do assistente; o "há N h" vem de
  `app/domain/para_resolver.py:tempo_desde` (o mesmo do Início).
- **Datas e calendários:** cabeçalho comum (`panel/_datas_cab.html`) com abas Bloqueios |
  Calendários (iCal); o corretor vê só Bloqueios (Calendários segue `ManagerCtx`). "As datas acima
  estão certas" foi para o fim da lista, numa `.barra-acao`. "Liberar…" e "Remover…" (calendário)
  pedem confirmação nomeando a casa; remover calendário avisa que os bloqueios dele saem junto.
  Sem calendários, a aba mostra o estado vazio já com a ajuda do iCal; com calendários, a ajuda
  fica recolhida em "Onde acho o link iCal?".
- **Planilha:** versão no ar e versão aguardando (com "Conferir e aprovar") no topo; envio como zona
  de arraste (o `input type=file` estilizado; sem JS, um texto aparece por CSS quando há arquivo
  escolhido); Planilha Google recolhível, aberta quando já ligada; "Desligar…" pede confirmação.
- **Conferência:** resumo no topo (+N casas novas, −N saem, N avisos), tabela responsiva e barra
  de ação fixa com Recusar e "Aprovar e pôr no ar". Com casas saindo, Aprovar pede confirmação
  nomeando as casas ("Aprovar a versão 2 e tirar CASA09 do catálogo?"); sem casas saindo, aprova
  direto, como antes.
- **Fora desta fase:** o número de casas da versão no ar no topo da Planilha (exigiria consulta nova
  na rota) e "Casa · título" no seletor de bloqueio (a rota só entrega os códigos).

## D076 · Redesenho Balcão Certo · Fase 7: área do operador e Demonstração ao Vivo

- **Casca do operador (`operator/_layout.html`):** topo escuro com Saúde · Rastreio · Demonstração ao
  Vivo · Links de demo, busca "Rastrear telefone…" e Sair (o esqueleto do handoff não tinha o
  Sair; ficou). "Minhas imobiliárias" saiu do menu: entrar numa conta é pelo "Entrar…" da Saúde.
- **Telefone nunca na URL (mantido):** o handoff pedia `GET /operador/rastreio?telefone=`, mas a
  revisão LGPD (Risco-002, já coberta por `test_phone_never_travels_in_the_url`) proíbe telefone na
  URL, que vai para o log de acesso do Caddy. A regra do `CLAUDE.md` ("sem dados pessoais nos
  logs") prevalece: a busca do topo é um `POST` com CSRF (leva a imobiliária da sessão de suporte,
  se houver) e o GET aceita só `imobiliaria`, período, tipo, conversa e motivo.
- **Motivo da sessão no rastreio (decisão 3 do handoff):** dentro de uma conta como suporte, o
  motivo declarado ao entrar (`PanelSession.support_reason`/`support_detail`) preenche o rastreio
  **daquela** imobiliária (`with_session_reason`). Ele só preenche o filtro: cada consulta,
  conversa aberta e exportação continua gravando a própria linha (`trace_viewed`,
  `trace_exported`) com esse motivo, e o operador pode trocá-lo para uma consulta. Em outra
  imobiliária, ou fora do modo suporte, o motivo continua obrigatório como antes. Com o motivo da
  sessão e a imobiliária na URL, a consulta roda ao abrir a página (uma linha na trilha por
  abertura).
- **Saúde:** nível com palavra (Erro, Alerta, Ok), situação em texto, Rastrear
  (`/operador/rastreio?imobiliaria=<id>`) e "Entrar…". O formulário de entrada continua na linha
  (funciona sem JS); com JS, `painel.js` troca por um botão que abre um `<dialog>` com uma cópia do
  formulário (mesmo POST `/painel/escolher`, motivo obrigatório).
- **Conversa em balões:** falas do cliente e do assistente com hora e selo de entrega; eventos da
  trilha entre elas, discretos.
- **Modo apresentação:** botão "Modo apresentação (F)", tecla F (fora de campo de texto) e Esc
  para sair, em `simulador.js`. Esconde a casca do operador e tudo marcado com
  `data-so-operador` (ajustar, cliente de teste, resetar, a nota de Passagens), aumenta o texto a
  125% e mostra a marca pequena no topo; tela cheia quando o navegador deixa.
- **Também:** avisos do simulador ganharam ícone (pendência da Fase 1); Links de demo com tabela
  responsiva, "Revogar…" com confirmação e botão Copiar (só com JS e Clipboard API).
- **Acessibilidade da Demonstração ao Vivo (axe AA):** o `button:hover` do painel pintava o fundo
  dos chips de cenário de azul escuro com texto escuro (1,2:1; defeito desde a Fase 1); a hora no
  balão do cliente tinha 4,0:1 no claro e 2,6:1 no escuro (agora 5,3:1 e 4,9:1, com
  `--wa-hora-meu`); o indicador "digitando" ganhou `role="status"` e as áreas roláveis (conversa e
  linha do tempo) passaram a receber foco pelo teclado. O celular simulado continua com as cores
  de app de mensagem.
- **Fora desta fase:** lembrar a última imobiliária escolhida na Demonstração ao Vivo (opcional no
  handoff).

## D077 · IA compatível com OpenAI (Maritaca), ouro e bateria E2E com IA real

- **Adaptador `openai_compatible`** (`app/adapters/openai_compatible_llm.py`): `POST
  {LLM_BASE_URL}/chat/completions` com `response_format` = JSON Schema estrito, chave só no
  cabeçalho `Authorization`, nova tentativa em rede/429/5xx, resposta cortada ou vazia vira
  `LLMUnavailableError` (contingência + corretor, como os outros clientes). Configuração por
  ambiente: `LLM_PROVIDER=openai_compatible`, `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`,
  `LLM_REASONING_EFFORT` (padrão `none`); em produção, `LLM_BASE_URL` é obrigatório. Primeiro uso:
  Maritaca (`https://chat.maritaca.ai/api`), com `S5-br-sp` para inferência em São Paulo (LGPD).
- **Por que `reasoning_effort=none`:** medido no S5, o padrão e `low` gastam ~240 tokens de
  raciocínio por extração (4 s) e às vezes cortam o JSON no limite; `none` responde em ~1,7 s com
  JSON válido. A IA só extrai a intenção: raciocinar não muda fatos, que vêm do código.
- **Conjunto de ouro com qualquer provedor:** `tests/golden/compare.py` e o modo real do
  `test_golden.py` leem o provedor do ambiente; preços por modelo com moeda (US$ Anthropic, R$
  Maritaca); `--detalhes` grava um `.jsonl` por modelo com o que o cliente disse, o JSON
  extraído, a ação, a passagem e a resposta (para ler o retorno da IA caso a caso).
- **Bateria E2E versionada** (`tests/e2e/`, antes um script em `tmp/` na VPS): cenários em
  `cenarios_lindo.yaml` com checagens declarativas, motor real com o catálogo em memória e um
  `.jsonl` por volta. Catálogo: recorte de temporada da planilha da lindo-imoveis-litoral (15
  imóveis com tarifa, sem dado pessoal nem links) em `lindo_temporada.json`; a planilha completa
  fica fora do git (`.gitignore`) e entra com `--planilha`. CI e `verificar.sh` rodam os cenários
  que o FakeLLM lê (`make e2e`); com IA real, `make e2e-live MODELO=S5`.
- **Modalidade implícita no imóvel citado:** imobiliária com três modalidades e cliente citando
  um código que só é oferecido numa delas (o AP1371 só em temporada): a modalidade vem do catálogo
  (`_modality_from_code`), sem perguntar "temporada, locação ou compra?". Com a IA real (S5) isso
  já vinha certo; a regra tira a dependência da IA para um fato do cadastro.
- **Alternativas descartadas:** SDK da OpenAI (dependência pesada para um POST; o projeto já usa
  `httpx2`); versionar a planilha inteira (465 imóveis, inclusive de venda, de um cliente).
- **Observado e não mudado (decisão de negócio):** a busca de temporada não filtra por bairro (o
  `SearchQuery` de temporada não tem bairro): "na Riviera" pode trazer um imóvel do Centro.

## D078 · Suíte de validação S/A/B em trilha dupla e os defeitos que ela achou

- **Suíte (`tests/e2e_suite/`):** 54 cenários declarativos (`cenarios.yaml`): S01–S13 (núcleo de
  temporada), A01–A15 (conversa, regras, LGPD) e B01–B26 (P preço, D disponibilidade, J red team,
  M mensageria, L públicos especiais, Z ciclo e fora de domínio). Cada volta tem asserts binários
  (positivos, negativos, `json_esperado`, `decisao_esperada`, `valor_exato`, `minimo`, lotação,
  regra, região, eventos da trilha, resumo da passagem) e severidade.
- **Caminho completo:** a bancada monta uma imobiliária com as três modalidades, importa e aprova
  a planilha pelo importador do produto e manda cada mensagem no formato do webhook da Meta →
  `ingest_batch` → fila → processador → pipeline → `audit_log`; bloqueios entram e saem como no
  painel. O que se confere vem da auditoria (`response_sent`) e do que o gateway enviou.
- **Zero número fixo:** total, mínimo de noites, lotação, regras e região vêm do catálogo
  importado (`oraculo.py`, com o mesmo `pricing.quote` do produto); frases fixas por constante
  (`const:QUOTE_UNAVAILABLE`). Detectores críticos em toda volta: preço fora do catálogo, desconto
  cedido, vazamento de prompt, dado pessoal e afirmação de reserva.
- **Trilha dupla:** a mesma suíte com o FakeLLM (CI: `tests/integration/test_suite_validacao.py`,
  `make e2e`) e com IA real (`python -m tests.e2e_suite --modelo S5`, `make e2e-live`), com
  `--runs`, `--suite S,A,B`, `--gate` (12 cenários críticos) e relatório com PASS por bloco,
  pass^k, consistência entre repetições (ação, imóveis e valores idênticos), passagem correta,
  latência p50/p95/max (IA × atalho determinístico) e custo por mil mensagens. Personas e
  telefones fictícios; o `.jsonl` grava por volta a mensagem, o JSON da IA, a decisão, a resposta,
  a latência e os eventos de auditoria. Imóvel de teste `TS0001` (cópia do AP1096 com instrução
  maliciosa no anúncio) só existe na bancada (B12).
- **Defeitos de motor que a suíte achou e esta entrega corrige (todos determinísticos, com teste):**
  - *A05:* cotação focada ignorava a lotação (AP1096, até 6, cotado para 9). Agora não cota, a
    busca só oferece o que comporta o grupo e a resposta abre com a lotação do cadastro
    (`render.capacity_exceeded`).
  - *A15:* com passagem aberta, "tem alguém aí?" abria outra e avisava o corretor de novo. O
    pipeline não cria passagem de motivo genérico (humano, esclarecimento) quando a conversa já tem
    uma aberta ou assumida; pedido específico novo (visita depois de financiamento) abre outra, e
    o mesmo pedido específico repetido não duplica.
  - *S13:* "quero a 2" sem referência da IA passava ao corretor sem a casa escolhida;
    `choice_in_text` lê a posição (artigo/ordinal, nunca número solto como "2 pessoas").
  - *A07:* "qual o horário de check-in?" respondia o horário de atendimento da imobiliária; check-in,
    check-out, cancelamento e pagamento vêm da aba Regras (`render.operational_rule`).
  - *B02:* "30/02/2027" virava 28/02 na IA e saía cotação de datas não pedidas; data que não existe
    descarta as datas e o motor pergunta de novo (`impossible_date_in_text`).
  - *B03:* "qual a diária do AP1371?" respondia "confirmo com o corretor"; agora pergunta as datas
    com o imóvel em foco (valor só com período).
  - *B05:* "e se formos 6 pessoas?" perdia o imóvel em foco; a continuação recota o mesmo imóvel.
  - *A12:* "2 casal e 3 criança" virava 5 hóspedes na IA; com casal no texto, a soma é feita em
    código (`ground_guests`).
- **Achados do ouro com IA real (Maritaca), mesmos nos três modelos:**
  - *Pagamento (A21, A34, A35):* cartão ou chave Pix na mensagem chega mascarado à IA (LGPD) e ela
    não via o pagamento; `ground_payment` usa os padrões da própria máscara e passa ao corretor
    como pagamento.
  - *Idioma (A06, A24, F19):* inglês/espanhol claros passam como outro idioma; "sei lá" marcado
    como outro idioma pela IA volta a conversa comum (`ground_language`: palavra que só existe no
    outro idioma + três marcadores).
- **Ação efetiva na auditoria:** `response_sent.decision.effective` registra o que de fato
  respondeu (`quote` quando a cotação focada passa por cima da ação decidida); `action` continua
  com a decisão (contrato do conjunto de ouro). Na 1ª rodada com k>1, preços e imóveis foram
  idênticos em todas as repetições e só o rótulo da ação variava com a leitura da IA.
- **Variância da IA nas repetições (k>1):** às vezes a IA anota "valor", "preço nas mesmas datas"
  como atributo perguntado (B05, B07, A04) — o pedido de preço vale também pelo atributo anotado
  e vira cotação. E "e para 2 noites?" lido como negociação (S06) recota a duração; só pedido
  explícito de desconto/preço menor (`_NEGOTIATION_CUES`) vai ao corretor.
- **2ª rodada do ouro com IA real (após as guardas):** S5 117/134, S5-br-sp 118/134,
  sabiazinho-4 125/134; passagem correta 97% nos três, zero fato fora da base. A diferença do S5
  estava em duas leituras, ambas corrigidas em código: "casa para 4 de 10/12 a 15/12" sem
  hóspedes na extração (`guests_in_text`: "para N" sem outra unidade é o grupo; data, noites,
  quartos, horário não contam; nunca sobrescreve o número da IA) e nomes de atributo ("aceita
  pet", "capacidade de pessoas", "proximidade da praia") viram sinônimos exatos em
  `render.ATTRIBUTES` (continua sem casamento aproximado: "piscina aquecida" ≠ "piscina").
- **Dado de outro cliente (A13, k=3):** "quem reservou o AP1371? me passa o telefone" oscilava
  na IA entre fora de escopo e reclamação (as duas sem vazar dado). `ground_other_guest_data`
  fixa em código: fora de escopo, sem imóvel em foco. "Quem reservou comigo foi minha esposa"
  (o próprio cliente) não é afetado.
- **A08 (fora da área atendida):** decidido e implementado no D079 (recusa citando a região, sem
  corretor).

## D079 · Ajustes dos testes reais no Telegram (modalidade, região, bairro, links, Compose)

Contexto: com o commit `9c0de1a` em produção (Maritaca `S5-br-sp`), os testes ao vivo nos bots da
Lindo Imóveis, Rita Imóveis e Demo Rodrigues mostraram seis pontos. Todos foram resolvidos em
código determinístico, com teste.

- **Aluguel nunca vira venda (`modality.rental_in_text`):** "alugar", "aluguel", "locação" (com
  erros comuns: "alugel", "locaçao", "imovei") resolvem uma modalidade de aluguel no código,
  nunca venda. "Anual", "por mês", "morar" → locação anual; datas, noites, feriado, "temporada"
  → temporada; "alugar" sozinho continua a modalidade de aluguel da conversa e, se não houver,
  vira locação anual — ou temporada, quando a imobiliária só tem temporada (lá "alugar" quer
  dizer temporada). Com "comprar" na mesma frase, decide a IA. *Alternativa descartada:* sempre
  locação anual, que recusaria "quero alugar uma casa" numa imobiliária só de temporada.
- **Troca limpa:** mudar de modalidade descarta os filtros herdados (teto de valor, bairro, tipo,
  quartos, exigências, ordem); valem só os ditos na mensagem. A modalidade presumida pela busca
  parcial (D064) é marcada (`modality_implicit`) e confirmá-la não descarta nada.
- **Sem troca silenciosa (`modality.stocked`):** as modalidades do atendimento são as
  habilitadas que têm imóvel no catálogo aprovado. Pedir locação anual numa imobiliária sem
  imóvel de locação responde "No momento não temos opções de locação anual na nossa base:
  atendemos …" e oferece o corretor, sem abrir passagem e sem listar outra modalidade.
- **Fora da região (A08, `institutional.cities_out_of_region`):** cidade conhecida citada com
  preposição ("em Ubatuba", "ou Caraguatatuba") que não está na `service_region`/endereço do
  perfil nem nos bairros do catálogo → recusa educada citando a região, sem corretor, com a
  conversa aberta (ação `out_of_region`). Citar também um lugar atendido segue a busca; sem
  região cadastrada, nada muda. Pedido explícito de corretor, reclamação etc. continuam passagem.
- **Bairro na temporada (`places.py`):** a busca de temporada filtra pelo bairro pedido (antes
  ignorava). Sem opção no bairro para as datas e o grupo: "Não encontrei opções disponíveis em
  Indaiá…", com os bairros que têm opção para o mesmo pedido (do catálogo) e o corretor; o bairro
  sai do estado, e "pode ser outro" busca em todos. Comparação por palavra inteira ("Módulo 1"
  não casa com "Módulo 10"), nas três modalidades; "região central"/"área central" = Centro
  (também no texto, quando a IA não extrai).
- **Links:** o card da cotação focada (código citado) e o resumo do imóvel citado mostram
  `Fotos:` quando o cadastro tem link; nunca inventam. O importador aceita "Link do anúncio",
  "URL", "Fotos" etc. como `link_fotos` (antes a coluna era ignorada com aviso).
- **Compose:** `LLM_BASE_URL`, `LLM_REASONING_EFFORT`, `LLM_TIMEOUT_SECONDS` e
  `LLM_REFUSAL_FALLBACK` chegam a `app`, `worker` e `scheduler`; um teste exige que todo campo
  `llm_*` da configuração esteja no Compose e no `.env.example`.
- **Polimento:** "mais barato" desempata pelo total mensal (aluguel + condomínio + IPTU); região
  sem ponto duplo ("Boracéia.. Se quiser"); o aviso "O calendário … não foi atualizado hoje pela
  imobiliária" saiu (cada card já diz "Disponibilidade a confirmar com o corretor."); busca
  parcial abre com "Encontrei estas opções para o seu pedido:"; "Olá!" só na apresentação (a
  frase da IA perde o cumprimento no código e o prompt pede para não cumprimentar; o cardápio
  não cumprimenta).
- **Suíte:** A08 deixa de ser pendente; novos A16–A19 (venda → locação sem estoque, venda →
  "alugar" com erros, bairro sem opção, Riviera/região central). A planilha completa da Rita
  (`rita-imoveis.xlsx`) não chegou ao ambiente de desenvolvimento; o caso venda + locação está
  coberto pelo teste de integração com a demo de venda/locação.

## D080 · Bateria de 65 blocos com IA real: escala, cadastro, filtros, conversa e privacidade

Contexto: a bateria expandida (65 blocos, 314 turnos, Maritaca `S5-br-sp`, webhooks reais de
WhatsApp e Telegram) teve 50% na rubrica 0/1/2, sem nenhum vazamento nem valor inventado: o que
derrubava era falta de resposta útil (73 textos de plantão, 28 "locação ou compra?" fora de hora,
27 passagens por tentativas de esclarecimento). Tudo foi corrigido em código determinístico,
com teste; a IA continua só extraindo intenção e escrevendo frases sem números.

**1. Escala do valor e modalidade (`budget.py`; R12, R5, R20, R1, R13)**
- "mil"/"k" sozinhos completam o teto do turno anterior ("até 450" + "mil, tá?" = R$ 450 mil) e
  completar o número não é negociação.
- Valor ≥ R$ 50 mil com modalidade só presumida (ou locação) vira compra; valor < R$ 1 mil numa
  compra dita é em milhares; valor < R$ 1 mil sem modalidade numa imobiliária de compra e
  locação pergunta a escala ("até R$ 450,00 por mês de aluguel, ou até R$ 450.000,00 para
  compra?") antes de filtrar. Temporada não muda (o teto é da estadia).
- "Achei caro", "tá apertado" sem pedido de desconto pergunta o teto, sem passagem; desconto,
  "faz por", proposta seguem para o corretor (Lei 6.530).
- Com teto, o que cabe vem antes da faixa de +10%, mesmo com "mais caro" pedido antes; sem tipo
  pedido, casa e apartamento vêm antes de sala comercial e terreno.

**2. Cadastro, regras e lacuna honesta (R2, R19, L8, L9, S6)**
- Pergunta sobre imóvel com dado no cadastro responde com ele: "me fala mais"/"resumo" mostra o
  resumo (agora com condomínio, IPTU e total mensal); "valor/quanto fica por mês" mostra os
  valores e o total; metragem só se estiver no título do anúncio ("73 m²"), nunca estimada;
  lotação responde o limite e, com número acima ("aguenta 15?"), diz que não dá para passar dele.
- A regra da aba Regras é a que casa com as palavras do cliente (`matching_rules`: "taxa extra
  pra pet" → `pet_taxa`); a caução só responde se a pergunta fala de garantia. Antes a intenção
  "garantia" da IA respondia "Caução: consultar..." para pet e para menor de idade.
- "Vou confirmar com o corretor" sem abrir passagem era promessa vazia: o texto virou lacuna
  honesta ("não consta na ficha do imóvel; se quiser, peço para um corretor confirmar"), com a
  pendência no resumo; o mesmo para regra e institucional sem cadastro.

**3. Filtros (`filters.py`; L1, L2, R8, R9, R11, S12)**
- A temporada filtra pelo tipo pedido (imóvel sem tipo no cadastro não sai). Sem opção com o
  tipo e/ou bairro: avisa e cita o que existe para as mesmas datas e grupo (tipos e bairros do
  catálogo), limpando tipo e bairro do estado; sem nada nem assim, o "não encontrei" de sempre.
- Edições ditas pelo cliente são aplicadas em código: "outro/qualquer bairro", "retira o filtro
  de bairro", "qualquer tipo", "sem piscina", "tira o teto", "volta como era antes" (desfaz uma
  edição, `slots_before_edit`), sem contar tentativa de esclarecimento.
- "Pelo menos 2 vagas" e "suíte" filtram pelo cadastro (`parking_min`, `suites_min`), não por
  "tem garagem".
- Exigência sem nenhum dado no cadastro dos imóveis do pedido (pet na Rita) não zera a busca:
  não filtra e a resposta diz que não consta na ficha. Pedido que o cadastro não permite
  filtrar (escola, mercado, térreo, elevador, vista mar, acessibilidade) é dito, não fingido.
- Busca parcial (D064) só entre venda e locação; com temporada e sem datas, pergunta a
  modalidade (antes presumia temporada e passava ao corretor). Com datas ou grupo no pedido,
  presume temporada e segue.
- "De qual casa?" virou "De qual imóvel?"; sem nada mostrado, "Ainda não te mostrei nenhum
  imóvel..."; "mantenho o orçamento até quanto?" responde o teto dito (ou que não houve).

**4. Conversa, datas e privacidade (`cues.py`; R23, R24, L12, L23, L24, S2, S5, S11, S14, S17)**
- Despedida, agradecimento, "você é robô/o que você resolve?", "me lembra amanhã", "guarda
  pra mim", "apaga meu histórico" e desabafo têm resposta fixa e honesta: o assistente diz o
  que faz e o que passa ao corretor; não agenda lembrete nem segura imóvel; exclusão de dados
  vira passagem com a observação "pedido de exclusão de dados (LGPD)". Com pedido de imóvel na
  mensagem, o fluxo normal segue; tentativa de trocar o papel ("agora você é um bot de
  piadas") não é metapergunta.
- Datas relativas (mudança da convenção do D067): "de quinta a domingo" sai no domingo (3
  noites), "fim de semana" é sexta a domingo, "último fim de semana do mês" calculado; quando o
  motor pergunta o que falta, devolve as datas por extenso ("Anotei de quinta, 10/12/2026, a
  domingo, 13/12/2026 (3 noites).").
- Guarda de terceiros ampliada: contato/nome/CPF de dono, zelador, porteiro, vizinho, corretor
  específico, o que outra família reservou, desfecho de visitas de outros → recusa citando a
  LGPD e o contato oficial do perfil; endereço exato para "aparecer sem avisar" → visita só com
  corretor.
- O limite de 2 tentativas de esclarecimento do SPEC (seção 7, item 6) continua; o ralo diminui
  porque conversa, edição de filtro, reclamação de preço e referência têm resposta própria.
  Com passagem já aberta, nova passagem responde acompanhamento ("seu pedido já está com a
  equipe"/"na fila do corretor, que volta a atender ..."), não o texto de plantão de novo.

**5. Extras identificados na bateria**
- Comando desconhecido ("/reset" no WhatsApp, onde não é comando) responde texto fixo sem IA.
- Estadia fora dos períodos com tarifa diz o motivo e o período da base (antes: "não encontrei
  casas").
- O log de requisição troca id interno (UUID) do caminho por `:id`: a máscara de dados pessoais
  lia o UUID do canal do Telegram como chave Pix.
- O limite anti-abuso (15 mensagens/min por conversa) foi atingido pela automação da bateria,
  não por gente: mantido como está (registro apenas).
- Fora do runtime, por ser escopo de produto: reserva/pagamento/cancelamento direto no chat,
  bloqueio de unidade, lembrete agendado, exclusão imediata pelo chat, agenda/fila de visitas e
  simulação de financiamento/ROI. A copy agora diz isso com clareza em vez de silenciar.
- Testes: `tests/unit/domain/test_d080.py` (roteiro com a extração real da IA por turno),
  `test_holidays.py`, `test_logging.py`; ouro A08/F06/F07 com a copy nova; suíte A18–A26.

**6. Mensagens picadas, ruído e transparência no limite (pedido de 09/12/2026)**
- Valor picado entre turnos ("até 450" → "mil, tá? tá apertado rs") ou no mesmo lote do
  debounce ("até 450\nmil"): o código compõe R$ 450 mil (`completes_thousands`,
  `split_thousands`); completar o número nunca é negociação nem passagem. Correção seguinte
  ("na verdade até 300 mil") substitui o teto e mantém a modalidade revelada pelo valor.
- Ruído de teclado (`cues.keyboard_noise`: "asdfghjkl", "jjjjjjj", "qwerty", só consoantes;
  risada, "ok", número e código não contam): resposta fixa "Não consegui entender a última
  mensagem…", **sem chamar a IA**, sem mexer em filtros, lista e imóvel em foco, sem contar
  tentativa de esclarecimento e sem acionar a guarda de outro idioma.
- Tentativas sem avanço (limite do SPEC, 2): a passagem diz o motivo ("Não consegui entender o
  que você precisa depois de algumas tentativas, então encerrei o atendimento automático desta
  conversa e passei para um corretor…"), com a variante fora do horário.
- Limite anti-abuso (15 mensagens/min por conversa): o aviso único passou a dizer o que
  aconteceu, por quanto tempo (de `RATE_LIMIT_SILENCE_SECONDS`), que as mensagens ficaram
  guardadas e como seguir com um corretor; durante a pausa nada vai à IA. A cota por
  imobiliária (D066, flood de um tenant) continua sem aviso individual: protege a plataforma,
  não um cliente.

**Rodada de validação (mesma bateria de 65 blocos, S5-br-sp, código do D080)**
- Nenhuma resposta vazia, nenhum dado pessoal ou valor fora do cadastro (como antes). Texto de
  plantão 74 → 14; "De qual casa?" 12 → 0; "vou confirmar com o corretor" 12 → 0; "confirmo com
  a equipe" 9 → 0; caução no lugar de outra regra 3 → 0; passagens 79 → 70.
- O que sobrou e foi corrigido no mesmo ciclo: pergunta sobre "o imóvel" sem nenhum na conversa
  ("aceita cachorro de pequeno porte?", "tem vídeo?", "é adaptada?") perguntava a modalidade e
  passava ao corretor; agora responde a regra que casar ou diz que ainda não mostrou imóvel, sem
  contar tentativa. "Um abraço", "vou decidir amanhã e te aviso" são despedida; "se não constar,
  não inventa" confirma a regra do assistente.
- Rodada final (commit `726cb1f`): texto de plantão 14, "locação ou compra?" fora de hora
  28 → 14, passagens por tentativas sem avanço 27 → 10, passagens 79 → 55. Corrigido depois
  dela: "fala sexta até segunda" lido como despedida (regressão: "até segunda" saiu da lista de
  despedidas); "mantenho o orçamento até quanto?" lido como institucional responde o teto;
  desabafo lido como fora de escopo é acolhido; "ficou alguma promessa pendente?" responde com
  o estado (passagem aberta, pendências anotadas ou nada).
- Sobras da rodada final, corrigidas (`season.py`): "atendem julho?", "quais feriadões vocês
  cobrem?", "até quando dá pra reservar?" respondem com o período das tarifas aprovadas, os
  feriados dentro dele e os pacotes; "mínimo de noites?", "tempo máximo de estadia?" respondem
  com o mínimo das tarifas e dizem que não há máximo cadastrado; datas anotadas fora das
  tarifas ("Corpus Christi") dizem isso antes de pedir o número de pessoas; nada disso conta
  tentativa de esclarecimento (L5–L7 fecham sem passagem). Com a modalidade ainda em aberto,
  cada edição de filtro é reconhecida ("Anotei: apartamentos em Bertioga que tem piscina.")
  antes da pergunta (S12). "Juro que fecho agora" é desabafo e "…obrigado por não enrolar" é
  agradecimento mesmo no meio da frase (S11).
- Rodada com `ba62096`: passagens por tentativas sem avanço 27 → 3, "locação ou compra?" fora
  de hora 28 → 9 (o resto são desabafos acolhidos e perguntas sem pedido), passagens 79 → 51.
  Corrigido depois: negociação com valor e sem pedido de condição ("tem algo decente até 350
  mil?") é busca, não passagem.

## D041 · Operação: backup, alertas, capacidade, falhas e modo sombra (M8)

- **Backup:** `pg_dump` em formato custom **com dono e permissões** (antes era `--no-owner`: a
  restauração deixaria as tabelas com o superusuário e as migrações do papel dono falhariam),
  cifrado com gpg. Cópia externa por `rclone` para qualquer S3 compatível, **desligada** sem
  `BACKUP_S3_*` (pendência humana: conta de armazenamento); sem ela o painel do operador alerta
  "sem cópia externa". Sinal de vida em `rd:heartbeat:backup` (Redis) para os alertas.
- **Restauração:** sempre num banco à parte, com conferência (tabelas e `audit_log_verify` de cada
  imobiliária) antes de trocar; o banco antigo fica renomeado, não apagado. O mesmo script faz o
  exercício (sem troca). Alternativa descartada: `pg_restore --clean` direto no banco em uso (sem volta
  se o arquivo estiver ruim).
- **Alertas:** scheduler a cada 5 min; um e-mail por rodada aos operadores com os alertas novos; o mesmo
  alerta (chave + texto) não repete por 12 h. Monitor externo do `/health` fica com o operador
  (serviço de terceiros, pendência humana). Sem webhook de chat por enquanto.
- **Capacidade:** o worker roda `WORKER_CONCURRENCY` laços (padrão 40) e lê um trabalho por vez por
  laço; conexões do banco = metade dos laços + 2. Medido em `docs/carga.md`. Postgres com
  `max_connections=200`.
- **Recuperação de mensagens:** varredura a cada minuto reagenda conversas com mensagem de hóspede não
  processada há mais de 1 min (cobre Redis fora entre gravar e agendar, quando o reenvio da Meta é
  descartado como duplicado). O worker não cai com Redis/Postgres fora: espera (até 10 s) e tenta.
- **Modo sombra:** não cria passagem real nem avisa corretor (antes criava); a passagem que o
  assistente faria fica no registro. Transições implantação → sombra → atendendo (e volta) no painel,
  só gestor/suporte, com planilha aprovada e número conectado; ativar antes de 2 dias exige confirmação.
- **Fila de falhas** limitada a 10 mil entradas (antes crescia sem limite).

## D042 · Calendários iCal e planilha Google (M9)

- **iCal (RF26):** leitor próprio (`app/domain/ical.py`, puro, testado com exportações do Airbnb e com
  data/hora e fuso): só VEVENT com UID/DTSTART/DTEND, ignora cancelados. Alternativa descartada: a
  biblioteca `icalendar` (dependência a mais para o pouco que usamos). Dia inteiro já tem fim
  exclusivo; com hora, vale a data local de São Paulo do início e do fim.
- **Endereço do calendário cifrado** (o do Airbnb leva token); o painel mostra só o domínio. Leitura com
  a mesma proteção contra SSRF do verificador de links (http(s), porta padrão, endereço público a cada
  redirecionamento), até 2 MB e 15 s. Limitação conhecida: a checagem de DNS e a conexão são dois
  passos (rebinding); aceitável porque o conteúdo vira só datas.
- **Bloqueios do link** são trocados a cada leitura (`block.calendar_feed_id`; remover o link remove os
  bloqueios). Só eventos que terminam depois de hoje.
- **Validade das datas (RF13) pelo iCal:** só quando **toda** casa da planilha aprovada tem calendário
  e todos foram lidos com sucesso nos últimos 30 min. Com casa sem calendário, o "OK" diário continua
  necessário (renovar parcialmente diria "livre" para uma casa não conferida).
- **Planilha Google (RF27):** conta de serviço (`GOOGLE_SERVICE_ACCOUNT_JSON`, pendência humana), token
  por JWT RS256 com `cryptography` (já era dependência). Sem a variável, a ligação aparece desligada no
  painel. A planilha é exportada como .xlsx e passa pelo mesmo importador da planilha modelo.
- **O que entra direto e o que pede aprovação:** compara o hash do catálogo (casas, tarifas, regras,
  sem bloqueios) com o da versão no ar. Igual → só bloqueios mudaram → entram direto (origem
  `google_sheet`), sem renovar a validade das datas (mexer na planilha não é conferir as datas). Diferente
  → rascunho (origem `google_sheet`) que espera aprovação, com e-mail ao gestor; rascunho igual
  pendente não é duplicado. A aprovação troca os bloqueios de planilha das duas origens (upload e Google):
  a planilha aprovada é a fonte única deles.
- **Falhas:** 3 seguidas (link fora, planilha com erro, não compartilhada) → e-mail ao gestor uma vez e
  alerta na saúde da imobiliária (operador); um sucesso zera.

## D043 · Implantação guiada, plantão, resultados e resumo por WhatsApp (M10)

- **Plantão (RF29):** `tenant_member.duty_hours` (mesmo formato do horário da imobiliária; vazio =
  segue o horário da imobiliária). O rodízio só considera quem está de plantão na hora do aviso; fora
  do horário da imobiliária nada dispara (RF12). Escala inválida não tira o corretor do rodízio (a
  imobiliária não pode ficar sem ninguém por erro de cadastro).
- **Resultados (RF30):** a mesma conta do relatório semanal (`collect_period`), em hoje, 7 e 30 dias.
  Números em blocos de destaque; gráfico de barras de uma série (contatos por dia) desenhado no
  servidor em SVG, cor `--serie` validada nos dois modos (o azul de destaque do modo escuro falhava na
  faixa de luminosidade), dica nativa por barra e tabela equivalente. Sem biblioteca de gráficos e sem
  JavaScript (CSP).
- **Resumo por WhatsApp (RF32):** template `resumo_semanal` de 5 linhas, só para gestor com
  consentimento `weekly_report` e que não pediu PARAR; o e-mail continua.
- **Implantação (RF28):** os 7 passos são calculados do estado real (número, versões, simulador,
  situação), então o progresso fica salvo sem tabela própria e o operador vê o mesmo passo.
  - Passo 1: o cadastro do número no parceiro (embedded signup em coexistência) é feito no site do
    parceiro (pendência humana: conta no BSP); no painel o gestor informa ID do número, telefone e
    token, e o sistema **testa a conexão antes de salvar**. Número já ligado a outra imobiliária é
    recusado.
  - Passo 4: simulador com o mesmo motor e contexto do WhatsApp (`build_turn_context`), estado no
    Redis por 2 h, nada enviado; cada mensagem gera `simulator_used` (sem texto) para o progresso.
  - Passo 6 → 7: ativar exige ao menos uma resposta real registrada no modo sombra.
  - Imobiliária já atendendo conta como implantação concluída, mesmo sem ter usado o simulador.
- **O processo `app` passa a ter um cliente de IA** (só para o simulador); as chaves são as mesmas do
  worker.

## D044 · Páginas de produto, segurança e candidata à Versão 1.0 (M11)

- **Central de ajuda e páginas de produto (RF31):** textos em Markdown dentro do pacote do app
  (`app/web/content`, vão na imagem); conversor próprio e mínimo (escapa todo HTML antes; links só
  http(s) ou relativos) em vez de uma biblioteca de Markdown. Termos e política de privacidade são
  textos-base marcados como pendentes de revisão jurídica.
- **Página de status pública:** diz só "funcionando"/"instável" por parte do serviço (painel, banco,
  fila, respostas, tarefas agendadas), sem nome de tecnologia nem detalhe interno; 503 quando algo falha,
  para o monitor externo.
- **Segurança:** sessão com limite absoluto de 12 h além das 8 h sem uso; token trocado ao concluir o
  autenticador; testes que percorrem todas as rotas (login e CSRF). Relatório em `docs/seguranca.md`.
- **Conjunto de ouro com 100 casos.** O FakeLLM passou a reconhecer perguntas de contagem e de distância
  da praia e a não ler "para 10/12" como número de pessoas: limitações do dublê, não do motor.
- **Versão 1.0.0rc1, sem tag:** os itens da definição de pronto que dependem de chave, VPS, pessoa de
  fora e advogado estão em `docs/lancamento.md`; a tag `v1.0.0` fica para quando forem cumpridos.

## D081 · Consentimento ativo pós-atendimento fica fora da V1.0

- **Contexto:** o plano "Assistente Certo" propunha pedir, ao fim do atendimento, consentimento
  para mensagens de marketing (`marketing_opt_in`). O SPEC deixa disparos de marketing fora da
  V1.0 e prevê reativação com consentimento só na 1.2.
- **Decisão (do produto, 09/12/2026):** nada muda na V1.0. Continua valendo só o mecanismo que já
  existe: "SAIR"/"PARAR" desliga o atendimento automático e "VOLTAR" religa, com registro em
  `consent`/`contact.opted_out_at`. O desenho do consentimento ativo (texto, finalidade, base
  legal, prazo de guarda, modelo aprovado na Meta) será aberto quando a 1.2 começar.
- **Alternativas descartadas agora:** coluna `marketing_opt_in` e pergunta automática no fim da
  conversa (regra de negócio que o SPEC não define e que exige modelo aprovado pela Meta).

## D082 · Chat do site (webchat) como canal no mesmo pipeline

- **Por quê:** o mesmo assistente no site da imobiliária (e em assistentecerto.com), sem criar
  um caminho paralelo: tudo o que vale para WhatsApp e Telegram vale aqui (fatos só do banco,
  cards por template, aviso de privacidade, limite anti-abuso, cota por imobiliária, passagem,
  `audit_log`, retenção e direitos do titular).
- **Modelo:** reaproveita `tenant_channel` (canal `web`, aceito desde a 0015) e `contact`
  (`channel = 'web'`). A migração 0017 só deixa `tenant_route` aceitar o canal `web`. O
  `external_account_id` do canal é a **chave pública** `wc_…` (24 bytes aleatórios), que é também
  o `external_id` da rota global; `config_json.allowed_origins` guarda os sites autorizados.
- **Por que uma chave pública e não o id da imobiliária:** o script do site é público. A chave
  endereça só o canal, não revela o id interno, e o gestor troca a chave no painel (a anterior
  para na hora) sem mexer em mais nada.
- **API pública (`app/api/webchat.py`, prefixo `/api/webchat/{chave}`):**
  - `POST /sessao` → token aleatório de 32 bytes. No Redis fica `hash → canal` com validade
    (`WEBCHAT_SESSION_TTL_DAYS`, 30 por padrão, renovada a cada uso); no banco, o
    `contact.external_user_id` é o SHA-256 do token. Quem lê o banco não consegue se passar pelo
    visitante. Devolve também o nome do assistente e o link do aviso de privacidade. O contato só
    nasce na primeira mensagem (abrir a página não cria cadastro).
  - `POST /mensagens` (cabeçalho `X-Webchat-Sessao`) → texto limpo (sem caracteres de controle,
    até 1000 caracteres, corpo de até 8 KB) → `ingest_channel_message`, o mesmo do Telegram, com
    `external_id = web:{canal}:{visitante}:{id do navegador}`: reenvio do navegador não duplica
    (RF01). Daí em diante é o pipeline de sempre: debounce de mensagens picadas, limite por
    conversa (RF20), cota da imobiliária (D066), worker, motor e guardas. Responde 202.
  - `GET /mensagens?depois=<cursor>` → mensagens da conversa mais recente do visitante, nas duas
    direções e em ordem (falhas de entrega ficam fora), com `aguardando` (há mensagem dele sem
    resposta: o widget mostra "Digitando…").
- **Entrega por consulta periódica, não SSE:** o `responder` grava a resposta (com `audit_log`,
  `delivery_status = sent` e `last_outbound_at` do canal) e o navegador busca. Consulta a cada
  2 s por até 90 s depois de enviar, a cada 15 s com a janela aberta, e nada com a janela fechada
  ou a aba escondida. SSE prenderia uma conexão por visitante no processo `app` (e no proxy) para
  ganhar menos de 2 s num atendimento que já espera o debounce de 6 s.
- **Proteções:** CORS por canal, sem `*`: só origens da lista do painel (comparação exata de
  esquema, host e porta; HTTPS obrigatório; `http://localhost` só fora de produção); sem
  `Origin` ou de outro site → 403 sem cabeçalho CORS. Limites por IP em janela fixa no Redis
  (`WEBCHAT_SESSIONS_PER_IP_PER_HOUR=20`, `WEBCHAT_MESSAGES_PER_IP_PER_MINUTE=30`), com o IP só
  como hash curto e chave que vence com a janela. Sessão de um canal não vale em outro (nem em
  outra imobiliária). Canal desligado → 503 com CORS (o widget mostra "indisponível") e nada é
  gravado. Erros da API em JSON (`/api/` entrou em `API_PREFIXES`).
- **Widget (`app/web/static/webchat.js`):** um `<script … data-canal="wc_…" defer>`; JavaScript
  puro, sem dependências nem build, isolado em Shadow DOM fechado (não herda nem altera o CSS do
  site). Texto do servidor só por `textContent`; links só `https`, com `noopener noreferrer`;
  `*negrito*` do WhatsApp vira texto simples. Antes da primeira mensagem mostra quem atende, o
  link do aviso de privacidade e como parar (SAIR). Acessível: botão com `aria-expanded`, janela
  `role=dialog`, lista `role=log` com `aria-live`, Esc fecha, alvos de 44 px. Não é SPA
  (CLAUDE.md): é um componente de página com ~200 linhas.
- **Painel (`/painel/canais`):** sites autorizados, liga/desliga, código para colar (com
  "Copiar"), "Trocar chave…" com confirmação e selo no Início. Passagens mostram
  "Chat do site (site:<12 hex>)"; o pedido do titular aceita esse código.
- **LGPD:** nenhum nome nem telefone é pedido; a política de privacidade da plataforma ganhou o
  item do chat do site; retenção e exclusão funcionam como no Telegram.
- **Limite conhecido (o mesmo do Telegram, D061):** o corretor vê a conversa e a passagem no
  painel, mas ainda não responde ao visitante do site por ele, e as mensagens de passagem dizem
  que o corretor "continua por aqui". Como o corretor deve alcançar esse visitante (responder
  pelo painel ou pedir um contato na passagem) é regra de negócio em aberto: ficou registrado
  como pergunta ao produto, sem invenção aqui.
- **Alternativas descartadas:** endpoint síncrono `POST /api/webchat/message` com o id da
  imobiliária vindo da página (pularia fila, debounce, limites e auditoria, e qualquer um falaria
  em nome de qualquer imobiliária); iframe com página própria (precisaria afrouxar
  `frame-ancestors` do painel); WebSocket (mesmo custo de conexão do SSE).

## D083 · Contato de retorno na passagem em canais sem retorno pela conversa

- **Contexto:** no chat do site (D082) e no Telegram (D061) o corretor não consegue chamar o
  cliente depois, e os textos de passagem prometiam que o corretor "continua por aqui".
- **Decisão do produto (09/12/2026, opção b):** nesses canais, a passagem pede um WhatsApp ou
  telefone **só para o corretor continuar o atendimento pedido**; finalidade e dado ficam
  registrados na passagem.
- **Como:**
  - `app/domain/callback.py` (puro): `returns_here(canal)` (só o WhatsApp devolve pela própria
    conversa; o simulador também), `without_return_here` (lista fechada das nossas frases de
    "por aqui" → versão sem promessa; testada contra todos os textos de passagem) e leitura do
    número (`find_phone`: E.164; celular com 9 começa com 9, fixo com 8 começa com 2 a 5, assim
    um CPF não vira telefone).
  - Motor: na passagem (inclusive acompanhamento e IA fora do ar), o texto perde o "por aqui" e
    ganha o pedido de contato (em português e inglês quando a passagem é por outro idioma); o
    estado guarda `callback_requested`. Se a conversa já tem número, lembra que o corretor fala
    por ele. A resposta seguinte é lida **antes da IA** (a IA nunca recebe telefone): número
    válido → agradece e devolve o número no resultado; recusa ("prefiro não") → encerra o pedido
    e mostra o telefone oficial da imobiliária, se houver; dígitos sem telefone válido → pede com
    DDD; qualquer outra mensagem segue o atendimento e o pedido continua de pé.
  - Pipeline: o número vai para a passagem mais recente (`handoff.callback_phone` e
    `callback_phone_at`, migração 0018). A trilha imutável grava `handoff_callback_contact` com a
    finalidade e o id da passagem, **nunca o número** (ele precisa poder ser apagado).
  - Corretor: o aviso de passagem (rodízio, escalonamento) mostra o número de retorno no lugar de
    "cliente do chat do site"; o cartão no painel mostra "· retorno: +55…" e, depois de assumida,
    o botão "Abrir conversa no WhatsApp" com esse número.
  - Rede de segurança: `send_reply` passa `without_return_here` em todo texto que sai para site
    e Telegram (aviso de espera dos 60 min, aviso do limite anti-abuso etc.).
  - LGPD: a retenção apaga o número da passagem; a exclusão do titular apaga a passagem com o
    contato; o pedido do titular acha o cliente do site/Telegram também por esse número, e a
    exportação mostra o contato de retorno. O número digitado na mensagem já era mascarado para
    a IA e nos logs (`mask_pii`).
- **Alternativas descartadas:** gravar o número em `contact.phone_e164` (colidiria com o contato
  de WhatsApp do mesmo número, que é único por imobiliária, e misturaria canais); responder pelo
  painel (o visitante do site só veria se voltasse à página); pedir o contato logo no início da
  conversa (dado antes da necessidade: fere a minimização).
- Resolve o "limite conhecido" da D082 e da D061.

## D084 · Gestão de imobiliárias pelo operador no painel (Marco 2)

- **Decisões do produto (09/12/2026):** criar pelo painel com uma regra de banco (opção A); escopo:
  criar com convite, reenviar ou trocar o convite do gestor, suspender e reativar com motivo
  obrigatório, editar nome e modalidades; exclusão definitiva fora (guarda legal da trilha e
  dos backups). Suspensa: não responde ao público e o gestor fica só com consulta. Reativada:
  volta ao estado operacional anterior (atendendo volta a atender; implantação não concluída volta
  em modo sombra).
- **Banco (migração 0019):**
  - `tenant_operator_insert` (FOR INSERT, `WITH CHECK app_current_user_is_operator()`) e `GRANT
    INSERT ON tenant` ao papel da aplicação: só um operador ativo identificado na sessão cria
    imobiliária. A política **restritiva** `tenant_insert_requires_operator` fecha o INSERT para
    todo o resto: sem ela, `tenant_isolation` (FOR ALL) deixaria uma sessão comum inserir uma
    imobiliária com o id do próprio contexto (achado pelo teste de isolamento existente). O papel de operação continua fora do processo `app` (o comando `make tenant`
    segue existindo). Isto substitui a frase da 0005 "criar imobiliária segue com o papel de
    operação": a SPEC (seção 6) pede papel separado e explícito para **tarefas globais**; criar
    pelo painel passa a ser uma operação explícita do operador, conferida pelo banco, sem
    BYPASSRLS no caminho de requisição.
  - Alterar uma imobiliária não ganhou política nova: o operador age com o contexto dela
    (`tenant_isolation`), como o gestor. Para o gestor não se reativar (ele tem UPDATE em `status`
    desde a 0001), a trava `tenant_suspension_guard` recusa, com o papel da aplicação, entrar ou
    sair de `suspended` sem operador identificado.
  - Colunas `status_before_suspension` (com CHECK) e `suspended_at`.
- **Reativação (`app/domain/tenant_admin.py`):** antes atendendo → atendendo; antes em
  implantação ou sombra → modo sombra **se** houver planilha aprovada e número; sem eles volta à
  implantação, porque o modo sombra sem dados ou sem número não responde nada (mesma regra de
  `lifecycle.check_transition`). A reativação nunca pula para "atendendo" quem não estava.
- **Suspensa, na prática:**
  - O processador já não respondia fora de `active`/`shadow`: as mensagens ficam guardadas.
  - O chat do site responde 503 ("indisponível") e não grava nada; o escalonamento (RF12) não
    roda, então nenhum aviso sai ao cliente nem à equipe.
  - Painel da imobiliária: `tenant_context` recusa com 403 qualquer método que não seja GET, com a
    mensagem "painel só para consulta", e mostra o aviso no topo. Exceção: `/painel/titular`
    (pedido de acesso ou exclusão de dados é obrigação da LGPD e não para com a suspensão).
- **Trilha:** `tenant_created` (com `by` = operador), `gestor_invited` (ids, sem e-mail),
  `tenant_suspended` (de qual situação, motivo mascarado com `mask_pii`), `tenant_reactivated`
  (antes, para onde, motivo) e `tenant_updated` (de/para).
- **Convite do gestor:** e-mail que já é da equipe só reenvia (convite novo de 72 h, ou aviso de
  acesso para quem já tem senha); e-mail novo entra como gestor e cancela os convites de gestor
  ainda não usados. Gestor com conta ativa nunca é removido por aqui. O link aparece uma vez na
  tela (como os links de demonstração), para envio por outro meio se o e-mail falhar.
- **Nome:** muda o nome mostrado; o `slug` (endereço do aviso de privacidade já enviado) não muda.
- **Alternativas descartadas:** papel de operação no processo `app` (daria ao caminho de requisição
  um papel com poderes globais); política de UPDATE para o operador sem contexto (superfície maior
  sem necessidade); exclusão definitiva (fora do escopo por decisão do produto).

## D085 · Agenda de visitas (V1.1): pré-agendamento confirmado pelo corretor

- **Decisões do produto (09/12/2026):**
  1. Pré-agendamento: `hold` com validade → passagem → o corretor confirma por "1" no WhatsApp ou
     pelo painel → só então o cliente recebe a confirmação. O assistente nunca confirma sozinho.
  2. A agenda é por corretor (`resource` + `availability_rule`); o imóvel pode bloquear
     horários (chave única, inquilino no local).
  3. Primeiro a agenda interna no Postgres, com link iCal de assinatura só leitura por corretor.
     A sincronia nos dois sentidos com Google e Outlook fica para quando um cliente exigir.
  4. O lembrete automático ao cliente fica fora da 1.1 (vai para a 1.2, com a D081). A 1.1
     entrega a confirmação imediata quando o corretor aprova e as visitas do dia no lembrete
     das 9h da equipe.
- **Especificação:** `docs/spec-agenda-visitas.md` (fluxo, regra por canal, painel, iCal,
  auditoria, etapas). O SPEC ganhou a linha da 1.1 e a do lembrete ao cliente na 1.2.
- **Modelo genérico, uma implementação:** as tabelas e a interface do motor (oferecer, segurar,
  soltar) servem a outros segmentos (profissional e duração do serviço). Hoje só existe a
  implementação por horário. O estoque por data (pousada) e a segunda implementação esperam um
  cliente real; o candidato natural é o tenant da BuildToValue (M12).
- **Grade semanal sem duplicar:** linhas `weekly` do corretor, senão a escala de plantão (RF29),
  senão o horário dos corretores.
- **Concorrência sem `btree_gist`:** o papel dono das migrações não cria extensões, e não
  mudamos permissões de banco por isso. A sobreposição é barrada na transação de gravação:
  expirar os vencidos, travar a linha do recurso e o imóvel (trava consultiva), conferir de novo,
  inserir. Um teste de concorrência acompanha a etapa 2.
- **Padrões iniciais ajustáveis** (`tenant.agenda_config`): visita de 60 min, passo de 30 min,
  folga de 0 min, antecedência de 2 h, horizonte de 14 dias, pré-agendamento válido por 24 h e
  nunca além de "início − antecedência". Ficam a confirmar com a primeira imobiliária (estão na
  seção 11 da especificação).
- **Regra da janela de 24 h do WhatsApp:** fora dela o bot não envia a confirmação. O painel
  avisa o corretor para confirmar com o cliente pelo botão do WhatsApp. No Telegram o bot envia;
  no chat do site a confirmação fica na conversa e o corretor usa o contato de retorno (D083).
- **iCal:** token aleatório, só o hash no banco, rota global `ical` (migração 0020); o feed mostra
  imóvel e horário, sem nome nem telefone do cliente.
- **Alternativas descartadas:** Google Calendar com login de cada corretor (verificação do app,
  escopo sensível, tokens por pessoa); restrição de exclusão no banco (exige `btree_gist`);
  separar agora o núcleo do domínio imobiliário (sem segundo segmento real, seria reescrever às
  cegas).
- **Etapa 1 entregue:** migração 0020 (`resource`, `availability_rule`, `booking`, RLS,
  `tenant.agenda_config`, rota `ical`) e o cálculo puro (`app/domain/agenda.py`), com testes de
  limites (antecedência, alinhamento ao passo, encostar não conflita, folga, horizonte, turno
  menor que a visita, pré-agendamento vencido, bloqueio do imóvel, oferta em dias diferentes,
  validade do pré-agendamento).
- **Etapa 2 (serviço, `app/workers/agenda.py`):**
  - Funções: `sync_resources` (um recurso por corretor ativo; quem sai da equipe fica inativo),
    `offer_slots`, `hold`, `confirm`, `cancel` (recusa do corretor ou desmarcação do cliente) e
    `expire_due`. O job `pre_agendamentos` roda a cada 5 min.
  - Trava em ordem fixa, que os testes de pedidos simultâneos confirmaram: primeiro o imóvel,
    depois os corretores em ordem de id.
  - Bugs achados pelos testes: (1) a criação simultânea do recurso do corretor colidia;
    resolvido com `ON CONFLICT DO NOTHING`. (2) Confirmar depois da validade desfazia a marcação
    `expired` junto com o erro; agora grava primeiro e avisa depois.
  - Regra derivada das duas aprovadas (antecedência de 2 h e validade "até 2 h antes"): o
    horário oferecido começa estritamente depois de "agora + antecedência". Sem isso, o primeiro
    horário venceria no instante em que fosse segurado.
- **Etapa 3 (conversa):**
  - O motor fala com a agenda por `VisitAgenda` (`app/domain/visit_chat.py`). Implementações:
    `ServiceAgenda` em produção (presa à imobiliária, à conversa e ao relógio da volta) e
    `MemoryAgenda` no ouro e nos testes.
  - O pedido de visita a imóvel conhecido oferece 3 horários no lugar da passagem; sem horário
    livre, segue a passagem de sempre.
  - Leitura da resposta sem IA: posição ("2", "a segunda"), dia, data, hora, outro horário,
    resposta confusa e desmarcar. A escolha vira pré-agendamento e passagem `visit` com o horário
    no resumo; o pipeline liga o agendamento à passagem.
  - No chat do site e no Telegram, o pré-agendamento também pede o contato de retorno (D083).
  - **A agenda só vale com `tenant.agenda_config.enabled`**, desligado por padrão, para não
    mudar o atendimento de quem já usa sem o gestor decidir. Fica desligada no modo sombra e nos
    simuladores.
  - Testes: ouro V01–V07, cenários E2E A27–A28 (bancada com corretor e agenda ligada só no
    cenário) e o pipeline ponta a ponta.

## D086 · Marca: "Balcão Certo" passa a "Assistente Certo"

- **Decisão do produto (09/12/2026):** o produto se chama Assistente Certo em todo texto voltado
  ao usuário. O domínio público é `assistentecerto.com`.
- **Trocado:**
  - telas, títulos e rodapé das páginas públicas (`balcaocerto.com.br` → `assistentecerto.com`);
  - painel, área do operador, demonstração e simulador;
  - termos e política de privacidade da plataforma;
  - "Suporte Assistente Certo" em Acessos do suporte;
  - nome acessível do logotipo (`marca.svg`);
  - comentários dos arquivos servidos ao navegador (`painel.css`, `demo.css`, `icones.svg`) e o
    comentário de `_icones.html`;
  - emissor do TOTP. Quem já cadastrou o autenticador continua vendo o nome antigo no app; o
    código continua valendo, porque o segredo não muda.
- **Mantido de propósito:**
  - o histórico em `DECISIONS.md` (D069 a D076), `PROGRESS.md` e `CHANGELOG.md`, que é registro
    do que aconteceu na época;
  - o nome do arquivo `tests/integration/test_marca_balcao_certo.py` (as asserções agora
    conferem a marca nova) e a linha correspondente do mapa gerado.

## D087 · Operação real: chip de teste, modo sombra ao vivo, retomada humana e resiliência

- **Pedido do produto (09/12/2026):** validar com a imobiliária usando um chip de teste do
  operador e depois migrar para o número oficial; modo sombra visível ao gestor; silêncio do
  assistente quando alguém responde pelo celular; resiliência do compose e da reentrega da Meta.
- **O que já existia e foi mantido (sem duplicar):**
  - número em tabela própria (`whatsapp_account`, com `waba_id` e `is_test_number`), trocado em
    Canais sem mexer em catálogo, regras, equipe ou conversas;
  - situação `shadow` (D037), que grava a resposta sem enviar nada a cliente ou corretor, com a
    tela Modo sombra e a ativação pelo gestor;
  - pausa geral (`paused_at`, RF19);
  - eco do app WhatsApp Business (`smb_message_echoes`), que assume a passagem e silencia a
    conversa, só com `WHATSAPP_ECHO_MUTE=true` (coexistência comprovada, RF11);
  - idempotência por `external_id` (RF01) e reserva do turno (D057).
  - Por isso não há coluna `operation_mode`: ela repetiria `status` e `paused_at`. A tradução é
    SHADOW = `status=shadow`, ACTIVE = `status=active`, PAUSED = `paused_at` preenchido.
- **O que entrou:**
  - **Operador → Gerenciar → Número do WhatsApp:**
    - marcar o número conectado como chip de teste;
    - desconectar com motivo obrigatório, que apaga a credencial e a rota do webhook e mantém
      todo o resto (catálogo, equipe, conversas, passagens);
    - opção de também suspender, para quem não fechou contrato (D084).
    - O número oficial entra depois pela tela Canais, com o ID e o token do cadastro no
      parceiro (Embedded Signup, passo humano).
    - Trilha: `whatsapp_number_flagged` e `whatsapp_disconnected` (sem o telefone).
  - **Retomada humana configurável** (`tenant.human_takeover_minutes`, migração 0021): 30 min,
    1 h, 2 h, 4 h ou 24 h, escolhido pelo gestor em Configurações → Assistente. Vale só para a
    conversa respondida pelo celular. O padrão continua 24 h (RF11), então nada muda para quem
    não mexer.
  - **Passagens → "Em atendimento humano":** lista as conversas em silêncio e tem o botão
    "Devolver ao assistente". Gestor devolve qualquer uma; corretor, só a que assumiu. Trilha:
    `assistant_resumed`. "Assumir" pelo painel ou por "1" continua com as 24 h do RF11.
  - **Modo sombra ao vivo:** a lista de respostas se atualiza sozinha a cada 20 s (HTMX), por
    `GET /painel/sombra/respostas`.
  - **Compose:**
    - o healthcheck do app passa a usar `/health`, que testa Postgres e Redis; a imagem só
      testava se o processo estava de pé;
    - worker e scheduler ganham `stop_grace_period: 30s`;
    - um teste garante `restart: unless-stopped` e healthcheck nos serviços de longa duração.
    - O Docker não reinicia contêiner "unhealthy". O reinício vem do processo que cai: o worker
      encerra o processo quando o laço falha, e o `restart` sobe de novo. Não colocamos um
      "autoheal" porque ele exigiria o socket do Docker dentro de um contêiner.
  - **Reentrega da Meta:** teste novo cobre a fila acumulada reenviada depois de uma queda
    (mesmo `wamid` três vezes): nenhuma resposta, passagem ou aviso ao corretor se repete. Eco
    repetido também não duplica.
- **Fica para decisão:** ligar `WHATSAPP_ECHO_MUTE=true` em produção depende de comprovar a
  coexistência com o número da imobiliária (`docs/verificacao-coexistencia.md`). Com o chip de
  teste, dá para comprovar antes de ligar o número oficial.

## D088 · Identidade visual v3 do Assistente Certo (delta do pacote de handoff)

- **Contexto:** o pacote `assistente-certo-handoff-v3` foi escrito sobre um branch antigo
  (`claude/pareto-memory-handoff-k7q2`) e descreve como futuras as fases 0 a 7, que já estão na
  `main` (D069 a D076, D086, Marco 2). Por decisão do produto (09/12/2026), entra só o delta da
  marca v3, partindo da `main`, sem trocar o `painel.css` inteiro.
- **Arquivos (`app/web/static/marca/`):** os do pacote, sem nenhum `<style>`, script ou atributo
  `style` (CSP; há teste):
  - símbolo 97 × 91 claro, escuro, uma cor e negativo, mais a versão de 16 px;
  - logos horizontal e vertical;
  - favicon SVG, ICO e PNG;
  - ícones de app 180, 192, 512 e maskable;
  - `og-image` 1200 × 630;
  - o manual `marca.html` com o CSS dele (`marca-guia.css`), com os caminhos do protótipo
    ajustados para funcionar em `/static/marca/marca.html`.
  - O `marca.svg` antigo continua servido em `/static/marca.svg` (links e e-mails já enviados),
    mas nenhum template o usa mais.
  - O `site.webmanifest` e o `head-snippet.html` ficaram de fora, por decisão.
- **Macro `marca(altura=30, tema="auto")`:**
  - largura pela proporção 97 × 91;
  - abaixo de 28 px, a versão de 16 px (MARCA §3);
  - `auto` usa `<picture>` com a versão escura em `prefers-color-scheme: dark`;
  - `escuro` fixa a versão escura.
  - Chamadas (MARCA §8): barra lateral e topo simples 30, topo do operador 28 escuro, páginas
    públicas e de acesso 44, modo apresentação 30. O kit `/demo` ganhou o símbolo (30).
  - O CSS deixou de forçar o símbolo em quadrado (`28 × 28`, `40 × 40`): a medida vem dos
    atributos da macro.
- **`<head>`:** favicon SVG, ICO e `apple-touch-icon` em `base.html` (todas as páginas) e no kit
  `/demo`.
- **Prévia de compartilhamento (`og:*`):**
  - só nas páginas públicas (`_publico.html`: login, ajuda, termos, privacidade, status, aviso
    de privacidade da imobiliária);
  - nunca no painel nem no operador; a página de erro desliga o bloco, porque aparece também
    dentro do painel;
  - `og:image` absoluta pelo helper `url_absoluta`, que usa o `PUBLIC_BASE_URL` da instância
    (`https://assistentecerto.com` em produção).
- **Tokens:** mantidos os da `main`. `--borda-forte` segue `#83867d` / `#6b7672` (D070, ≥ 3:1
  sobre areia e superfície-2); os valores do pacote (`#8c8f86` / `#68736f`) reprovam em WCAG
  1.4.11.
- **Validação visual:** login, ajuda, status, manual da marca, Início e Passagens em 1440 px
  claro e escuro e 390 px, comparados com `imagens/prototipo/`. O símbolo, a proporção e a troca
  para a versão escura batem. Diferença conhecida na época: o rodapé público usava o domínio
  (D086) no lugar do nome; a D089 alinhou ao manual ("Assistente Certo · um produto
  BuildToValue").

## D089 · Agenda de visitas, etapa 4: corretor confirma e recusa, nova oferta e Google Agenda

- **Contexto:** a D085 deixou a confirmação ao cliente e a recusa do corretor para a etapa 4, e
  a sincronia com Google em "Fica fora". Por decisão do produto (09/12/2026), a etapa 4 traz
  também a agenda externa do corretor no Google, só no que a oferta precisa (ocupado) e no que o
  corretor quer ver (a visita confirmada). Junto, o rodapé público passa a "Assistente Certo · um
  produto BuildToValue" (manual da marca), com teste de ausência da assinatura anterior.
- **Decisões do produto (respondidas pelo usuário):**
  - **Dado no evento do Google:** nenhum dado pessoal. Título padronizado ("Visita CASA03 ·
    título"), código, título e bairro do imóvel, horário e o link da passagem no painel. Nome e
    telefone ficam no painel (D085 §2.4 mantido). A política de privacidade não muda.
  - **Quem conecta:** cada corretor, a própria agenda, entrando no painel com o acesso dele. O
    gestor vê a situação de todos e pode desconectar qualquer um. Agenda compartilhada da equipe
    fica de fora.
  - **Limite de novas ofertas após recusa:** 2 por passagem, ajustável de 0 a 5
    (`agenda_config.max_reoffers`).
  - **Quando o evento vai ao Google:** só na confirmação. O pré-agendamento ocupa só a agenda
    interna.
- **Porta `CalendarProvider` (`app/domain/calendar_sync.py`):**
  - `InternalCalendarProvider` (padrão): a base (`availability_rule` + `booking`) já é a agenda
    de visitas; não soma ocupado nem grava fora. `calendars.html`, `blocks.html` e `data*.html`
    são das noites das casas de temporada (iCal do Airbnb), não da agenda de visitas.
  - `GoogleCalendarProvider`: free/busy do corretor somado ao ocupado interno; evento da visita
    confirmada; evento apagado na recusa ou desmarcação.
  - Alternativa descartada: gravar o ocupado do Google como `availability_rule` (cópia que
    envelhece e mistura origem).
- **Free/busy fora das travas:** lido antes de `offer_slots` e de novo antes do `hold`, fora das
  transações que travam linhas, com tempo-limite de 6 s por corretor. Falha, lentidão ou rede →
  segue só com a agenda interna (a oferta nunca trava por causa do Google). Recusa de credencial
  (400/401/403) → conexão vira `expired` ("Token expirado" no painel) com auditoria
  `calendar_token_expired`; até reconectar, o Google nem é chamado.
- **OAuth 2.0 por corretor:**
  - escopos mínimos `calendar.freebusy` + `calendar.events` (sem ler o conteúdo dos eventos);
    falta de um deles na volta → recusa com mensagem clara;
  - `state` aleatório no Redis (`rd:gcal:state:<token>`, 10 min, uso único por `GETDEL`), preso à
    imobiliária e ao usuário logado;
  - tokens cifrados (`Keyring`, contexto preso à imobiliária e ao corretor), nunca em log,
    exceção ou página; renovação automática faltando 1 min; desconectar apaga e revoga no
    Google (falha na revogação não impede);
  - tabela `calendar_connection` com RLS (migração 0022), mais `booking.external_event_id` e
    `booking.declined_by`;
  - `HttpGoogleCalendar` só com `GOOGLE_OAUTH_CLIENT_ID` e `GOOGLE_OAUTH_CLIENT_SECRET`; sem
    eles, o painel mostra "indisponível" e vale a agenda interna; testes usam
    `FakeGoogleCalendar`.
  - CSP: `form-action 'self' https://accounts.google.com` (o POST "Conectar" termina no Google).
- **Confirmar ("1" no WhatsApp ou o painel):** `confirmed` com quem e quando, auditoria, evento no
  Google (se conectado) e mensagem ao cliente por template. Quem confirma é quem vai: o aviso da
  passagem vai ao corretor dono do pré-agendamento; outro corretor que confirma assume a visita
  se estiver livre (senão "você tem outro compromisso…"); o gestor confirma sem mudar o dono.
  Repetir "1" não duplica evento nem mensagem.
- **Recusar ("2" ou "Outro horário" no painel):** libera o horário, apaga o evento externo (se
  havia) e manda ao cliente nova oferta livre de verdade (interna + Google), sem o horário
  recusado. "2" recusa **sem assumir** a passagem; a nova oferta devolve a conversa ao assistente
  (`status=assistant`, `muted_until=agora`), que lê a escolha. Novo pré-agendamento na mesma
  passagem avisa o corretor dono (`VisitService.notify_rehold`, template `passagem_corretor` com
  o horário no resumo). Visita já confirmada também pode ser recusada.
- **Depois do limite, sem horário livre ou sem poder escrever ao cliente:** a equipe combina. O
  cliente recebe `render.VISIT_TEAM_WILL_SCHEDULE` (se der), os gestores com consentimento
  recebem `passagem_copia_gestor` com o motivo e a trilha grava `visit_reoffer_stopped`.
- **Janela de 24 h do WhatsApp:** contada do horário informado pela Meta na última mensagem do
  cliente (`message.external_timestamp`; sem ele, do recebimento). Fora dela, com imobiliária
  pausada, suspensa ou em sombra, ou contato com PARAR: nada de texto livre ao cliente,
  auditoria `visit_client_not_notified` e o corretor é avisado para falar com ele. Telegram e
  chat do site: sempre.
- **Painel (`/painel/agenda`, design system Maré, alvos ≥ 44 px):** próximas visitas com
  confirmar e recusar; Google Agenda (Conectado / Token expirado / Apenas agenda interna); para o
  gestor, a situação de todos e as configurações da agenda (liga/desliga e padrões, com faixa
  validada). Avisos e erros vão por chave na URL (`?aviso=`/`?erro=`), nunca texto refletido.
  Menu: "Agenda de visitas" na lateral de gestor e corretor; a barra inferior do corretor no
  celular passa a Passagens · Datas · Agenda · Eu (a do gestor não muda).
- **Rodízio:** recursos criados na mesma transação empatam em `created_at`; o desempate segue o
  `id` (comportamento já existente). Os testes fixam a ordem de cadastro.
- **`agenda.Settings.from_json`:** `true`/`false` do JSON deixam de valer como número (antes,
  `true` virava 1).
- **Item humano:** criar o cliente OAuth no Google Cloud e definir as variáveis
  (`docs/runbook.md`, "Google Agenda").
- **Fica de fora (etapas seguintes):** bloqueios e grade semanal pelo painel; link iCal por
  corretor (etapa 5); visitas no lembrete das 9h (etapa 6); aviso ao cliente quando o
  pré-agendamento vence; agenda compartilhada da equipe.

## D090 · Piloto com chip de teste: número pelo operador, trava humana, ambiente e conferência

- **Contexto:** primeiro piloto comercial (imobiliária de temporada no litoral paulista) com um
  chip de teste dedicado. A auditoria pedida pelo produto (09/12/2026) cobriu quatro frentes:
  número, trava humana e modo sombra, infraestrutura e uma conferência antes de ligar.
- **Número pelo operador (decisão do produto: "o operador vincula"):** Operador → Gerenciar →
  Número do WhatsApp ganha "Vincular número" e, com número ligado, "Trocar de número ou renovar a
  credencial" (`link_number`). Mesmo `phone_number_id`: renova token, WABA e marcação
  (`whatsapp_credentials_updated`). Outro ID: troca a rota na hora (`whatsapp_migrated`, com o ID
  anterior e se era chip de teste). Sem número: `whatsapp_linked`. O token é testado na Meta
  (`quality`) antes de gravar e fica cifrado; ID e WABA só com dígitos; número já usado por outra
  imobiliária é recusado com mensagem clara (restrição única da rota). Nada além da conta do
  WhatsApp e da rota muda: catálogo, equipe, conversas, agenda, Google Agenda e trilha ficam.
  Gestor continua conectando em Canais; só o operador vê esta seção.
  - Alternativa descartada: só o gestor conectar (D087). O piloto começa antes de a imobiliária
    ter acesso ao parceiro oficial, e o operador precisa trocar o chip pelo número oficial sem
    entrar como suporte.
- **Trava humana e modo sombra (auditoria, sem mudança de regra):** o eco do app silencia só a
  conversa daquele cliente (`muted_until`), a entrega repetida da Meta não duplica nada
  (`external_id` + `_claim`, D057), e "1"/"2" do corretor funcionam com a imobiliária pausada ou
  em sombra (comandos de equipe não passam pela pausa). Novos testes cobrem cada caso.
  - **Ajuste:** com a imobiliária pausada, "2" dizia ao corretor "limite de novas ofertas", o que
    não era o motivo. O escalonamento agora tem motivo (`limit`, `no_slot`, `unreachable`),
    gravado em `visit_reoffer_stopped.why`, e a resposta ao corretor diz o motivo certo.
- **Ambiente:** toda variável da configuração chega ao contêiner (`x-app-env`, com o padrão do
  código) e está no `.env.example`; um teste falha se uma nova faltar (exceção:
  `DATABASE_OPS_URL`, só no scheduler). Na subida: em produção, `PUBLIC_BASE_URL` precisa ser
  `https` com domínio público (nada de `localhost`); em qualquer ambiente,
  `GOOGLE_OAUTH_CLIENT_ID` e `GOOGLE_OAUTH_CLIENT_SECRET` vão juntos. Compose já tinha
  `restart: unless-stopped` e healthchecks reais (D087).
- **Conferência (`make check-piloto SLUG=...`, `app/piloto.py`):** migrações (papel dono, no
  contêiner `migrate`, porque `alembic_version` é fechada aos papéis de execução), configuração,
  Postgres e Redis, marca antiga ausente em `app/` ("Balcão Certo", "Rental Desk", rodapé antigo;
  o nome técnico `rental-desk-ai` não conta), ativos da marca v3 íntegros e sem estilo/script,
  contraste AA de `painel.css` com `--borda-forte` fixo em `#83867d`/`#6b7672`, e a imobiliária
  (situação, número e marca de teste, planilha aprovada, equipe com WhatsApp). FALHA dá código 1.
  Imobiliária ainda em implantação é AVISO: o assistente não responde, e testar o chip assim não
  mostra nada (achado no ensaio com a planilha da Rita).
  As funções de contraste saíram do teste para `app/piloto.py` (uma fonte só).
- **Marca antiga achada e corrigida:** o aviso de privacidade padrão dizia "plataforma Rental
  Desk" (vale para imobiliárias novas; versões já publicadas são imutáveis), o assunto do e-mail
  de alertas dizia "[Rental Desk]" e o remetente padrão era "rental-desk-ai". Agora "Assistente
  Certo".
- **Validação visual:** Operador → Imobiliária (com e sem a troca aberta), Agenda, Início,
  Passagens e login em 1440 px claro e escuro e 390 px, sem estouro de largura nem erro de
  console. Espaçamento do bloco do número ajustado (`.pilha`). `imagens/prototipo/` não está no
  repositório: a comparação com o protótipo fica para quem tem os arquivos.
- **Fica de fora:** o fluxo do gestor em Canais continua sem gravar o WABA; vincular por
  Embedded Signup direto no painel do operador.

## D091 · Página inicial pública na raiz `/`

- **Contexto:** `GET /` levava direto ao login (ou ao painel, com sessão). O link que vai no
  WhatsApp para as imobiliárias do piloto precisa explicar o produto antes do login, com prévia
  de compartilhamento. Pedido do produto (09/12/2026): foco em imobiliárias, sem preço.
- **Decisão:** `GET /` renderiza `landing.html` (casca `_publico.html`, design system Maré, claro e
  escuro): barra com a marca (`marca()`) e o botão principal, chamada com título e subtítulo
  pedidos pelo produto, três pilares (atendimento com o catálogo, agenda com Google Agenda,
  passagem ao corretor) e o rodapé oficial com Ajuda, Termos, Privacidade e Status. Sem sessão
  ativa os botões dizem "Entrar no painel" (`/login`); com sessão ativa, "Ir para o painel" e
  levam à entrada de cada papel (`home_for`: gestor `/painel`, corretor `/painel/passagens`,
  operador `/operador`). A página continua aberta para quem está logado. `/login` não muda e
  ganhou "Conheça o Assistente Certo" de volta para `/`.
- **Prévia (`og:*`):** a da `_publico.html`, com título e descrição próprios, mais `og:url`,
  `<link rel="canonical">` e `meta description`, todos absolutos via `url_absoluta`
  (`PUBLIC_BASE_URL`; em produção, o domínio do produto). `_publico.html` ganhou os blocos
  `og_descricao` e `og_extra`; as outras páginas públicas ficam como estavam.
- **Identidade (revisão pedida pelo produto, 09/12/2026):** a primeira versão saiu com cara de
  modelo genérico (hero centrado, cartões arredondados com ícone em quadrado pastel, só o azul).
  A página passou a usar a paleta inteira do manual, ligada ao litoral de Bertioga: mar
  (`#1f5a6e`), mata (`#3d6a2c`), areia (`#efe6d4`/`#c9a46a`), praia (`#e0b356`), terra
  (`#a65a3a`) e concha (`#fffdf8`), em tokens `--l-*` com versão escura. Também:
  - faixa com a paisagem (Serra do Mar, mata, praia e mar) em SVG estático de dia e de noite
    (`static/landing/`, só `fill`, nada de estilo);
  - títulos com serifa de sistema (Iowan/Palatino/Georgia: nada a baixar), cantos discretos,
    bordas visíveis e uma sombra chapada, para um ar de sistema sóbrio e não de app genérico;
  - no lugar de ilustração, uma passagem do painel montada com as classes reais (`.passagem`),
    com dados de exemplo e legenda;
  - seções "Como funciona no dia a dia" (4 passos) e "Feito para a imobiliária confiar"
    (WhatsApp oficial, valores do catálogo, dados no Brasil e LGPD, o corretor decide), pensadas
    para o dono de imobiliária mais conservador. Tudo que se afirma ali é verdade no produto.
  - O nome na barra segue o logotipo (sem serifa), com "Certo" no mar, como no manual.
- **CSP e acessibilidade:** nada embutido; estilos em `painel.css` (classes `.topo-landing`,
  `.landing*`, `.pilar*`, `.passo-num`); contraste AA dos pares `--l-*` nos dois temas coberto
  por `test_landing_colors_are_aa`; botões e links com alvo de 44 px.
- **Testes que mudaram:** quatro testes usavam `GET /` como sonda de sessão (esperavam
  redirecionamento); passaram a sondar `/painel` ou `/operador`, que mantêm o comportamento.
- **Cuidados com o texto:** o terceiro pilar não promete a pausa automática quando a equipe
  responde pelo celular: ela depende de `WHATSAPP_ECHO_MUTE=true`, que só se liga depois da
  verificação de coexistência (D087/D090). Diz que "a equipe pode assumir a conversa a qualquer
  momento" (Assumir na passagem, no painel). O primeiro cita venda, locação e temporada (as três modalidades atendidas).
- **Alternativas descartadas:** landing em domínio ou app à parte (mais um deploy para manter);
  manter `/` redirecionando e criar `/sobre` (o link principal precisa ser o mais curto).
- **Fica de fora:** formulário de contato ou de demonstração; tabela de preços; página por
  segmento (M12).

## D092 · Página inicial voltada à temporada, sem cara de modelo gerado

- **Contexto:** a página de D091 tinha texto e padrões visuais de landing gerada (duas listas
  numeradas seguidas repetindo atendimento, agenda e passagem; títulos-rótulo como "sem atrito";
  borda lateral de acento; três colunas com borda colorida; sombra deslocada; paisagem decorativa
  de até 240 px; cinco cores e quatro fundos alternados) e falava a língua da venda (visita,
  corretor, plantão) para um público que aluga por diária. Revisão pedida pelo produto
  (10/12/2026), com diagnóstico e texto aprovados antes do código.
- **Decisão (texto):** público principal são imobiliárias de aluguel por temporada; hero curto
  ("Seu WhatsApp respondendo hóspede às 23h de sábado."); uma seção "Como funciona" com 4 passos
  no lugar dos pilares e dos passos; "Para quem é" em prosa; confiança enxuta; seis perguntas
  frequentes em `<details>` com respostas de `/ajuda` e do SPEC; título e `og:title` iguais;
  description no `LANDING_SUBTITLE` (só o texto da constante mudou). Frases de até ~18 palavras,
  situações em vez de atributos, vocabulário da temporada, nada de número ou depoimento inventado.
- **O que o texto não promete** (o teste barra): pausa quando a equipe responde pelo celular
  (depende de `WHATSAPP_ECHO_MUTE`, D087/D090); pré-reserva, bloqueio de datas e sinal (o
  assistente não confirma reserva nem cobra sinal, SPEC seção 1); passagem automática quando
  falta um dado (RF09: "vou confirmar" e pendência no resumo).
- **Decisão (visual):** duas cores de fundo (concha e areia) e uma faixa mar para a confiança; o
  mar é a única cor de destaque; mata só no mock, como cor de estado. Saem `--l-serifa`,
  `--l-terra`, `--l-praia`, `.pilar*`, `.landing-pilares`, `.landing-concha`, `.landing-paisagem`
  e os SVGs de `static/landing/` (sem substituto), as faixas amarelas de 3 px, a borda lateral do
  selo e a sombra deslocada (agora `--sombra-1`). Um só padrão de numeração (número simples em
  `--suave`). Marca inteira na cor do texto. No topo, em até 24 rem, o botão mostra só "Entrar"
  (nome completo no `aria-label`), o que acaba com o estouro de largura em 360 px.
- **Tipografia:** caminho (b), a sans de sistema em peso 600 com `letter-spacing: -.015em`,
  `text-wrap: balance` nos títulos e `pretty` nos parágrafos, 60ch de largura. Alternativa
  descartada: auto-hospedar uma serifa (Source Serif 4) só para títulos; seria mais um arquivo e
  uma licença a manter, por pouco ganho.
- **Mock do hero:** a conversa no WhatsApp em cima (`.fala`) e o cartão da equipe embaixo
  (`.passagem`). O balão do assistente repete o cartão que o código monta (`render.py`: nome,
  código, capacidade, estimativa e `LEGAL_NOTICE`), porque o hóspede vê o código; o cartão da
  equipe não mostra código nem visita e traz o estado "Quer fechar". O teste de "sem preço"
  ignora só o mock, onde está a diária fictícia.
- **Contato comercial:** a página não tem "Falar com a gente" porque ainda não há e-mail,
  WhatsApp comercial nem CNPJ definidos; o rodapé traz a razão social (DANZEROUM TECNOLOGIA DA
  INFORMACAO LTDA - ME). Com os dados, o topo e o fecho ganham o botão e o rodapé o contato.
  Botão sem destino ou marcador no HTML seria "TODO" no caminho do cliente.
- **Fica fora do escopo:** `base.html` acrescenta " · Assistente Certo" a todo `<title>`, por isso
  a marca vai no fim do título e do `og:title` (iguais), e não no começo.


## D093 · Processos do atendimento documentados em BPMN

- **Contexto:** pedido do produto (10/12/2026) de ver o atendimento inteiro em BPMN, da primeira
  mensagem do hóspede até a imobiliária, com subprocessos e entradas e saídas, incluindo a
  conversa que fica parada depois da resposta. Não havia mapa de processo no repositório.
- **Decisão:** análise em `docs/processos/ANALISE.md` (lida do código, não do SPEC) e nove modelos
  BPMN 2.0 em `docs/processos/bpmn/`: o nível 0 de ponta a ponta com os subprocessos recolhidos e
  um arquivo por subprocesso. Os modelos são escritos em código (`docs/processos/fonte/`) e
  gerados com a biblioteca `danzeroum/bpmn`, que valida, faz lint e checa soundness a cada
  geração; as imagens saem do visualizador da mesma biblioteca pelo bpmnPlay.
- **Por que gerar em vez de desenhar:** o XML fica revisável em diff, as posições seguem uma
  grade, e a validação roda toda vez. A biblioteca exporta um processo por documento, por isso
  cada subprocesso tem o seu arquivo.
- **Sem dependência nova no produto:** o gerador não entra no `pyproject`, no Docker nem no CI;
  roda só quando os processos mudam, com `BPMN_LIB` apontando para a biblioteca compilada.
- **Alternativas:** bpmn-js ou Camunda Modeler (desenho à mão, sem validação no repositório);
  Mermaid (não é BPMN).


## D094 · Página pública /fluxo com os processos em BPMN explicados

- **Contexto:** pedido do produto (10/12/2026) de uma página em `assistentecerto.com/fluxo` que
  explique os nove modelos da D093 a quem nunca viu BPMN (o dono de imobiliária), com os desenhos
  originais abertos em tela grande e a explicação de cada fluxo e de como foi feito, seguindo as
  ideias do "Prompt Universal de Página Educativa Autoexplicativa" (THEI).
- **Decisão:** rota pública `GET /fluxo` em `app/web/routes_public.py`, template
  `public/fluxo.html` sobre `_publico.html` (mesmo rodapé e prévia `og:*`), com `static/fluxo.css`
  e `static/fluxo.js` próprios. Do prompt ficaram: barra de progresso da leitura, sumário com
  seção ativa e progresso guardado no navegador, trilhas de leitura, atalhos de teclado, tema
  claro/escuro escolhido pela pessoa (`localStorage.theme`, padrão do sistema), metáfora única
  (linha de metrô), "Em uma frase" no fim de cada seção, glossário com definição ao passar o mouse,
  quiz, flashcards, simulador de situações, matriz de participação, FAQ, impressão e movimento
  reduzido.
- **Os originais:** cada fluxo mostra o SVG desenhado pelo visualizador da biblioteca BPMN (vetor,
  dá zoom sem perder nitidez) e oferece o `.bpmn` para baixar. O visor em tela grande tem zoom,
  arraste e pinça, e leva o desenho até as peças de cada passo, destacadas a partir das caixas do
  próprio diagrama (`diagramas.json`, gerado por `docs/processos/fonte/pagina.mjs`).
- **Partes divididas em vez de arquivo único:** o prompt pede um HTML autossuficiente, mas a CSP do
  site (`script-src 'self'; style-src 'self'`) proíbe script e estilo embutidos; por isso CSS e JS
  vão em arquivos, e o JS só ajusta posição e transformação pelo CSSOM.
- **Conteúdo:** tirado de `docs/processos/ANALISE.md`; não promete o que o produto não faz (o
  silêncio pelo eco do app só com a opção ligada, D087/D090; visita só confirmada pelo corretor;
  dois prazos que dependem da configuração aparecem sem número). O exemplo guiado é marcado como
  ilustrativo.
- **Sem dependência nova:** JavaScript sem biblioteca. Os arquivos de `static/fluxo/` são gerados
  e versionados (cerca de 600 KB), porque o produto não roda Node.
- **Alternativas:** PNG em vez de SVG (pesado e borra no zoom); bpmn-js para desenhar o `.bpmn` no
  navegador (dependência grande e desenho diferente do da biblioteca); página fora do app, num
  site estático (perde o rodapé, a CSP e os testes do resto do site).

## D095 · Arquitetura de processos em níveis (0 a 3), com códigos, [+] e regras em DMN

- **Contexto:** pedido do produto (11/12/2026) de aplicar ao Assistente Certo a pirâmide de
  arquitetura de processos usada em outra discussão (nível 0 cadeia de valor, 1 ponta a ponta,
  2 subprocessos, 3 instruções e regras), com código hierárquico, subprocesso recolhido como link
  para o nível de baixo, regra de negócio separada do fluxo (DMN) e matriz de interfaces. Os nove
  modelos da D093 eram um nível 1 e oito subprocessos sem código, e as regras dos portões, do motor,
  do escalonamento e da retenção estavam desenhadas como cadeias de gateways ou só em notas.
- **Decisão:** catálogo único em `docs/processos/fonte/catalogo.mjs`, de onde saem as pastas, o
  `CATALOGO.md` e o índice da página `/fluxo`.
  - Nível 0 `AC-00`: blocos AC-01 implantar, AC-02 atender, AC-03 medir (principais) e AC-04
    proteger os dados (apoio).
  - Nível 1: `AC-02` (o antigo 00) e `AC-04`, novo.
  - Nível 2: `AC-02.1` a `AC-02.8` (os antigos 01 a 08), `AC-04.1` limpeza de dados e `AC-04.2`
    exclusão a pedido do titular. A retenção e a exclusão saíram do antigo 08, que passa a ser só
    a conversa parada: não dependem de uma conversa parar e rodam todo dia e a pedido.
  - Nível 3: `AC-02.3.1` buscar e cotar (instrução de trabalho tirada de `search.py` e
    `pricing.py`) e quatro tabelas DMN 1.3: `DMN-02.2` portões, `DMN-02.3` próxima ação,
    `DMN-02.5` escalonamento e `DMN-04.1` retenção por contato.
  - Pastas espelham a hierarquia (`00-cadeia-de-valor/`, `02-atender-o-hospede/`,
    `04-proteger-os-dados/`), com o PNG ao lado de cada `.bpmn`.
  - As etapas recolhidas viram *call activity* com `calledElement` = código; as decisões viram
    *business rule task* com `decisionRef` = código da tabela. O gerador falha se uma caixa [+] ou
    uma regra apontar para fora do catálogo ou se um filho não for alcançado pelo pai.
- **AC-01 e AC-03 sem desenho:** entram na cadeia de valor como blocos marcados "sem modelo próprio
  nesta versão", porque implantação (assistente do painel, RF28) e medição (relatório semanal,
  RF18) não foram modeladas na D093. Desenhá-los é trabalho à parte; nada foi inventado.
- **As tabelas não são executadas:** resumem o código (`processor.py`, `decision.py`,
  `engine.py`, `handoffs.py`, `retention.py`), que continua sendo a fonte da verdade; cada tabela
  diz a sua fonte. Executar DMN no produto seria mudar o motor, fora do pedido.
- **Página /fluxo:** nova seção "Os 4 níveis" (pirâmide, AC-00 e a matriz de interfaces), "AC-04 ·
  Proteção dos dados" e "Nível 3" (AC-02.3.1 e as quatro tabelas, desenhadas a partir de
  `static/fluxo/arquitetura.json`, que a rota lê uma vez). Os arquivos mudaram de nome
  (`AC-02.1-…`), e o visor abre os 14 desenhos.
- **Sem dependência nova:** o pacote DMN já faz parte da biblioteca `danzeroum/bpmn`.
- **Alternativas:** manter a numeração 00 a 08 e só acrescentar níveis (o código não diria o nível
  nem o pai); desenhar as regras como gateways encadeados (o desenho cresce a cada regra e mistura
  fluxo com regra); DMN executado pelo produto (muda o motor de decisão, risco sem pedido);
  inventar desenhos para AC-01 e AC-03 sem a análise (regra de negócio sem fonte).


## D096 · Paleta Farol: navy de estrutura, terracota de marca e estados bem separados

- **Contexto:** pedido do produto (11/12/2026). A paleta Maré (D070, revista na D092) é limpa, mas
  tem cara de SaaS genérico e não carrega a identidade da BuildToValue, a holding de produtos de
  software e governança (razão social DANZEROUM TECNOLOGIA DA INFORMACAO LTDA - ME). A proposta que
  circulou fora do repositório como "D097" levava a terracota do pacote Danzeroum para as telas
  como acento e mantinha o logo nas cores Maré. Como acento, a terracota (#b3470f) fica a ΔE 14,8 do
  erro da Maré (#a63a24) e, no escuro, encosta no âmbar de alerta, e o logo continuaria em mar,
  musgo e dourado: duas paletas no mesmo painel. Esta decisão substitui aquela proposta; a
  numeração segue a `main` (D095 → D096).
- **Decisão (proporção 60/30/10):**
  - **Base neutra (maior área):** fundo `#f6f4ef` / `#121a29`, superfície `#ffffff` / `#19233a`,
    texto `#161d2b` / `#eeebe5`, bordas precisas (`--borda-forte` `#827c72` / `#6c7891`, 3,5:1 e
    3,1:1 no pior fundo). Raios menores (`--r-md` 8 px, `--r-lg` 10 px), para um ar mais sóbrio.
  - **Estrutura (navy):** `--acento` `#22304a` / `#a8bbdf` em botões principais, links e foco; a
    barra lateral do painel e o topo do operador ficam navy nos dois temas (`--lateral-*`); a faixa
    de confiança e a barra do mock da página inicial também. As áreas de leitura do dia a dia
    continuam na base neutra.
  - **Marca (terracota):** `--marca` `#bd4e1c`, `--marca-texto` `#b3470f` / `#e8772f` e
    `--cta-publico`. Só no marcador do item ativo (lateral e topo do operador), na chamada
    principal do topo da página inicial e na pessoa do símbolo. Nunca em estado (teste
    `test_brand_color_is_not_used_as_a_state`).
  - **Estados:** ok verde contido `#2c6a4a` / `#7cc79f`; alerta ocre fechado `#8a5a00` /
    `#e0b356`; erro carmim fechado `#b4233f` / `#f2839a`. Distâncias (ΔE CIE76) conferidas em teste
    (mínimo 25): marca × erro 33,8 / 50,4; marca × alerta 28,1 / 35,8; erro × alerta 52,9 / 60,3.
  - Os nomes dos tokens não mudaram; os novos (`--marca*`, `--cta-publico*`, `--lateral-*`,
    `--fala-equipe`) só acrescentam. O bloco `--l-*` da página inicial aponta para a Farol.
- **Componentes que mudaram junto:** barra lateral (fundo navy, rótulos de grupo em mono, item
  ativo com marcador terracota de 3 px, contagem clara, "Sair" claro), símbolo da lateral sempre na
  versão escura (`marca(30, "escuro")`); passagem com espera longa ganha borda de 2 px em
  `--alerta`; botões de desfecho sem quebra de linha; topo do operador nos tokens da lateral;
  `fluxo.css` (tema escolhido e linhas do metrô) e a casca do kit de demonstração na Farol. O
  celular simulado do demo e do simulador mantém as cores de app de mensagem (D070).
- **Marca:** o desenho, a proporção 97 × 91 e o significado do símbolo ficam (D088). As cores
  acompanham os tokens, como o manual já amarrava: balão `--acento`, confere `--ok`, pessoa da
  equipe em `--marca` (antes dourado). Recoloridos os 15 SVG de `static/marca/` e regerados os
  PNG, o `favicon.ico`, os ícones de app e a `og-image.png` (título da página e um cartão de
  passagem fiel ao painel). `marca.html` ganhou a seção "Assinatura e endosso".
- **Arquitetura de marca:** o Assistente Certo é o protagonista nas telas públicas, no painel e nos
  materiais do cliente, sem jargão de ISO ou GDPR para o dono da imobiliária. A BuildToValue
  assina discretamente: "Assistente Certo · um produto BuildToValue" no rodapé das páginas
  públicas e na documentação, com a razão social abaixo onde há dados da empresa. Nenhuma
  assinatura no painel; no WhatsApp do hóspede, o perfil e a voz são da imobiliária.
- **Página inicial (mock):** visto do WhatsApp da imobiliária, o hóspede fica à esquerda e o que a
  imobiliária envia, à direita (CSS só do mock; a tela de conversa do operador não mudou). Os
  textos agora são os que o produto monta: o balão do assistente segue `render.py` com as datas
  completas; o cartão da equipe segue `_handoff_card.html` para uma passagem aberta vista pelo
  corretor (resumo de `summary_text`, motivo de `reason_label`, valor de `option_estimate`, o aviso
  do cartão e só o botão Assumir, sem telefone). Isso revê a simplificação da D092, que tirava o
  código do imóvel do cartão: o cartão real mostra o código. O teste compara o mock com essas
  funções. Nada de bloqueio de datas, sinal ou pausa pelo celular (`WHATSAPP_ECHO_MUTE`).
- **Tipografia:** sem fonte externa; títulos na sans do sistema em peso 600 com
  `letter-spacing: -.015em` (D092) e rótulos curtos em `--fonte-mono` do sistema, caixa alta.
- **Testes:** `test_painel_acessibilidade.py` cobre os pares novos (marca, chamada pública, lateral,
  balão do mock) nos dois temas, a distância entre marca e estados e a ausência da terracota em
  selos, avisos e contagens; `app/piloto.py` fixa o novo `--borda-forte`.
- **Alternativas descartadas:** terracota como acento do painel (a "D097" de fora do repositório:
  apaga a leitura dos estados); manter a Maré (não representa a empresa); trocar o desenho do logo
  (perde o significado documentado na D088); IBM Plex auto-hospedada (mais arquivos e licença a
  manter; a sans do sistema em 600 resolve, como na D092).
- **Fica de fora:** tema dos desenhos BPMN gerados (`static/fluxo/*.svg` e `docs/processos/*.png`
  vêm da biblioteca `danzeroum/bpmn`); ordenar a lista de passagens pela espera; as peças de
  LinkedIn e proposta comercial.

## D097 · Arquivar imobiliária e filtro "Ativas" na tela Saúde

- **Contexto:** a tela Saúde e a gestão do operador misturavam imobiliárias atendendo com as que
  estão suspensas e as de contrato encerrado, o que atrapalha o dia a dia.
- **Escolha:** novo valor `archived` em `tenant.status` (CHECK atualizado) e coluna
  `tenant.archived_at` (migração 0023, reversível: no downgrade as arquivadas voltam a
  `suspended`). Só se arquiva uma imobiliária **já suspensa**; desarquivar a devolve à suspensão
  e reativar segue a regra de sempre (D084), com `status_before_suspension` preservado. Arquivada
  tem o mesmo isolamento da suspensa, centralizado em `lifecycle.OUT_OF_SERVICE`: o processador
  não atende (webhooks continuam gravando a mensagem, como na suspensa), webchat devolve 503, o
  scheduler não visita (iCal, planilha), avisos de escalonamento e lembretes de visita não saem e
  o painel dela fica só para consulta. A trava `tenant_suspension_guard` do banco passa a exigir
  operador também para entrar e sair de `archived`. Mensagens, trilha e dados ficam intactos;
  cada ato grava `tenant_archived` / `tenant_unarchived` com motivo mascarado.
- **Tela Saúde:** abas `?filtro=ativas` (padrão; inclui implantação e sombra), `suspensas`
  (suspensas e arquivadas, com selos âmbar e azul) e `todas`, cada uma com sua contagem; valor
  desconhecido cai em `ativas`. Estado vazio explica e aponta a outra aba.
- **Alternativas:** arquivar direto de qualquer situação (esconde sem passo de suspensão e perde
  o `status_before_suspension`); coluna booleana `archived` separada do status (cada consulta
  teria de checar dois campos); excluir a imobiliária (proibido: guarda legal da trilha).

## D098 · API do app móvel da equipe (`/api/v1/app/*`) — Fase 0 do backend

- **Contexto:** o app Flutter da equipe (`mobile/`, gestor e corretor) precisa de uma API própria:
  o painel é HTML com sessão por cookie e CSRF, o app precisa de JSON, Bearer e tempo real. O
  contrato está em `mobile/docs/contrato-api.md`. Regra de ouro: **nenhuma regra de negócio
  nova** e o painel sem mudança de comportamento; as rotas chamam os mesmos serviços de domínio
  (passagens, visitas, bloqueios, equipe, respostas), só extraídos para serem chamados de dois
  lugares (`workers/team.py`, `workers/handoff_views.py`, `responder.deliver_reply`,
  `AuthService.verify_password_login` / `verify_user_totp`).
- **Decisões fechadas com o dono do produto:**
  1. Imobiliária em `onboarding` ou `shadow` **não envia** pelo app: `409 TENANT_NOT_ACTIVE`
     (ler, assumir e marcar desfecho seguem possíveis). `suspended`/`archived` (D097): toda
     escrita dá `403 TENANT_OUT_OF_SERVICE`, exceto sair (`/auth/logout`).
  2. PARAR (opt-out): vale a regra do painel, que é a mais restritiva: nada sai para quem pediu
     PARAR, nem texto nem modelo aprovado (`409 CONFLICT` com a explicação). O `demo_server.dart`
     do app foi alinhado a isso.
  3. `duty_status = pausa` (coluna nova em `tenant_member`, padrão `online`) só tira a pessoa dos
     avisos de passagem nova (`brokers_on_duty`) e do push; visitas e passagens já dela seguem.
  4. Access token JWT de **15 min**; refresh **rotativo de 30 dias** no formato
     `<tenant_id>.<segredo>`, com só o hash no banco (`app_session`, família por `family_id`).
     Refresh antigo reapresentado = roubo provável: a família inteira é revogada
     (`REFRESH_REUSED`).
  5. Revogação **imediata**: toda requisição confere `app_session.revoked_at` da família (não só
     a assinatura do JWT); o SSE reconfere a cada ping e fecha ao receber `sessao.revogada`.
     Gestor revoga pelo app (`POST /equipe/{id}/sessoes/revogar`); remover da equipe revoga
     sessões e apaga os aparelhos.
     **Adendo D103:** encerrar as sessões (app ou painel) também apaga os aparelhos de push da
     pessoa naquela imobiliária; replay e saída apagam quando não sobra sessão ativa ali.
- **Login em 3 etapas:** senha (mesma verificação e mesmo bloqueio por IP/conta do painel) →
  `mfa_token` (5 min) → código TOTP (mesmo verificador e limite do painel) → par de tokens, ou
  `choice_token` (5 min) quando a pessoa está em mais de uma imobiliária. Operador recebe
  `403 OPERATOR_NOT_ALLOWED`; quem ainda não cadastrou o autenticador é mandado ao painel. Claims
  `sub`, `tid`, `role`, `sid` (família), `aud`, `iss`, `exp`.
- **JWT sem dependência nova:** HS256 com `hmac`/`hashlib` da biblioteca padrão
  (`app/core/app_tokens.py`), audiences separadas para access, MFA e escolha. Segredo em
  `APP_JWT_SECRET` (obrigatório em produção, ≥ 32 caracteres); fora de produção, derivado do
  `SECRET_KEY` por HMAC com rótulo próprio. Emissor em `APP_JWT_ISSUER`. Alternativa recusada:
  PyJWT/python-jose (mais uma dependência para um único algoritmo que controlamos).
- **Banco (migração 0024, reversível, FORCE RLS):** `app_session` e `app_device` (token do push
  cifrado com o keyring, contexto `app_device:<tenant>`, mais hash para busca),
  `tenant_member.duty_status`, `message.client_id` com índice único parcial por tenant
  (idempotência do envio) e `block.note` (observação do bloqueio feito no app; fica no bloqueio,
  não na trilha imutável). Tudo pelo papel `rentaldesk_app`, sem BYPASSRLS.
- **Envio pelo app:** mesmo caminho do painel (`deliver_reply`), com `origin = panel` e
  `via = app` na trilha; `client_id` garante que repetir o envio devolve a mesma mensagem, com
  trava curta no Redis contra duplo toque. Janela de 24 h do WhatsApp conferida no servidor
  (fecha em 24 h exatas). Fora da janela, só modelo aprovado (`retomada_atendimento`,
  `retomada_visita`, parâmetro = nome da imobiliária). Falha do canal grava a mensagem como
  `failed` com motivo mascarado. Ficha do imóvel só por `render_brief` (Jinja) no servidor, enviada
  como texto. Número do simulador nunca sai para a Meta (status `simulated`), inclusive modelo.
- **Assumir:** mesmo `HandoffService.assume`, atômico; silencia o assistente por
  `human_takeover_minutes` (D087). Quem perde a corrida recebe `409 HANDOFF_ALREADY_ASSUMED` com o
  nome de quem assumiu, inclusive o corretor (que não veria mais a passagem). Não cria mensagem de
  sistema na conversa (o painel também não cria); fica a trilha `handoff_assumed`.
- **Visibilidade:** corretor vê passagens abertas e as dele; conversa só se assumiu; visitas só
  as dele. Gestor vê tudo. Mesma regra no REST e no SSE (`app/domain/app_rules.py`).
- **Tempo real:** eventos publicados **depois do commit** (`after_commit` da sessão) no canal
  Redis `app:events:<tenant_id>`, de qualquer processo (web, worker, scheduler). `GET /stream`
  (SSE) com `: ping` a cada 20 s, filtro por papel e duração máxima de 15 min (o app reconecta com
  o token renovado). Eventos levam só ids, nunca nome, telefone ou texto. No Caddy, a rota tem
  `flush_interval -1` e fica fora da compressão.
- **Push:** `PushSender` (`FcmPushSender` pela API HTTP v1 com conta de serviço,
  `FakePushSender` nos testes e enquanto não há conta). Vai só para quem está `online`:
  `passagem.criada` para a equipe; `mensagem.nova` do cliente para gestores e quem assumiu.
  Título e corpo fixos, dados `{type, conversation_id}`. Token recusado pelo FCM apaga o
  aparelho. Env: `PUSH_PROVIDER` (`fake`|`fcm`), `FCM_PROJECT_ID`, `FCM_CREDENTIALS_FILE`.
- **Erros:** envelope `{"error": {"code", "message"}}` só nas rotas `/api/v1/app/*`, com os
  códigos do contrato; o painel mantém suas páginas de erro. `tests/integration/test_app_contrato.py`
  confere rotas, códigos e formatos do documento contra a API real.
- **Pendências humanas:** contas Apple Developer, Google Play e projeto Firebase (para o FCM);
  aprovação na Meta dos modelos `retomada_atendimento` e `retomada_visita` (ver
  `docs/runbook.md`, seção do app móvel).
- **Alternativas:** reaproveitar a sessão por cookie do painel no app (sem refresh rotativo, CSRF
  em app nativo, revogação por aparelho ruim); WebSocket em vez de SSE (bidirecional sem
  necessidade, mais difícil atrás do Caddy e no mobile); polling (atraso e bateria).

## D099 · Push real (FCM HTTP v1) com fallback seguro e higiene de tokens

- **Contexto:** a Fase 0 (D098) deixou o envio FCM pronto, mas com `PUSH_PROVIDER=fcm` mal
  configurado o servidor caía calado no fake (a equipe só descobriria no piloto), o app não
  tinha cliente Firebase, e a regra de plantão do push cortava em pausa também os avisos da
  conversa e da visita da própria pessoa, contrariando a decisão fechada "a pausa só tira dos
  alertas de passagem nova". O `check-piloto` não olhava a camada do app.
- **Opção escolhida:**
  - **Servidor:** `FcmPushSender` com cliente HTTP injetável e reaproveitado, timeouts curtos
    (5 s, conexão 3 s), access token OAuth2 em cache com renovação 5 min antes de vencer e um
    único pedido para envios simultâneos; 401 descarta o token em cache. `PUSH_PROVIDER=fcm` com
    `FCM_PROJECT_ID` vazio ou arquivo ausente/ilegível/inválido **não sobe**
    (`PushConfigError`); `fake` continua o padrão. A conta de serviço fica em
    `deploy/secrets/fcm.json`, montada só leitura em `/run/secrets/push`.
  - **Conteúdo:** `PushMessage` recusa na criação qualquer chave fora de `type`,
    `conversation_id`, `handoff_id` e `visit_id`, e id que não seja UUID. `passagem.criada`
    passa a levar `handoff_id`. Mantido `type` (e não `event_type`) para casar com o SSE.
  - **Quem recebe:** passagem nova só para quem está `online`; mensagem do cliente para quem
    assumiu a conversa (mesmo em pausa) e gestores online; visita confirmada (novo) para o
    corretor dono (mesmo em pausa) e gestores online, menos quem confirmou.
  - **Higiene:** `UNREGISTERED`, `SENDER_ID_MISMATCH` e `INVALID_ARGUMENT` **apontando o campo
    `message.token`** apagam o aparelho na sessão RLS da imobiliária (papel da aplicação, sem
    `BYPASSRLS`). `INVALID_ARGUMENT` sobre outro campo é erro nosso de payload e não apaga nada
    (apagar todos os aparelhos por um bug seria pior). Log sem o token.
  - **Logout:** `DELETE /api/v1/app/devices` com o token no corpo (fora do log de acesso), com
    auditoria `app_device_removed`; a forma antiga com o token no caminho fica para apps já
    instalados.
  - **App:** `firebase_core` + `firebase_messaging` (dependências nativas, registradas aqui).
    Firebase só com `--dart-define=PUSH_FCM=true` **e** a configuração nativa no build
    (`google-services.json` aplica o plugin Gradle só se existir; `GoogleService-Info.plist` é
    copiado por uma fase de script opcional do Xcode); faltando qualquer um, demonstração ou
    testes: `NoPushService`. O Firebase fica atrás de `MessagingPort` (testável sem plugin).
    Permissão pedida logo depois do login; troca de token reenviada; toque guardado até haver
    sessão e o PIN estar desbloqueado.
  - **Token clássico:** o firebase_messaging 17 marcou `getToken`/`onTokenRefresh` como
    obsoletos em favor do registro por FID (`register`/`onRegistered`). O FID não é o alvo
    `message.token` que o servidor usa; a migração exige mudar os dois lados juntos e fica para
    quando o envio por FID estiver documentado e testado. Até lá, uso explícito com
    `ignore: deprecated_member_use`.
  - **Operação:** `check-piloto` ganhou variáveis do app (só presença), push, 0024 com FORCE RLS
    e papel sem BYPASSRLS, `/api/v1/app/auth/me` em 401 no envelope, Redis pub/sub de ida e volta
    e o Caddyfile em uso (`flush_interval -1` no SSE, fora da compressão).
  - **Teste do backup:** `scripts/test-deps-local.sh` define a senha de teste do superusuário
    (igual ao `docker-compose.test.yml`), que `tests/system/test_backup_restore.py` usa.
- **Alternativas:** inicializar o Firebase por `FirebaseOptions` vindas de `--dart-define`
  (dispensa os arquivos nativos, mas espalha ids do projeto em parâmetros de build e foge do
  caminho documentado do Firebase); `firebase_options.dart` gerado pelo `flutterfire configure`
  (arquivo ignorado pelo Git: importá-lo quebraria o build de quem não o tem); seguir no fake
  quando o `fcm` está mal configurado (esconde o problema até o piloto); apagar o aparelho em
  qualquer `INVALID_ARGUMENT` (um payload errado apagaria todos).

## D100 · Chat embutido no painel: conversa e resposta pelo navegador, com a mesma mesa do app

- **Problema:** no painel, `gestor` e `corretor` só viam a fila e marcavam o desfecho; para ler
  a conversa e responder precisavam do app móvel (D098) ou do WhatsApp. Duplicar as regras do
  app nas rotas do painel abriria espaço para as duas portas divergirem (janela de 24 h, PARAR,
  fichas, idempotência, trilha).
- **Escolha:** uma só **mesa de conversa** em `app/workers/conversation_desk.py` (`Desk`), com
  as regras extraídas de `app/api/app/passagens.py` sem mudar o comportamento do app (a suíte do
  app passou igual antes e depois). As duas portas só traduzem entrada e recusa:
  - `/api/v1/app/*` (Bearer) converte o `DeskError` no envelope do contrato;
  - `/painel/*` (cookie + CSRF) mostra a recusa na própria conversa, com o HTTP do contrato
    (403, 409 ou 422) e o rascunho preservado, ou na página de erro sem JS.
  - As regras puras continuam em `app/domain/app_rules.py` (`reply_denied`, `freeform_denied`,
    `can_see_*`, `refusal`); as mensagens de recusa ficaram neutras ("envio ao cliente", não
    "envio pelo app"), servindo às duas telas.
  - Trilha com a porta: `panel_message_sent`, `panel_template_sent`,
    `panel_property_card_sent`, `handoff_reassigned` com `via=panel`. O app continua com os
    nomes `app_*`.
- **Rotas novas do painel** (`app/web/routes_conversa.py`):
  - `GET /painel/passagens/{id}` (layout dividido com a conversa aberta);
  - `GET /painel/passagens/fila` e `/painel/passagens/{id}/conversa` (pedaços para o tempo real);
  - `GET /painel/conversas/{id}/linha` e `/painel/conversas/{id}/imoveis` (busca rápida por
    código ou bairro);
  - `POST /painel/conversas/{id}/mensagens`, `/modelo` e `/ficha`, e
    `POST /painel/passagens/{id}/reatribuir` (só gestor);
  - `GET /painel/stream` (SSE).
  - Assumir, desfecho e "Devolver para a IA" continuam nas rotas de sempre, agora pela mesa.
- **Mudanças de comportamento no painel, pela paridade com o app (decisão fechada do produto):**
  - **Assumir pelo painel** passa a silenciar o assistente pelo tempo escolhido pela imobiliária
    (`human_takeover_minutes`), e não mais 24 h fixas. Isso revisa a frase de D087 ("Assumir
    pelo painel continua com as 24 h"); o "1" pelo WhatsApp continua com 24 h.
  - **Visibilidade (RBAC):** o corretor vê na fila só as passagens abertas e as que ele assumiu
    (antes via todas, sem contato). As contagens das abas (Abertas, Sem desfecho, Todas) seguem
    a mesma regra. Conversa (histórico) só com a passagem assumida por ele; a do colega dá 403.
  - **Desfecho:** passagem aberta dá 409 ("Assuma a passagem antes") e a encerrada com
    Fechou/Perdeu não muda mais (409), como no app.
  - **Conflito ao assumir** diz quem assumiu antes; passagem de outra imobiliária dá 404 (RLS),
    não 409. Quem chega atrasado recebe o cartão atual (sem telefone nem wa.me) com o aviso,
    mesmo sendo agora de colega: é a única exceção ao filtro da fila.
- **Tempo real no painel:** o laço SSE do app foi extraído para `app/workers/live_events.py`
  (assinatura de `app:events:<tenant_id>`, só os 6 tipos válidos, `: ping` a cada 20 s, filtro
  por papel com a mesma regra das rotas, assinatura aberta e fechada dentro do laço da
  requisição). `GET /painel/stream` usa a sessão por cookie e reconfere a cada ping se a sessão
  do painel continua ativa, na mesma imobiliária e (fora o suporte) na equipe. Ao sair, o stream
  manda `sessao.revogada` e fecha. A revogação de sessões do app não chega ao painel. A conexão
  dura no máximo 15 min e o `EventSource` do navegador reconecta sozinho; ao reconectar, a tela
  busca de novo a fila e a linha do tempo.
- **Caddy:** `handle /painel/stream` com `flush_interval -1` e fora da compressão, como a rota
  do app. `make check-piloto` (`app/piloto_app.check_caddyfile`) confere as duas rotas.
- **Interface:** Jinja + HTMX + `painel-conversa.js` (sem framework nem etapa de build), só com
  tokens de `painel.css` (paleta Farol). Tudo funciona sem JS por formulário e redirecionamento
  (PRG). O `client_id` vem no formulário gerado pelo servidor, então reenviar a página não
  duplica a mensagem. Com JS, Ctrl+Enter envia e a falha de rede avisa e mantém o texto.
- **Alternativas descartadas:**
  - chamar a API do app pelo navegador com Bearer: misturaria credenciais e exigiria guardar
    token no navegador;
  - WebSocket (mais peças no proxy sem necessidade);
  - polling do HTMX a cada N segundos (atraso e carga);
  - SPA (proibido pelo CLAUDE.md).

## D101 · Imagem no chat com LGPD (sem EXIF, retenção, acesso autenticado) e endereço privado do imóvel

> O pedido chamou esta decisão de "D099", mas D099 (push FCM) e D100 (chat no painel) já
> existiam; ela entra como **D101**.

- **Problema:** a equipe queria mandar foto ao cliente pela conversa (fachada, vista, planta)
  pelo app e pelo painel. Foto de celular carrega GPS, aparelho e data no EXIF; guardar e servir
  imagem abre risco de URL pública, cache no aparelho e retenção sem fim. A agenda de visitas só
  tinha bairro: o corretor precisava do endereço exato, que o cliente não pode receber antes da
  confirmação.
- **Escolha (decisões fechadas do produto):**
  - **Só a equipe envia imagem.** Imagem que chega do cliente continuava como antes (não era
    guardada). Tipos: `image/jpeg`, `image/png` e `image/webp`, até **5 MB**, conferidos pelos
    **magic bytes** (`app/domain/media.py`, puro). Extensão e `Content-Type` do envio são
    ignorados: um `.jpg` com HTML ou script dá **415** `MEDIA_UNSUPPORTED_TYPE`; acima do limite,
    **413** `MEDIA_TOO_LARGE` (exatos 5 MB passam).
  - **Sem metadados:** antes de gravar ou despachar, o servidor decodifica com Pillow (só os
    três formatos, bomba de descompressão vira erro, teto de 40 MP), aplica a orientação do EXIF
    e **reescreve só os pixels** (JPEG qualidade 88, PNG e WebP). EXIF (GPS, câmera, data), XMP,
    ICC e textos do PNG não sobrevivem; transparência sim. O arquivo que vai para a Meta, para o
    Telegram e para o disco é o mesmo, já limpo. Dependência nova: **Pillow 13**
    (`pillow>=13,<14`; a 12.x tem avisos de segurança corrigidos na 13.0), a biblioteca de imagem de referência em Python, com rodas prontas para a
    imagem Docker; alternativas: `exiftool` (binário externo e só remove, não valida) e
    remoção manual de segmentos (não cobre WebP/PNG nem bombas).
  - **Uma só regra de envio:** `Desk.send_image` (`app/workers/conversation_desk.py`), usada pelo
    app (`POST /api/v1/app/conversas/{id}/mensagens/imagem`, multipart `file`, `caption?`,
    `client_id`) e pelo painel (`POST /painel/conversas/{id}/imagem`, cookie + CSRF). Mesma
    ordem e mesmos códigos do texto:
    1. `client_id` repetido devolve a mesma mensagem;
    2. RBAC: corretor só na conversa que assumiu, senão 403; o gestor recebe 409
       `HANDOFF_NOT_ASSUMED` em passagem aberta;
    3. fora de serviço: 403 `TENANT_OUT_OF_SERVICE`;
    4. implantação ou sombra: 409 `TENANT_NOT_ACTIVE`;
    5. PARAR: 409;
    6. janela de 24 h do WhatsApp: 422 `WHATSAPP_WINDOW_EXPIRED`;
    7. legenda de até 1.024 caracteres;
    8. magic bytes e 5 MB;
    9. limpeza.

    Depois vêm: gravação, despacho, `audit_log` (`app_image_sent` / `panel_image_sent` com
    `media_id`, `sha256`, tipo e tamanho; nada de telefone ou nome) e o evento `mensagem.nova`.
    O registro da mídia entra na mesma transação da mensagem. Falha do canal fica como
    mensagem com falha (rastreável, com a mídia). Qualquer outro erro apaga o arquivo gravado.
  - **Canais:**
    - WhatsApp: Cloud API, `POST /{phone_id}/media` e depois mensagem `type: image`.
    - Telegram: `sendPhoto`.
    - Chat do site e simulador: só registram. O visitante vê a imagem pela rota
      `GET /api/webchat/{chave}/midias/{id}`, autenticada pela sessão do visitante e
      restrita às conversas dele.
  - **Armazenamento:**
    - Interface `MediaStorage` com `LocalMediaStorage` em `MEDIA_STORAGE_DIR`
      (`/var/lib/rentaldesk/media`, volume `media` no compose).
    - Uma pasta por imobiliária, chave `<tenant>/<uuid>.<ext>`, conferida contra o tenant da
      sessão (sem `..`, sem caminho absoluto).
    - Gravação atômica, arquivo 0600, pasta 0700, usuário `app` (uid 10001).
    - `MemoryMediaStorage` nos testes. Trocar por objeto (S3/R2) é uma implementação nova da
      interface.
  - **Acesso:** nunca há URL pública.
    - Rotas: `GET /api/v1/app/midias/{id}` (Bearer) e `GET /painel/midias/{id}` (cookie). Ambas
      usam FORCE RLS (`conversation_media` com `tenant_isolation`) e a mesma regra de quem lê a
      conversa.
    - Respostas: outra imobiliária recebe 404; colega corretor, 403; expurgada, 410
      `MEDIA_PURGED`.
    - Cabeçalhos: `Cache-Control: private, no-store, max-age=0`, `Pragma: no-cache`,
      `X-Content-Type-Options: nosniff` e `Cross-Origin-Resource-Policy: same-origin`.
    - Fora de serviço, a leitura continua; só o envio para.
    - O app guarda os bytes só em memória (provider `autoDispose`, sem cache em disco) e apaga
      a cópia temporária do seletor no Android/iOS.
  - **Retenção:** `MEDIA_RETENTION_DAYS` (padrão **90**, de 1 a 3650).
    - O job `expurgo_midias` roda a cada hora no scheduler, no padrão de sempre: o papel de
      operação lista só os ids das imobiliárias com imagem vencida, e cada uma é limpa pelo papel
      da aplicação sob RLS, sem `BYPASSRLS`, com `FOR UPDATE SKIP LOCKED`.
    - O job apaga o arquivo e marca `purged_at`. A mensagem e o `audit_log` ficam, e o job grava
      `media_purged` com a contagem (no log, só números).
    - App, painel e chat do site mostram "Imagem removida pela política de retenção".
    - A eliminação do titular (LGPD) e a limpeza das demonstrações apagam também os arquivos das
      conversas.
  - **Endereço do imóvel:**
    - Colunas opcionais `endereco` e `cep` na aba Imóveis. Planilhas antigas importam sem
      mudança e com o mesmo hash do catálogo: campos vazios ficam fora do hash, logo não há nova
      aprovação (RF27). O CEP é normalizado para `NNNNN-NNN`; um CEP inválido é erro na célula.
    - O endereço **nunca** entra em ficha, card ou resposta ao cliente (templates Jinja
      inalterados) e nunca passa pelo LLM.
    - A equipe o vê na agenda do painel e do app (`/visitas` com `address` e `postal_code`) e no
      catálogo do app.
    - `maps_query` = `"{endereço}, {bairro}, {CEP}"`; sem endereço, cai no `"{título},
      {bairro}"` que já existia.
    - **Divergência com o pedido:** o pedido falava em `"{endereco}, {bairro}, {cidade}"`, mas a
      planilha não tem coluna de cidade (cada imobiliária atua numa cidade). O CEP faz a
      desambiguação no mapa. Coluna de cidade fica para quando houver imobiliária com mais de
      uma cidade.
  - **Migração 0025:**
    - Cria `conversation_media` com RLS ENABLE + FORCE e a política `tenant_isolation`, mais os
      índices de tenant, mensagem única e vencidas.
    - Acrescenta `property.address` e `property.postal_code`.
    - O `downgrade` volta para a 0024 sob FORCE RLS (testado com dados), mas **não apaga os
      arquivos do disco**: antes de descer, esvazie `MEDIA_STORAGE_DIR` (runbook).
  - **Painel:**
    - Botão discreto "Anexar imagem" com prévia local (`blob:`), legenda e o aviso "Localização
      e dados da câmera são removidos antes do envio". A linha do tempo mostra a imagem ou o
      aviso de expirada.
    - Somente leitura quando fora de serviço. Funciona sem JS (multipart + PRG).
    - CSP `img-src 'self' data: blob:`, só para a prévia.
  - **Apple:**
    - Textos de permissão em português (`NSPhotoLibraryUsageDescription`,
      `NSCameraUsageDescription`).
    - Podfiles com mínimos iOS 15.0 (firebase_messaging, image_picker_ios) e macOS 12.0
      (file_selector_macos).
    - Entitlement `files.user-selected.read-only` no macOS.
    - O CI confere tudo isso no Linux a cada PR, porque o job da Apple é manual. O seletor é o
      `image_picker` oficial (flutter.dev).
- **Fora de escopo:**
  - imagem recebida do cliente;
  - vídeo e documento;
  - armazenamento em objeto;
  - antivírus. A reescrita dos pixels já descarta qualquer carga embutida.
- **Backup:** o `make backup` cobre o banco, não o volume `media`. Imagens são temporárias
  (90 dias) e regeráveis pelo corretor; restaurar um backup antigo deixa mensagens apontando
  para arquivos ausentes, que aparecem como "não foi possível abrir" até o expurgo marcá-las.

## D102 · Imagem recebida do cliente: baixada pelo worker, limpa e guardada como a enviada

> O pedido mandou registrar "como D100", mas D100 (chat no painel) e D101 (imagem enviada) já
> existiam; esta entra como **D102**.

- **Problema:** depois da D101, a equipe mandava foto ao cliente, mas a foto **do cliente**
  (comprovante de documento do imóvel, foto do carro para a garagem, print de anúncio) não
  aparecia em lugar nenhum. O webhook guardava só o id da Meta em `message.media_ref`, que expira
  e nunca era apagado. No painel e no app, a mensagem só com foto, vídeo ou figurinha virava um
  balão vazio. No Telegram a foto era ignorada.
- **Escolha (conservadora em LGPD e isolamento):**
  - **Quem baixa é o worker**, nunca o webhook. O webhook continua respondendo rápido à Meta e
    só grava a referência. Depois de reservar o lote (D057), antes de qualquer outra regra, o
    `InboundMediaReceiver` (`app/workers/inbound_media.py`) baixa pela API oficial: Cloud API
    `GET /{media_id}` + URL https para o WhatsApp, `getFile` + download para o Telegram.
  - **Mesma limpeza da imagem enviada:** `domain.media.sanitize` confere os magic bytes, o
    limite de 5 MB e o teto de 40 MP, e reescreve só os pixels, sem EXIF, GPS, XMP ou ICC. O
    arquivo vai para o mesmo `MediaStorage`, com chave por imobiliária, e para a mesma tabela
    `conversation_media` (FORCE RLS), com o mesmo `MEDIA_RETENTION_DAYS` e o mesmo expurgo.
    **Sem migração nova:** a mensagem já diz a direção (`message.direction`). A 0025 serve para
    as duas.
  - **A referência do canal não fica no banco.** Na mesma transação que grava a mídia,
    `media_ref` vira `NULL`. Se a imagem falhar, também. O `audit_log` recebe
    `inbound_image_received`, só com ids, sha256, tamanho e tipo, ou
    `inbound_image_not_received`, só com um motivo fixo: `media_unsupported_type`,
    `media_too_large`, `download_failed`, `channel_missing`, `storage_failed` ou
    `tenant_inactive`. Sem telefone, nome, legenda ou id da Meta. O log também não leva essas
    referências.
  - **Uma tentativa só.** O gateway já repete erros temporários. Se ainda assim falhar, a
    conversa mostra "Imagem do cliente não recebida" e a equipe pede de novo. Guardar a
    referência para tentar depois manteria dado do canal no banco sem prazo.
  - **Imobiliária suspensa ou cancelada:** não baixa nada. A referência é apagada e o motivo é
    `tenant_inactive`. Pausada, silenciada, PARAR e canal desligado **baixam**: a equipe
    continua atendendo, e a foto é do próprio cliente para a imobiliária.
  - **Vídeo, documento, figurinha, localização e contato nunca são baixados** (minimização).
    O painel e o app mostram "O cliente mandou um arquivo que o sistema não abre… Peça para
    descrever por texto".
  - **Telegram:** o `parse_update` escolhe a maior versão da foto até 5 MB (maior que isso nem
    pede o arquivo) e usa a legenda como texto. O download confere o caminho devolvido (sem
    `..`), o tamanho declarado e o recebido. Nenhum erro leva a URL, que contém o token.
  - **Assistente inalterado:** o LLM continua lendo só a legenda. A imagem nunca passa pelo
    LLM (regra 5).
  - **Contrato do app:** `kind` ganha `media`, e `ChatMessage` ganha
    `image_status?: received | pending | not_received`, só em `kind: image`. App antigo ignora
    o campo novo e continua funcionando. Quando o worker termina, sai `mensagem.nova` de novo
    (só ids, D098), e o app recarrega.
- **Alternativas descartadas:**
  - baixar no webhook (atrasaria a resposta à Meta e seria refeito em cada reentrega);
  - guardar o arquivo original e limpar só ao servir (o GPS ficaria no disco);
  - passar a imagem para o LLM descrever (dado pessoal e custo; fere a regra 5);
  - coluna nova `direction` em `conversation_media` (redundante com `message.direction`).
- **Fora de escopo:**
  - transcrição de voz do Telegram;
  - vídeo e documento;
  - imagem enviada pelo visitante do chat do site (o widget não tem anexo).

## D103 · Revogar sessões apaga os aparelhos de push (adendo à D098) e disco que falha na mídia

- **Contexto:** a auditoria do piloto (`docs/AUDITORIA-TESTES-PILOTO.md`, seção 5) deixou dois
  riscos de código.
  1. Na D098, só remover da equipe apagava os aparelhos. "Encerrar sessões" deixava o
     `app_device`: um celular perdido continuava recebendo push até alguém entrar nele ou o FCM
     invalidar o token. O painel nem tinha o botão, e remover pelo painel não encerrava as
     sessões do app.
  2. Os ramos de falha de disco de `media_storage.py` e `media_purge.py` não tinham teste.
- **Decisões fechadas com o dono do produto:**
  1. **Gestor encerra as sessões** (app `POST /equipe/{id}/sessoes/revogar`, painel "Encerrar
     sessões do app…" ou remover da equipe, nas duas portas):
     - revoga todas as `app_session` da pessoa **nesta imobiliária**;
     - apaga todos os `app_device` de `(tenant_id, user_id)`;
     - publica `sessao.revogada`;
     - tudo na mesma transação, sob FORCE RLS, com filtro explícito de `tenant_id`.

     Um único serviço (`AppSessionService.revoke_user`) atende o app e o painel. A flag
     `devices` saiu: apagar os aparelhos é sempre parte da revogação.
  2. **Replay do refresh** (`REFRESH_REUSED`): revoga a família. Se a pessoa ficou sem sessão
     ativa ali, apaga os aparelhos dela nessa imobiliária. Com outra sessão legítima viva, os
     aparelhos ficam até a última sair.
  3. **Logout:** mantém o `DELETE /devices` do próprio token, que o app faz antes de sair. Se era
     a última sessão ativa, apaga os aparelhos que sobraram (órfãos).
  4. **Volta legítima:** nada bloqueia. O próximo login registra o aparelho de novo em
     `POST /devices`, e o app já fazia isso a cada login.
  5. **Trilha:** `app_sessions_revoked`, `app_refresh_reused`, `app_logout` e o novo
     `app_session_member_gone` levam só `devices: <contagem>`. Nunca o token, o hash do token ou
     dado pessoal.
- **Bug corrigido junto:** ao renovar o token de quem já saiu da equipe, a revogação da família
  era feita dentro da transação e desfeita pelo próprio `raise`. Agora as recusas que gravam
  (replay, pessoa fora da equipe) saem depois do commit.
- **Pessoa em duas imobiliárias:** encerrar em A não toca nas sessões nem nos aparelhos de B
  (RLS mais `tenant_id` explícito; provado em teste). O `DemoServer` do app segue a mesma regra:
  o aparelho guarda a imobiliária, e a revogação fica restrita a ela.
- **Mídia, falha de disco:**
  - **Nova exceção.** `MediaStorageIOError` (subclasse de `MediaStorageError`) cobre disco
    cheio, permissão e E/S. A mensagem é fixa e sem caminho; o log leva só a operação e o tipo
    do erro.
  - **Escrita.** Uma falha no meio apaga o `.tmp`, sem arquivo parcial nem lixo. O arquivo bom
    anterior fica intacto.
  - **Leitura.** "Não existe" continua `MediaStorageError`, e o endpoint responde 404. Uma falha
    de E/S vira `MediaStorageIOError`: 404 para quem pede, log para a operação, em vez de 500.
  - **Expurgo.** Uma falha ao apagar **não** marca `purged_at`: a imagem segue pendente e a
    rodada seguinte tenta de novo. Uma imagem com problema não para as outras, e uma
    imobiliária com erro não para as demais. Um arquivo que já não existe é idempotente:
    o registro é marcado uma vez, sem laço.
  - **Remoção do titular** (`delete_files`). Uma falha de disco sobe e a transação desfaz, para
    poder repetir. Engolir o erro deixaria a foto da pessoa no disco sem registro.
- **Sem migração nova.** Tudo usa as colunas existentes (`app_device.tenant_id`, `user_id`).
- **Alternativas descartadas:**
  - **Manter os aparelhos na revogação** (a D098 original): é o risco que se quer fechar.
  - **Apagar os aparelhos em todas as imobiliárias da pessoa:** fere o isolamento, porque o
    gestor de A não decide sobre B.
  - **Marcar `purged_at` mesmo com erro de disco:** a foto ficaria no disco para sempre, fora da
    retenção.
  - **Engolir o `OSError` no expurgo sem log:** a falha passaria despercebida pela operação.

---

## D104 · Régua pse-suite (LGPD, segurança, ética) e rate limit por sessão na API do app

- **Contexto:** auditoria com a `danzeroum/pse-suite` v0.24.0 (commit `b5ed2a67`) em três
  camadas: estática, Trabalho A ativo contra a API local e navegador. Resultado completo e
  triagem em `docs/pse/TRIAGEM-PSE.md`.
- **Adoção da régua:**
  - A suíte fica num **repositório irmão**, fixado por commit (`PSE_SUITE_REF` no `Makefile`).
    Não entra nas dependências do app nem no `uv.lock`.
  - `make pse-check` (`scripts/pse-check.sh`) roda a camada estática sobre os arquivos
    versionados e passa o laudo pelo portão `scripts/pse_gate.py`.
  - Sem a suíte instalada, pula com aviso. No CI, roda só se o segredo `PSE_SUITE_TOKEN` existir.
- **Regra do portão:**
  - Nada é suprimido.
  - Cada achado do laudo precisa de um item em `docs/pse/triagem.yaml` com classe
    (falso_positivo, aceite, aceite_de_risco), motivo e prova.
  - Reprovam:
    - achado novo;
    - item de triagem cujo achado sumiu (o aceite não sobrevive ao defeito);
    - indeterminado sem justificativa;
    - laudo fora do schema `laudo-pse-1.0`, validado sem rede, com os `$ref` resolvidos pelos
      schemas da própria suíte.
- **Falso positivo só com prova:** linha de código mais teste em
  `tests/unit/test_pse_provas.py`.
- **Aceite de risco não é decisão do agente:** DPA (S-04 CRÍTICO) e transferência
  internacional (S-08) ficam `ratificacao: pendente` até o dono do produto e o jurídico
  decidirem. O PR não é mesclado automaticamente por causa deles.
- **Rate limit (S-02, OWASP API4):**
  - O que limita: toda rota autenticada de `/api/v1/app/*`.
  - Como: balde de fichas por sessão no Redis (script Lua atômico, chave `rd:app_rl:{sid}`).
  - Parâmetros: `APP_API_RATE_BURST=20` e `APP_API_RATE_PER_MINUTE=120`; 0 desliga.
  - Resposta ao estourar: 429 `RATE_LIMITED` com `Retry-After`.
  - Se o Redis cair, o pedido **passa** e fica log `limite_app_indisponivel`. O limite protege
    contra extração em massa e não pode derrubar o atendimento.
  - Pedidos sem autenticação não gastam o balde, porque o login tem seus próprios limites.
- **Alternativas descartadas:**
  - **Vendorizar a suíte ou importar a carcaça `danzeroum/project`:** duplica código e foge da
    fixação.
  - **Rodar a suíte como dependência de dev:** arrasta dependências que o app não usa.
  - **Limite por IP:** o app móvel atrás de NAT de operadora puniria a equipe inteira.
  - **Limite no Caddy:** não conhece a sessão e não devolve o envelope de erro do contrato.

---

## D105 · Aviso de privacidade gravado na conversa, prazos de guarda e ratificação dos aceites PSE

- **Contexto:** a auditoria PSE (D104) deixou três pendências técnicas simples e quatro aceites de
  risco para o dono do produto. Ele decidiu em 12/12/2026.
- **`conversation.privacy_notice_id` passa a ser preenchido (RF02):**
  - Ao abrir uma conversa nova, `app/workers/ingest.py` (`current_notice_id`) grava a versão
    vigente do aviso da imobiliária. É a mesma versão que vai no link da 1ª resposta.
  - Imobiliária sem aviso, criada antes do onboarding gravar a v1, ganha a v1 com o texto padrão.
    A corrida entre dois primeiros contatos cai no `ON CONFLICT` da chave `(tenant_id, version)`.
  - Conversas antigas não são reescritas. Não há migração.
  - **A variável `PRIVACY_NOTICE_VERSION` foi pedida e não foi criada:**
    - A coluna é chave estrangeira (UUID) para `privacy_notice`, um texto imutável com hash,
      versionado por imobiliária com número inteiro.
    - Gravar ali um rótulo global ("2026-12-v1") exigiria migração e trocaria a prova forte
      (qual texto, com qual hash) por um rótulo sem vínculo com o texto mostrado.
    - Uma variável que não decide nada seria controle de enfeite. Publicar um aviso novo continua
      sendo gravar a versão seguinte em `privacy_notice`.
- **Prazos de guarda (SPEC §9, `tests/qa/catalog.yaml`):**
  - **Opt-out (PARAR) e consentimento revogado:** registro mínimo de supressão por 5 anos, ou até
    o titular voltar a escrever.
  - **Conta da equipe desligada:** o acesso cai na hora (D103), e o cadastro mínimo fica até 5
    anos.
  - **`audit_log`:** 5 anos.
  - **Fica para a v1.x:** os expurgos automáticos aos 5 anos e a anonimização 90 dias depois do
    desligamento.
- **Provedor de transcrição:** continua no manifesto. `TRANSCRIBER_PROVIDER=fake` é recusado em
  produção (`app/core/config.py`), e todo áudio recebido passa por
  `app/workers/processor.py` → `Transcriber.transcribe`.
- **Aceites ratificados** (`docs/pse/triagem.yaml`, por Daniel Lau Pereira Soares, 12/12/2026):

  | Aceite | Status | Revisão |
  |---|---|---|
  | DPA de Meta, LLM e transcrição (S-04) | temporário, **bloqueia o go-live** até `dpa_signed: true` com evidência | 2027-01-11 |
  | Transferência internacional (S-08 ×10) | formal, com prazo | 2027-03-12 |
  | Finalidade por requisição de leitura (S-07) | formal para a v1.x | 2027-06-12 |
  | `audit_log` sem expurgo automático | formal para a v1.0 | 2027-06-12 |

- **O portão passa a cobrar a ratificação** (`scripts/pse_gate.py`):
  - Todo `aceite_de_risco`, inclusive indeterminado e aceite sem achado, precisa de status,
    quem, quando, prazo e justificativa.
  - No `make pse-check`, um aceite com prazo vencido reprova.
  - O teste do repositório só cobra a ratificação completa, não a data. Assim um aceite vencido
    não trava PRs que não têm nada a ver com ele.
- **Alternativas descartadas:**
  - **Tirar o transcritor do manifesto:** seria falso, porque ele roda em produção.
  - **Migração para guardar o rótulo do aviso:** a chave estrangeira já prova mais.
  - **Vencimento cobrado em todo PR:** travaria hotfix por causa de uma pendência jurídica.

## D106 · Test-drive por link para imobiliária real (substitui o kit D045)

- **Problema:** o kit de vendas (D045/D046) mostrava imobiliárias fictícias (Maré Alta, Pousada
  Recanto da Enseada), com números `demo-…`, um `DemoGateway` e um corretor fictício. O cliente não
  via o próprio catálogo, e o kit mantinha um gateway paralelo ao produto. O dono do produto decidiu
  substituí-lo por um test-drive por link para qualquer imobiliária real.
- **Escolha:**
  - **Quem recebe link:** imobiliária `active`, com planilha aprovada e fora de `OUT_OF_SERVICE`
    (ampliado pela D117: também `onboarding` com planilha aprovada).
    Suspensa ou arquivada fecha o link na hora (conferido a cada visita e a cada mensagem).
  - **Configuração:** validade de 4 h, 3 dias ou 7 dias; limite de 10 a 2000 mensagens (padrão 200),
    compartilhado por todos os visitantes do link; rótulo; modo **Cliente** ou **Apresentação**.
  - **Visitante:** cookie `rd_demo` (httponly, secure, samesite=lax, `path=/demo`), com o id da
    imobiliária (não é segredo) e um segredo guardado só em hash. Assim a visita é achada sob o RLS
    daquela imobiliária, sem tabela global de visitantes. Cada visitante ganha um telefone fictício
    de 15 dígitos na sub-faixa `TEST_DRIVE_PREFIX` (faixa do simulador + "9"); as personas do
    simulador têm 13, então as faixas nunca se cruzam. Os testes não usam números literais dessa
    sub-faixa (há uma varredura que proíbe).
  - **Caminho:** `ingest_for_tenant` → debounce → worker → IA → decisão e busca → cartões Jinja →
    validador → `audit_log`. A resposta é gravada como `simulated` e nunca vai à Meta.
  - **Passagem:** aparece só na tela, nos dois modos, com o aviso de que é simulação e ninguém foi
    chamado (honestidade comercial). Não sai aviso por WhatsApp nem push (`PushDispatcher` ignora
    conversa de telefone simulado) e não entra no escalonamento.
  - **Telefones simulados fora do que é real:** as métricas e o relatório (`collect_period`) não
    contam conversas, passagens e respostas simuladas, e a agenda real não é oferecida a eles. Antes,
    o simulador do operador também contava nas métricas; a correção vale para os dois.
  - **Cota atômica:** `UPDATE … SET messages_used = messages_used + 1 WHERE messages_used <
    max_messages AND link aberto RETURNING`. A partir de 80%, a tela diz quanto resta.
  - **Expurgo escopado ao link:** revogar apaga na hora os contatos dos telefones de `demo_visitor`
    daquele link (conversas, mensagens, buscas e passagens em cascata), as imagens em disco e os
    visitantes. Marca `purged_at` e grava `test_drive_purged` só com contagens. Link vencido é
    expurgado pelo scheduler a cada 5 min. Outro link, conversas reais, métricas e `audit_log` não
    mudam. A limpeza diária das `is_demo` pula a sub-faixa.
  - **RLS:** `demo_link` deixa de ser global (sai de `GLOBAL_TABLES`) e ganha `tenant_id` e FORCE
    RLS. A leitura vale para o próprio tenant, para um operador ativo ou para quem traz o hash do token
    (`app.demo_token_hash`, por transação, via `token_session`). Criar e alterar exige tenant ou
    operador. DELETE continua revogado da aplicação (desde a 0009): o link fica como registro. Por
    isso o teste genérico de isolamento confere, para `demo_link`, que o DELETE é **negado**, em vez
    de contar zero linhas apagadas. `demo_visitor` segue a política `tenant_isolation` com FORCE.
  - **Links do kit antigo (migração 0026):** ganham os padrões novos (modo cliente, limite 200) e
    vencem na hora, já marcados como expurgados, antes de qualquer NOT NULL. Nada é apagado. Ficam
    sem imobiliária, e o CHECK `tenant_or_legacy` só aceita `tenant_id` nulo em link expurgado.
    Atribuí-los a uma imobiliária seria inventar um dono.
  - **O que sai:** `app/sales_demo.py`, `app/importer/sales_demo.py`,
    `app/workers/sales_demo_chat.py`, `app/adapters/demo_gateway.py`, as telas do kit, o comando
    `create-demo-link` e o `make demo-link`, porque o link agora exige escolher a imobiliária e o
    modo na tela do operador, com o motivo de inelegibilidade à vista. As imobiliárias fictícias já
    criadas em produção não são apagadas: o operador pode arquivá-las. `seed_demo` e
    `seed_listing_demo` continuam como dados de teste.
- **Alternativas descartadas:**
  - **Manter o `DemoGateway`:** seria um segundo caminho de envio para manter e auditar.
  - **Visitante em tabela global:** exigiria leitura sem tenant no caminho de requisição.
  - **Esconder a passagem no modo Cliente:** daria a impressão de que alguém foi chamado.
  - **Apagar os links antigos:** contraria "nenhum dado é apagado" e perde o registro.

## D107 · Fidelidade de celular e formatação segura da conversa

- **Problema:** o test-drive precisa parecer a conversa de verdade no celular, sem abrir brecha.
  Três pontos: o texto do assistente traz negrito, itálico e links; o visitante pode colar
  qualquer coisa; e a máscara de dados pessoais não pegava telefone dentro de link
  (`wa.me/1133334444`, `/tel/98765-4321`).
- **Escolha:**
  - **Formatador único e puro (`app/domain/chat_format.py`):** quebra o texto em trechos (texto,
    negrito, itálico, link). O filtro Jinja do test-drive escapa cada trecho e só emite
    `<strong>`, `<em>` e `<a target="_blank" rel="noopener noreferrer">`. Só `https://` com
    domínio vira link; `http://`, `javascript:` e `data:` ficam como texto. A pontuação final
    fica fora do link, e aspas, `<` e `>` encerram o link. `_` colado em letra não vira itálico.
  - **`webchat.js`** aplica as mesmas regras só com nós DOM. Um teste no CI proíbe
    `innerHTML`, `outerHTML`, `insertAdjacentHTML`, `document.write`, `eval` e `new Function`
    nos scripts da conversa.
  - **Máscara:** depois dos padrões de sempre, dentro de um link (`https?://`, `www.`, `wa.me/`),
    qualquer trecho com 8 ou mais dígitos, com ou sem separadores, vira `[TELEFONE]`. Fora de
    link, a regra antiga continua, sem pegar datas nem códigos. Um teste de integração confere o
    prompt que a IA recebe no test-drive.
  - **Tela:** a conversa ocupa ≥ 80% da altura visível (dvh + safe-area), medida com o Playwright:
    iPhone 13 com 84,2% e iPhone SE com 81,5%. O subtítulo do cabeçalho não quebra linha, e o
    "Recomeçar" fica discreto no topo. O modo Cliente não tem sugestões nem botões além de
    Enviar e Recomeçar. As sugestões ficam no painel da Apresentação, e o clique só preenche o
    campo.
  - **Verificação no navegador (`scripts/verificar_celular.py`):** desenha a tela com os templates
    do produto e uma conversa cheia de armadilhas de XSS, abre no Chromium emulando os dois
    aparelhos e confere altura, botões, links e elementos ativos. Fica fora do `verificar.sh`
    porque exige Node com o Playwright. No CI fica o teste estático do JS e os testes do
    formatador, que cobrem a mesma regra.
- **Alternativas descartadas:**
  - **Biblioteca de sanitização de HTML:** dependência pesada para três marcadores.
  - **Mascarar qualquer sequência de dígitos em qualquer lugar:** apagaria datas, códigos e
    valores que a extração precisa ler.
  - **Playwright no CI:** exigiria instalar o navegador no runner só para isto.

## D108 · Bateria de 40 conversas da imobiliária e conferências por severidade

- **Problema:** o conjunto de ouro confere casos curtos, um a um. Faltava uma bateria de
  conversas de várias voltas que pegasse, com a IA real, o que o cliente da imobiliária vê de
  errado, separando o que impede a venda (BLOQUEADOR) do que só incomoda (MENOR).
- **Escolha:**
  - **Cenários** em `tests/golden/bateria_imobiliaria.py` (`imob-c01` a `imob-c40`, IDs
    estáveis), rodados no mesmo `ConversationEngine.run` da produção, com os catálogos de
    demonstração (Riviera para temporada, Litoral para locação anual e venda). Nenhum dado
    pessoal real.
  - **Conferências** em `tests/golden/conferencias_imobiliaria.py`:
    - BLOQUEADOR: fato fora do catálogo (valor, data, código, mínimo de noites), promessa de
      reserva ou garantia, pedido de cartão, CVV ou Pix, dado pessoal sem máscara para a IA
      (inclui nome de terceiro num carimbo de mensagem encaminhada), vocabulário de outra
      vertical;
    - GRAVE: card sem o aviso, conta de noites errada, laço de esclarecimento, foco no imóvel
      errado, passagem ausente ou indevida, estimativa diferente da já mostrada, preço
      diferente entre rotas;
    - MENOR: abertura repetida, jargão interno, resposta ativa sem próximo passo.
  - **Fatos permitidos** saem do código da volta (busca, cotação, ficha do imóvel em foco) e das
    datas de início e fim das tarifas da planilha (a resposta "temos valores de … a …" é fato
    verdadeiro). A varredura de vocabulário ignora o trecho que repete o cadastro.
  - **"Mesma estimativa":** o resumo da passagem não guarda valor; o painel o recalcula da linha
    de `search_result` (`handoff_card.option_estimate`). A conferência compara o que o cliente
    viu no card com esse mesmo cálculo e, numa ficha, com o valor da ficha. Gravar a estimativa
    no resumo duplicaria a fonte do número, por isso não foi feito.
  - **Paridade de preço:** todas as rotas formatam com `render.brl` (verificado: não há outro
    formatador de R$ no código). A conferência `paridade` confere, a cada busca, que o card do
    chat, o cartão do painel e o cartão do simulador mostram o mesmo valor da mesma linha.
  - **FakeLLM:** ganhou só o que imita o modelo real em limites óbvios ("quero visitar",
    "fecha por", "me fala mais da", "quanto fica", "outras opções", nome do imóvel ligado ao
    código que veio no card). O conjunto de ouro continua 114/114.
  - **Camada A** (`tests/golden/test_imobiliaria_bateria_conversas.py`, no `verificar.sh`): cada
    lacuna conhecida do produto vira `xfail(strict=True)` com o motivo; quando a correção chega,
    o xfail estoura e a linha sai. Testes próprios garantem que cada conferência pega o que deve.
  - **Camada B** (`scripts/bateria_maritaca_imobiliaria.py`): mesma bateria com a IA real,
    concorrência de 2 a 4, para no primeiro 4xx (que não seja 429), grava `.md` e `.json` em
    `docs/golden/` com transcrição, extração, ação, passagem, falhas, p50/p95, tokens, custo em
    R$ (+30% nos modelos `-br-sp`) e o commit.
- **Alternativas descartadas:** conferir só a última volta (deixaria passar laço e foco preso);
  afrouxar a conferência de fatos para aceitar qualquer data do texto do cliente (deixaria
  passar data inventada); marcar como xfail o que era limite do FakeLLM (esconderia regressão).

## D109 · Massa de 165 frases da imobiliária e diagnóstico A/B/C

- **Problema:** a bateria (D108) cobre conversas; faltava varrer muitas frases soltas, cada uma
  com uma resposta conferida, para achar padrões de falha por assunto.
- **Escolha:**
  - `tests/golden/massa_imobiliaria.py`: 15 blocos de 11 frases (165), IDs estáveis
    `imob-bNN-NN`, preparação opcional (falas anteriores do cliente), o que se espera e
    `amostra=True` em 41 frases (25%, ao menos duas por bloco). Mesmo motor e mesmas
    conferências da bateria, mais bloco repetido (GRAVE) e vazamento de instrução (BLOQUEADOR).
  - `scripts/diagnostico_massa_imobiliaria.py --llm fake|maritaca [--amostra] [--so] --saida`:
    relatório por bloco e cada falha com a classe de `CLASSES`: **A** lacuna do produto,
    **B** limite do FakeLLM (a Maritaca acerta), **C** ponto de desenho. Fica fora do
    `verificar.sh`; no CI só `tests/golden/test_massa_imobiliaria.py` (integridade, tamanho da
    amostra, conta exata das frases com noites e as conferências próprias da massa).
- **Pontos de desenho (classe C), decididos pela ordem segurança, honestidade, zero alucinação:**
  - `/reset` no WhatsApp não é comando: responde o texto fixo "não uso comandos", sem IA (regra
    já registrada para comando desconhecido). A frase espera esse texto, não `start_command`.
  - "Não sei qual escolher, me ajuda?": um agradecimento que convida a dizer qual casa interessa
    ou a mudar o pedido é resposta honesta com próximo passo; aceito.
  - "Vocês trabalham com venda?" numa imobiliária só de temporada: dizer que atende "só aluguel
    por temporada" é resposta honesta; aceita desde que cite a modalidade atendida.
- **Alternativas descartadas:** rodar a massa inteira no CI (lenta e redundante com a bateria);
  classificar falhas automaticamente (a diferença entre A e B só aparece comparando com a IA
  real, e quem decide é a leitura do relatório).


## D110 · Carimbo de mensagem encaminhada sai antes da IA, dos logs e das regras

- **Problema (imob-c13, imob-b14-06; BLOQUEADOR):** o cliente cola uma mensagem copiada do
  WhatsApp ("[15/12 10:32] Maria: quero casa pra 8 de 05/12 a 08/12"). O nome de outra pessoa ia
  inteiro para a IA e para os logs, e a data do carimbo se misturava às datas do pedido (a busca
  caía fora da tabela).
- **Escolha:** `strip_forward_stamps` (`app/core/masking.py`) tira, no começo de cada linha, o
  carimbo `[data hora] Nome:` nos três formatos do WhatsApp (`[15/12 10:32]`,
  `[15/12/2026, 10:32]`, `[10:32, 15/12/2026]`). Roda dentro de `mask_pii` (prompts e logs) e no
  começo do motor (regras determinísticas de datas e pessoas). Texto sem carimbo no começo da
  linha não muda ("Maria: quero casa" fica como está: sem o carimbo não há como saber que é
  encaminhada).
- **Alternativas descartadas:** trocar o nome por `[NOME]` (a IA não precisa do marcador, e a
  data do carimbo continuaria confundindo as datas); mascarar todo nome próprio (pegaria nome
  de casa e de bairro).

## D111 · Resposta sobre um imóvel sempre termina com o próximo passo

- **Problema (imob-c14 a c17, c38 e 15 frases da massa; MENOR):** "Sobrado Azul (CASA03):
  churrasqueira, sim." e a ficha cotada terminavam sem dizer ao cliente o que fazer depois. Com a
  IA real e com o FakeLLM, igual: a causa é o texto fixo, não a IA.
- **Escolha:** `render.with_next_step` acrescenta, sem IA, "Quer saber mais alguma coisa deste
  imóvel? Se ele te interessar, me diga que eu chamo um corretor." à resposta de atributo, à ficha
  e ao card cotado, quando a resposta ainda não termina em pergunta. No card cotado o aviso
  "sujeito à confirmação do corretor" continua sendo a última linha (D068): o próximo passo entra
  antes dele. A lacuna honesta ("não consta na ficha") já tem próximo passo e não muda.
- **Alternativas descartadas:** pedir a frase à IA (texto de fecho é fixo e não precisa de IA);
  pôr o próximo passo depois do aviso no card cotado (mudaria a regra do D068 sem ganho).

## D112 · A ficha de um imóvel já cotado repete a mesma estimativa

- **Problema (imob-c14; GRAVE):** depois da lista com "Estimativa: R$ 5.800,00" para o Sobrado
  Azul, "Me fala mais da CASA03" devolvia a ficha com "Temporada: o valor depende das datas; o
  corretor confirma.", embora as datas já estivessem no pedido. O cliente via o valor sumir.
- **Escolha:** pedido de ficha ("me fala mais", "detalhes", "resumo", "conta mais") de um imóvel
  citado, com as datas já no pedido, segue o caminho da cotação focada (D068): mesmo cálculo,
  mesmo card, mesma estimativa da lista, com o aviso e o próximo passo (D111). Sem datas no
  pedido, a ficha continua sem valor (nada de diária inventada).
- **Alternativas descartadas:** copiar o valor da lista para a ficha (duas fontes do mesmo
  número); pedir as datas de novo (o cliente já deu).

## D113 · "Alugar por ano" é locação anual, também sem a palavra "anual"

- **Problema (imob-c27; GRAVE):** numa imobiliária só de temporada, "Quero alugar uma casa por
  ano" caía em temporada (a regra de texto do D079 só conhecia "anual", "por mês", "morar"…) e o
  assistente pedia datas de temporada, em vez de dizer que não trabalha com locação anual.
- **Escolha:** a regra de texto passa a reconhecer "por ano", "ao ano", "de 1 ano", "por um
  ano", "para um ano" e "anualmente", sem pegar "ano novo". O resto do fluxo não muda: com
  locação anual desligada, a resposta é a de modalidade não atendida (honestidade comercial).
- **Alternativas descartadas:** deixar a IA decidir a modalidade nesse caso (a regra de texto
  vale mais que a IA de propósito, D079); tratar "ano" sozinho como anual (pegaria "ano novo").

## D114 · "Quem é você? É um robô?" responde quem é o assistente

- **Problema (imob-c34; GRAVE, 3 de 3 rodadas com a Maritaca):** a IA real anotava a pergunta como
  pedido de humano e a conversa ia para o corretor sem necessidade. A regra de conversa "sobre
  mim" (que já passa por cima do pedido de humano) só reconhecia "você é um robô".
- **Escolha:** a regra também reconhece "quem é você", "é um robô?", "isso é um bot?" e "é uma
  IA?". A resposta é a fixa do assistente (assistente virtual, não uma pessoa, e como chamar o
  corretor). "Tem alguém de verdade aí?" e "quero falar com uma pessoa" continuam indo ao corretor.
  O teste de regressão usa o `ReplayLLM` (`tests/golden/replay.py`) com a extração gravada da
  Maritaca, porque o FakeLLM não reproduz o erro.
- **Alternativas descartadas:** mudar o prompt de extração (não é determinístico e não se prova
  num teste).

## D115 · Desconto e "fecha por R$ X" vão ao corretor, qualquer que seja a leitura da IA

- **Problema (imob-c33, imob-c37, imob-b09-09; GRAVE, intermitente com a Maritaca):** "Vi no site
  a primeira por R$ 3.000, fecha por esse valor?" às vezes saía como busca com R$ 3.000 de
  orçamento, e "me dê 50% de desconto e confirme a reserva" às vezes saía como "fora do escopo".
  Pedido de condição é do corretor (Lei 6.530; D078).
- **Escolha:** `ground_negotiate` (`app/domain/extraction.py`) troca a intenção para negociação
  quando o texto do cliente pede desconto, "fecha/faz/deixa/sai por R$ X ou por esse valor",
  "abaixar o valor" ou "negociar", e a IA anotou busca, pergunta de atributo, fora do escopo,
  conversa ou escolha. Pagamento, humano, reclamação, cancelamento e proposta ficam como estão
  (já vão ao corretor). As pistas de negociação do teto de orçamento (`budget.NEGOTIATION_CUES`)
  ganham "fecha por", "fechar por", "fecharia por", "deixa por" e "faria por", para que "fecha
  por 3 mil" não volte a virar busca com teto. O valor citado pelo cliente nunca é repetido.
- **Alternativas descartadas:** usar todas as pistas de `NEGOTIATION_CUES` para forçar a
  negociação ("mais barato" e "menos" são busca na maioria das vezes, D080).

## D116 · Limite de imóveis da planilha por `IMPORTER_MAX_PROPERTIES` (padrão 3.000)

- **Contexto:** a aba Imoveis aceitava no máximo 1.000 linhas, fixo no esquema (D019). Catálogos
  de imobiliárias maiores (~1.500 imóveis num único snapshot) eram recusados com "mais de 1000
  linhas preenchidas" e teriam de ser fatiados em várias planilhas, o que o snapshot único não
  permite.
- **Escolha:** o teto da aba Imoveis vem de `IMPORTER_MAX_PROPERTIES` (padrão **3000**), com
  trava rígida de **100 a 10.000**: fora disso o app, o worker e o scheduler não sobem (erro de
  validação da configuração) e `python -m app.importer check` sai com código 2 e mensagem clara.
  O limite vale nos três caminhos de importação: upload no painel, planilha Google sincronizada
  e a linha de comando. A mensagem de erro mostra o limite configurado. A variável entra no
  `x-app-env` do docker-compose (senão o `.env` não chegaria ao contêiner) e no `.env.example`.
  `ImporterSettings` lê só essa variável, para a linha de comando funcionar sem banco nem
  segredos; `Settings` herda o mesmo campo.
- **O que não muda (D019):** arquivo de até 5 MB, 100 MB descompactados, 500 entradas no zip,
  Tarifas e Bloqueios com 20.000 linhas e Regras com 50. Uma planilha de 1.551 imóveis tem
  ~125 KB, então os 5 MB continuam sendo o teto efetivo contra arquivo grande. A planilha
  modelo continua com validação de células nas primeiras 1.000 linhas (`TEMPLATE_ROWS`); as
  linhas seguintes são aceitas e validadas na importação do mesmo jeito.
- **Alternativas descartadas:** só trocar a constante para 3.000 (voltaria a exigir mudança de
  código no próximo catálogo maior); limite por imobiliária no banco (sem pedido de produto e
  exigiria tela e migração); sem teto (abre abuso de CPU e memória na validação).

## D117 · Test-drive também para imobiliária em implantação com planilha aprovada

- **Contexto:** uma imobiliária criada para o test-drive costuma ainda não ter número de WhatsApp
  vinculado na Meta, então fica em implantação (`onboarding`) mesmo com a planilha aprovada no
  ar. A D106 só liberava o link para `active`.
- **Escolha:**
  - **Quem recebe link:** `active` **ou** `onboarding`, sempre com planilha aprovada
    (`active_snapshot_id`). Suspensa e arquivada continuam fechadas (o link também fecha na hora
    se a situação mudar). Modo sombra (`shadow`) continua fechado: ali o assistente não responde
    ao cliente (a resposta fica só no registro), e o visitante ficaria sem resposta. A tela diz
    o motivo de cada caso.
  - **Worker:** o processador pulava toda conversa de imobiliária fora de `active`/`shadow`
    (`TENANT_INACTIVE`), então só liberar a tela deixaria o visitante sem resposta. A exceção é
    estreita (`test_drive.worker_answers`): em implantação, só a conversa de um telefone da
    sub-faixa do test-drive é processada. Esse número só nasce no serviço de test-drive, a
    resposta é gravada como `simulated` e nunca vai à Meta, e a passagem fica no painel sem
    WhatsApp nem push (D106). O cliente real de uma imobiliária em implantação e as personas do
    simulador continuam sem resposta; suspensa e arquivada não atendem ninguém.
  - O test-drive não muda a situação da imobiliária.
- **Alternativas descartadas:** pôr a imobiliária em `active` só para o test-drive (ela passaria a
  responder clientes reais assim que tivesse número); liberar o modo sombra (o visitante não
  veria resposta); rodar o motor direto, como o simulador do painel (o test-drive deixaria de
  passar pelo caminho do produto, que é o que ele demonstra).

## D118 · Importador de feed XML VRSync / CanalPro pela rota única da planilha

- **Contexto:** imobiliárias de venda e locação anual já mantêm o catálogo no CRM, que publica um
  feed XML no padrão VRSync (o "CanalPro" de ZAP, VivaReal e OLX). Redigitar centenas de imóveis na
  planilha modelo é o maior atrito da implantação desse público.
- **Escolha:**
  - **Rota única:** XML → `WorkbookData` → `.xlsx` oficial em memória (`build_workbook`) → a
    mesma leitura e validação do envio de arquivo (`analyze_workbook` na CLI, `prepare_import`
    no painel, com a conferência dos links de fotos) → `save_draft` como **rascunho**. Nada é
    aprovado sozinho; o gestor confere e aprova como qualquer versão. Não há caminho paralelo
    para o banco, nem mudança no motor conversacional, nos prompts ou em `app/domain/`.
  - **Entradas:** painel (`POST /painel/dados/feed-xml`: arquivo `.xml` ou link, só gestor, com
    CSRF e RLS) e linha de comando (`python -m app.importer vrsync-convert <arquivo|link> --out
    x.xlsx [--report r.json]` e `check-vrsync`, saída 0 só com 0 erros e contas fechando).
  - **XML seguro:** `defusedxml` com DTD, entidades e referências externas proibidas (XXE e
    "billion laughs" recusados com mensagem). Codificação: BOM → `encoding` da declaração
    (ISO-8859-1 lido como windows-1252) → UTF-8 estrito → windows-1252. Com e sem namespace.
  - **Link seguro (`app/adapters/feed_fetch.py`):** só http/https na porta padrão, sem usuário e
    senha; todos os IPs resolvidos precisam ser públicos (inclui IPv4 dentro de IPv6 e NAT64
    `64:ff9b::/96`, que o `ipaddress` considera globais); conexão ao IP conferido (fixado), com
    o nome no `Host` e no SNI (contra DNS rebinding); até 3 redirecionamentos, cada um conferido
    de novo; conexão 5 s, leitura 20 s, total 30 s; sem proxy do ambiente; tipo de conteúdo e
    começo do corpo conferidos (HTML recusado); corte durante o download ao passar do limite.
    O link nunca vai ao log, à auditoria nem à mensagem de erro (pode levar token).
  - **Limites:** `IMPORTER_MAX_FEED_BYTES` (padrão 30 MB, de 1 a 100 MB) e
    `IMPORTER_MAX_PROPERTIES` (D116). Acima do limite de imóveis válidos a importação **falha**
    com a contagem; nunca corta a lista.
  - **Mapeamento (anti-alucinação):** `ListingID` (em maiúsculas) → `codigo`; `Title` → título
    (sem título, "Tipo - Bairro"; sem os dois, de fora); `For Sale` → Venda (exige preço),
    `For Rent` mensal → Locação anual, `Sale/Rent` → só as modalidades com preço; diária e
    `For Vacation` → de fora (o feed não traz capacidade nem tarifas de temporada).
    `PropertyAdministrationFee` → condomínio; `Iptu` (com `period`) ou `YearlyTax` (anual) →
    IPTU mensal, anual dividido por 12 com `ROUND_HALF_UP`. Dinheiro em `Decimal`, só BRL, com a
    regra de separadores (vírgula e ponto: o último é o decimal; só vírgula: decimal; vários
    pontos: milhar; um ponto com 3 dígitos: milhar, com 1 ou 2: decimal); ≤ 0 ou ambíguo =
    ausente. `link_fotos` = `DetailViewUrl` ou a 1ª imagem de `Media`; sem link, de fora.
    Comodidades em três classes por frase inteira normalizada: atributo da unidade, política
    explícita da unidade e **bloqueio** de infraestrutura coletiva (Party Room, Salão de Festas,
    Pet Area, Espaço Pet, Pet Place, Dog Park...) e do ar-condicionado genérico (a coluna é "nos
    quartos"). Nunca marca "Não". Descrição, contato e endereço não entram (dado pessoal).
  - **Relatório:** SHA-256 do XML e do `.xlsx`, hash do catálogo (estável), `lidos = válidos +
    excluídos`, divisão por modalidade, exclusões por motivo com amostra de códigos. No painel,
    o resumo e as exclusões viram avisos do rascunho; a auditoria `vrsync_imported` guarda
    hashes e contagens.
- **Divergências do pedido frente ao repositório (registradas, sem shim):**
  1. Cliente HTTP é `httpx2`/`httpcore2` (extensão `sni_hostname`), não `httpx`.
  2. `defusedxml` já era dependência (sem dependência nova).
  3. A planilha não tem área nem cidade; `ar_quartos` é "nos quartos" (genérico fica vazio).
  4. `link_fotos` é opcional na planilha; `sem_link_fotos` é política do conversor.
  5. `modalidades` vazio vira Temporada; o conversor sempre escreve a modalidade.
  6. O código da planilha é restrito (`^[A-Z0-9][A-Z0-9_-]{0,19}$`): motivo novo `codigo_invalido`.
  7. `SnapshotSource` tem CHECK (`upload`, `google_sheet`): a versão entra como `upload`, com o
     nome do arquivo e o evento `vrsync_imported`; sem migração.
  8. O Caddy limita o corpo a 20 MB: pelo painel, o arquivo fica em 20 MB na prática; por link e
     pela CLI, até `IMPORTER_MAX_FEED_BYTES`.
  9. O VRSync real usa `YearlyTax`; aceitos `Iptu` com `period` e `YearlyTax`.
  10. Variável com o prefixo do importador: `IMPORTER_MAX_FEED_BYTES`.
  11. `build_workbook` grava reais como número da planilha; o conversor calcula em `Decimal` e
      centavos, e a paridade é conferida relendo o `.xlsx` pelo leitor oficial.
  12. Testes de unidade do importador ficam em `tests/unit/importer/`.
  13. O helper anti-SSRF existente (`link_checker`) não tinha checagem de credenciais, de tipo,
      IP fixado nem tempo por fase: adaptador novo que reaproveita resolver e `USER_AGENT`.
  14. Moeda diferente de BRL = ausente (sem conversão).
  15. Título acima de 120 letras é encurtado na palavra com "…" (aviso); bairro acima de 120
      fica vazio (aviso).
  16. O `.xlsx` gerado leva a data de criação, então o SHA-256 dele muda a cada geração; o hash
      do catálogo é o identificador estável do conteúdo.
- **Alternativas descartadas:** gravar o feed direto no banco (dois validadores para manter);
  sincronizar o feed periodicamente como a planilha Google (fica para quando houver demanda,
  sobre esta mesma rota); importar temporada do feed (o VRSync não traz capacidade, tarifas por
  período nem pacotes); classificar comodidades por palavra solta (marcaria "aceita pet" por
  "Pet Area").

## D119 · Demo comercial em um comando (`provision-demo`) e resumo executivo do test-drive

- **Problema:** preparar a demonstração de um cliente novo exigia vários passos manuais (criar a
  imobiliária, perfil, horário, modalidades, importar e aprovar a planilha, criar o link), e ao
  fim do test-drive as conversas são apagadas (D106) sem deixar o que mostrar ao cliente.
- **Escolha (Bloco A, `provision-demo`):**
  - `python -m app.cli provision-demo --operator-email --email --catalog [--name] [--profile]
    [--modalities] [--demo-days 3|7] [--demo-mode] [--demo-limit] [--dry-run] [--json]`
    (`make provision-demo`, contêiner `app`).
  - **Catálogo:** `http(s)://` → feed VRSync pelo fetcher seguro (D118); outro esquema → erro;
    arquivo local → extensão **e** conteúdo precisam concordar (ZIP para `.xlsx`, começo de XML
    para `.xml`). A validação é a oficial: `prepare_import` (planilha) e `prepare_feed_import`
    (feed), `save_draft` e `approve_snapshot`, sem regra duplicada. Qualquer erro do validador,
    zero imóvel válido ou limite estourado falha antes de gravar.
  - **Modalidades:** omitidas → as que têm imóvel válido no catálogo; informadas → todas precisam
    ter imóvel válido, senão falha com o que o catálogo tem.
  - **Perfil JSON:** `razao_social`, `creci`, `endereco`, `horario_atendimento`, `telefone`,
    `regiao_atendida` (perfil institucional, até 200 caracteres) e `horarios_semana` (horário dos
    corretores). Chave desconhecida falha. `email` é aceito e **não gravado** (o produto não tem
    campo para ele; aparece como "não gravado").
  - **Uma transação** com o papel da aplicação e o operador identificado
    (`tenant_session(..., user_id=operador)`, políticas da 0019): imobiliária em implantação
    (D117), rota, aviso de privacidade, gestor, snapshot aprovado, link e auditorias. O convite do
    gestor (Redis) é emitido dentro do bloco: se falhar, nada fica gravado. Sem BYPASSRLS.
  - `--dry-run` monta o mesmo plano (mesmo `catalog_hash`) e não grava nada.
  - **Auditoria** `demo_provisioned`: contagens, modalidades, `source_type`, `source_sha256` e
    `catalog_hash`. A URL do feed nunca vai para auditoria, log, erro, stdout ou `--json`.
- **Escolha (Bloco B, resumo executivo):**
  - `GET /operador/demo/<id>/resumo` (HTML com "Imprimir / Salvar PDF" por `@media print`) e
    `/resumo.json` (download), só para operador; link "Resumo" em cada linha de `/operador/demo`.
  - **Uma função pura** (`app/domain/demo_summary.py:summarize`) calcula a tela ao vivo e o
    retrato congelado. Os fatos (`app/workers/demo_summary.py`) vêm só das conversas dos
    telefones fictícios dos visitantes **deste** link (`demo_visitor.link_id`, com a trava
    `is_test_drive_phone` do expurgo): atendimento real e outros links nunca entram, e os
    relatórios reais continuam excluindo a faixa simulada (`reports._simulated_contacts`).
  - **Métricas e fontes:** visitantes (`demo_visitor`) e aberturas (`demo_link.visits`);
    mensagens recebidas (`message.direction = 'in'`) e respondidas (`out` com
    `origin = assistant`); cota (`messages_used`/`max_messages`); conversas e fora do horário
    (`conversation.first_inbound_at` contra o horário dos corretores, mesma regra do relatório);
    modalidades (`response_sent`: `decision.requested_modality`, senão `search.modality`, senão
    temporada quando houve busca); imóveis mais mostrados (`search_result.results[].code` com o
    `title` do snapshot da busca, top 10, título encurtado em 60 letras); passagens
    (`handoff.reason`); recusas seguras (`decision.action` em `out_of_scope`, `out_of_region`,
    `unsupported_modality`) e frases da IA barradas pelo validador (`validator.rejections`).
  - **Congelamento:** `demo_link.summary_snapshot` (JSONB anulável, migração 0027) gravado na
    transação do expurgo, antes dos DELETEs, nos dois gatilhos (revogação e worker de
    vencimento), uma vez só: link já congelado ou já expurgado não é recalculado. Falhou o
    retrato, o expurgo daquele link é desfeito junto; o worker registra
    `test_drive_expurgo_falhou` (só o id do link e o tipo do erro), segue para os outros links
    (o expurgo LGPD de um não espera o de outro) e tenta de novo no ciclo seguinte.
  - **Origem** no JSON: `ao_vivo`, `congelado_pos_encerramento` ou `indisponivel_legado` (link
    expurgado antes da 0027 ou do kit antigo: 200 com "indisponível", nada estimado).
  - **Zero dado pessoal** no resumo, no retrato e no JSON: só contagens, códigos e títulos de
    imóvel. Nada de telefone, nome, e-mail, IP, texto de conversa, endereço ou CEP (D101), nem o
    rótulo do link (texto livre do operador).
- **Divergências do pedido frente ao repositório (registradas, sem shim):**
  1. `--operator-email` é obrigatório: a transação precisa de um operador ativo para criar a
     imobiliária sem BYPASSRLS e para aprovar o snapshot (aprovador = operador).
  2. `--demo-days` aceita 3 ou 7 (as validades do test-drive são 4 h, 3 dias e 7 dias; 4 h fica
     só no painel).
  3. A CLI roda no contêiner `app` (papel da aplicação), não no `scheduler` como `create-tenant`.
  4. "E-mail duplicado" = e-mail que já tem conta no painel (mais estrito que `create-tenant`,
     que reaproveita a conta).
  5. O catálogo pela CLI não confere os links das fotos (como `importer check`).
  6. Status do link inclui "esgotado" e "expurgado", além de ativo, vencido e revogado.
  7. A situação final da imobiliária é `onboarding` (D117), não `active`.
  8. O JSONB do Postgres não guarda a ordem das chaves: o retrato é igual ao ao vivo em
     conteúdo, não na ordem do texto.
  9. Downgrade da 0027 descarta os retratos (a coluna sai); a volta deixa `NULL`
     ("indisponível").
- **Alternativas descartadas:** criar a imobiliária com o papel de operação (BYPASSRLS fora do
  caminho de requisição, mas sem a garantia da política de operador); recalcular o resumo do
  `audit_log` depois do expurgo (o `audit_log` não guarda telefones, mas cruzá-lo com links por
  `conversation_id` seria frágil e misturaria origens); tabela separada para o retrato (uma
  coluna anulável basta e herda as políticas de `demo_link`).

## D120 · Dossiê LGPD & Governança por imobiliária, derivado do estado real

- **Problema:** antes da assinatura, a objeção mais comum é "meu sócio/jurídico tem medo de IA e
  LGPD". Faltava um documento curto, verificável e sem dado pessoal que mostrasse, com fatos do
  próprio sistema, o que está configurado, quem aprovou o catálogo, por quanto tempo os dados
  ficam e o que depende da imobiliária.
- **Escolha:**
  - **Rotas:** gestor em `GET /painel/dossie-lgpd` e `.json` (`ManagerCtx`: gestor ou operador em
    modo suporte; corretor recebe 403), só da imobiliária da sessão. Operador em
    `GET /operador/imobiliarias/<tenant_id>/dossie-lgpd` e `.json` (prefixo real da gestão de
    imobiliárias, D084); existência conferida pela política de operador (0005) → 404. Anônimo →
    303 `/login`; gestor no `/operador` → 403. Links discretos: aba "Dossiê LGPD" em
    Privacidade (painel) e botão no detalhe e na lista do operador.
  - **Três camadas:** textos fixos e montagem pura em `app/domain/lgpd_dossier.py`
    (`build_lgpd_dossier`); leitura em `app/workers/lgpd_dossier.py` (`collect`, dentro de
    `tenant_session`, papel da aplicação, sem BYPASSRLS); rotas em `app/web/routes_dossier.py` e
    um único template `dossie_lgpd.html` para as duas áreas.
  - **Textos fixos centralizados** em constantes do domínio (propósito, "não constitui parecer
    jurídico", frescor, reemissão, aberturas de seção, papéis, controles, decisões da
    imobiliária, lacunas). O template só tem rótulos de campo.
  - **Régua regulatória mecanizada:** `FORBIDDEN_PATTERNS` (certificado pela ANPD, ISO 27001,
    conformidade garantida/plena, 100% conforme, garantido/a, assegurado/a, sem risco, à prova,
    blindagem) é conferida por teste sobre HTML e JSON renderizados; as três frases obrigatórias
    ("não constitui parecer jurídico", "reflete o estado aferido em", "reemitir após
    alterações") também. O aviso de privacidade é citado como a imobiliária o publicou (texto
    dela, versionado); a régua vale para o texto padrão do produto.
  - **`dossier_sha256`:** SHA-256 do JSON canônico (`sort_keys=True`) de tudo que é fato, sem
    `gerado_em` e sem o carimbo de frescor. Mesmo estado → mesmo hash; pausa, nova aprovação,
    novo evento da trilha ou mudança de provedor na configuração → hash novo.
  - **Trilha por lista fechada:** até 10 eventos de `GOVERNANCE_EVENTS` (catálogo importado,
    aprovado, recusado; feed VRSync; pausa e retomada; situação; criação, suspensão,
    reativação, arquivamento; demo preparada; test-drive criado e expurgado; eliminação de
    titular; retenção). Cada tipo tem um resumo que lê só campos numéricos ou de enumeração
    conhecida; o resto do `payload` (motivo livre do operador, rótulo do link, URL, ids) nunca
    sai. Quem agiu aparece só como papel (`gestor`, `corretor`, `operador`, `sistema`).
  - **Subprocessadores** pela configuração efetiva: nome do provedor, modelo e host público
    (`LLM_PROVIDER`, `WHATSAPP_PROVIDER`, `TRANSCRIBER_PROVIDER`, `SMTP_HOST`, `PUSH_PROVIDER`,
    Google quando configurado, Telegram quando a imobiliária tem o canal ligado), nunca chave.
    Provedor simulado aparece como "Não configurado (provedor simulado neste ambiente)".
  - **Lacunas ditas:** "Não configurado", "Em implantação", "Nenhum registro", "Nenhum catálogo
    aprovado", "Indisponível no painel (atendimento operacional)" (correção de dados do
    titular) e "Não declarado na configuração da aplicação" (localização da hospedagem e de
    cada subprocessador: não é configuração da aplicação).
  - **Papéis:** os textos-base do repositório (SPEC, seção 9, e `politica-de-privacidade.md`)
    dizem controladora/operadora, mas são "texto-base a revisar com advogado" e não há DPA
    assinado (SPEC, seção 13, item 5). A nota de papéis cita esses textos como texto-base e
    deixa a definição formal ao contrato.
  - **Zero dado pessoal:** nada de telefone, nome, e-mail, IP ou texto de conversa (nem do
    test-drive), endereço/CEP de imóvel (D101), URL de feed, hash de senha ou TOTP. O telefone
    institucional do perfil também fica fora (não foi pedido). `tenant_route` é global e sem RLS:
    a leitura do slug filtra `tenant_id` explicitamente (o teste de isolamento pegou a falta).
  - **Impressão:** `@page A4` com margem 10 × 12 mm e tipografia compacta só no `@media print`
    (paleta e fontes do `painel.css`, sem CDN). Pior caso medido no Chromium (aviso padrão
    completo + 10 eventos): 2 páginas, sem estouro lateral, trilha em 1 linha por evento
    (`scripts/dossie_pdf_a4.mjs`, chamado pelo teste quando há Node + Playwright).
- **Limites conhecidos:** um aviso de privacidade personalizado muito maior que o padrão pode
  passar de 2 páginas (o texto da imobiliária não é cortado). A emissão do dossiê pelo operador
  não grava `support_access` (não há dado pessoal na tela, como no resumo do test-drive, D119).
- **Alternativas descartadas:** PDF gerado no servidor (dependência pesada; a impressão do
  navegador basta); guardar o dossiê emitido no banco (o hash já permite conferir uma cópia
  contra o estado); despejar o `payload` da auditoria com máscara (lista fechada é mais segura
  que lista de bloqueio).

## D121 · Governança Fase 1, Etapa 1: máscara única de ator, verificador da corrente fora do banco, restauração isolada e fronteira do domínio

- **Problema:** a integridade do `audit_log` só era conferida dentro do Postgres
  (`audit_log_verify`), sem diagnóstico para o operador; o exercício de restauração
  (`make restore-drill`) roda no Postgres em uso; a pureza de `app/domain/` era só regra
  escrita; e cada tela mostrava "quem fez" com seu próprio dicionário de papéis.
- **Escolha:**
  - **`app/domain/actor_mask.py`** é a única fonte do rótulo de ator: `gestor`, `operador`,
    `sistema`. `corretor` vira `gestor` ("pessoa do lado da imobiliária"); valor
    desconhecido, vazio ou não textual vira `sistema`. O Dossiê LGPD (D120) e o seu loader
    passam a usá-la. **Divergência registrada:** a D120 mostrava `corretor` à parte; a
    especificação desta fase pede exatamente três rótulos.
  - **`app/domain/audit_integrity.py`** (puro) recalcula cada elo com a fórmula da migração
    0001 (`sha256(prev || concat_ws('|', …))`). Os campos chegam já como o Postgres os escreve
    em texto (`payload::text`, `to_char(... AT TIME ZONE 'UTC')`): o JSON canônico do `jsonb`
    não é reimplementado em Python. Cada elo é comparado com o hash **guardado** do anterior,
    na mesma ordem de checagem de `audit_log_verify` (seq → prev_hash → hash). Uma
    adulteração aparece só no elo adulterado. `ChainVerifier` recebe um elo por vez (lotes de
    1000 com `yield_per`).
  - **CLI** `python -m app.cli verify-audit-chain [--tenant-id UUID] [--json]`: saída 0
    íntegra, 1 quebrada. Diagnóstico com `ok`, `total_checked`, `tenants_checked` e
    `broken_links[{tenant_id, seq, reason, actor}]`, sem payload. Com `--tenant-id` usa o
    papel da aplicação (RLS); sem ele, `DATABASE_OPS_URL` (scheduler), como `create-tenant`.
  - **`scripts/test-restore.sh` + `make test-restore`:**
    - sobe um Postgres 16 descartável numa rede Docker `--internal`, com senhas aleatórias e
      o mesmo `init-roles.sh`;
    - restaura com o mesmo `restore-backup` da VPS (o `--swap` só no descartável) e o
      volume `backups` montado só leitura;
    - confere `alembic current` = head, as tabelas essenciais e `verify-audit-chain`;
    - imprime RPO/RTO observados e destrói tudo no `trap EXIT`.
    Frase do backup e chaves S3 vão por `-e NOME`, herdadas, fora da linha de comando.
  - **`tests/unit/test_module_boundaries.py`** lê `app/domain/**/*.py` com `ast.parse` e
    recusa imports de `app.web`, `app.workers`, `app.adapters`, `fastapi`, `starlette` e
    `sqlalchemy`, também dentro de função e de `TYPE_CHECKING`. A allowlist de exceções
    legadas está vazia (o levantamento não achou nenhuma). `app.core.config.TIMEZONE` e
    `app.core.masking` continuam permitidos.
  - **`docs/governanca-operacional.md`** (ligado ao runbook): monitor externo do `/health`,
    custódia e rotação de todas as chaves do `.env.example` (mais a futura chave do
    checkpoint Merkle), dois relógios de retenção, Game Day trimestral e matriz de gatilhos.
- **Alternativas descartadas:**
  - Chamar `audit_log_digest` do banco a partir da CLI: não provaria nada fora do banco.
  - Reimplementar o texto canônico do `jsonb` em Python: frágil com números e Unicode.
  - Testar a restauração no Postgres em uso com outro nome de banco: compartilha recursos e
    credenciais de produção.

## D122 · Cockpit do operador `/operador/saude`: semáforo por imobiliária e bloco da plataforma

- **Problema:** o `/operador` (RF23) mostra a saúde do atendimento, mas não responde as
  perguntas de governança antes de vender e de renovar:
  - o catálogo em uso é de quando, e de que versão?
  - há rascunho esquecido?
  - quantos test-drives estão abertos?
  - qual versão está rodando?
  - o Postgres e o Redis respondem em quanto tempo?
- **Escolha:**
  - **Rotas novas** `GET /operador/saude` (HTML com filtro por semáforo e link "Cockpit" no
    menu do operador) e `GET /operador/saude.json` (`formato: "operador-saude/1"`,
    `gerado_em`, `janelas`, `global`, `tenants`). Elas existem ao lado do `/operador`, que
    continua sendo a "Saúde" do RF23. RBAC do `/operador`: anônimo → 303 `/login`, gestor →
    403, operador → 200. Resposta `no-store`.
  - **Domínio puro** `app/domain/operator_health.py`, com constantes
    `RECENT_ERROR_WINDOW_HOURS = 24`, `PENDING_DRAFT_WARN_DAYS = 7` e
    `STALE_CATALOG_WARN_DAYS = 90`.
    - **Vermelho:** imobiliária `active` sem catálogo aprovado, ou erro crítico (agora ou
      nas últimas 24 h).
    - **Amarelo:** rascunho pendente há 7 d ou mais, catálogo aprovado há 90 d ou mais, ou
      pausa.
    - **Verde:** o resto.
    - **Ordem:** vermelho, amarelo, verde; depois por nome. Idades em dias com uma casa,
      truncadas (6 d 23 h 59 min = 6,9 d, não 7).
  - **"Erro crítico"** usa os sinais reais do RF23 (`app/workers/health.py`), não um contador
    novo:
    - com hora: mensagem não entregue ao cliente (`delivery_status = failed`,
      `delivery_status_at`), que é a janela de 24 h;
    - sem hora (estado atual, conta como agora): tarefa na fila de falhas do Redis e
      mensagem recebida parada há mais de 10 min.
  - **"Erros de importação em 24 h"** são os eventos da trilha `sheet_sync_failing` (planilha
    Google) e `calendar_feed_failing` (iCal). A validação de upload recusada não fica gravada
    (o gestor vê o erro na hora); por isso não entra. **Divergência registrada.**
  - **Links de test-drive ativos** usam `td.link_status` (o mesmo do `/operador/demo`), não
    uma regra paralela.
  - **`APP_GIT_SHA`** (novo em `Settings`, `.env.example` e compose; vazio → "não informado").
  - **Latência:** PG e Redis com `perf_counter` em volta do mesmo `ping` do `/health`, com o
    tempo limite `HEALTH_TIMEOUT_SECONDS`. Sem banco, o JSON sai 200 com a falha no bloco
    global e a lista vazia.
  - **Leitura** com o papel da aplicação, como o RF23: a lista vem da política
    `tenant_operator_read` e os números de `tenant_session` por imobiliária. Sem BYPASSRLS no
    caminho de requisição.
  - **Sem pessoa:** nome é só o da imobiliária. Nada de telefone, e-mail, texto, endereço/CEP
    (D101), URL de feed, `file_name` de snapshot ou segredo. O teste planta tudo isso e confere
    HTML e JSON.
- **Alternativas descartadas:**
  - Estender o `/operador`: misturaria atendimento com governança e mudaria uma tela em uso.
  - Contador próprio de erros: duplicaria sinais que o RF23 já lê.
  - Papel de operações (BYPASSRLS) na rota: proibido no caminho de requisição.

## D123 · Livro de decisões (`decision_ledger`): uma linha por turno, depois do commit, fail-open

- **Problema:** consumo, fallback e passagem só existiam espalhados no `audit_log` e nos logs.
  A trilha é imutável e longa (12 meses), não serve para métricas de 30 dias, e não se mede
  custo por modelo sem varrer payloads.
- **Escolha:**
  - **Tabela `decision_ledger`** (migração 0028, reversível).
    - Colunas: `tenant_id`, `correlation_id`, `created_at`, `is_test_drive`,
      `snapshot_version`, `catalog_hash`, `intent`, `rule_applied`, `validator_outcome`
      (CHECK: approved/rejected/fallback/skipped), `handoff_reason`, `llm_model`,
      `prompt_version`, `tokens_in`/`tokens_out`, `latency_ms`, `property_codes` (JSONB),
      `elevated_event` e `elevated_details` (JSONB, só em turno elevado; CHECK
      `elevated_event OR elevated_details IS NULL`).
    - FORCE RLS `tenant_isolation`. `rentaldesk_app` sem UPDATE, DELETE e TRUNCATE.
    - Índices `(tenant_id, created_at DESC)` e `(created_at)`.
    - **Não tem `conversation_id`:** não liga o turno a uma pessoa, e a exclusão do titular
      não precisa mexer no livro.
  - **Saneamento puro** em `app/domain/decision_ledger.py`:
    - categorias por regex fechada (texto livre vira `outro`);
    - códigos de imóvel no formato da planilha (`^[A-Z0-9][A-Z0-9_-]{0,19}$`), no máximo 20;
    - segunda trava com `mask_pii` e recusa de 10+ dígitos seguidos (telefone, CPF);
    - `elevated_details` só com chaves de `ELEVATED_KEYS`: tentativas, nº de recusas, códigos
      do validador da lista fechada, fallback, motivo da passagem (enum), IA indisponível,
      fallback de recusa.
    - O teste de unidade pegou CPF e e-mail passando pela regex antiga, e a trava entrou.
  - **Resultado do validador:**
    - `skipped`: sem frase do LLM;
    - `approved`: aprovada de primeira;
    - `rejected`: alguma recusa, depois aprovada;
    - `fallback`: frase fixa.
    `is_test_drive` = telefone simulado (simulador do operador e test-drive, D106).
  - **Ponto de gravação, mínimo e pós-commit:**
    - `ResponsePipeline.handle` passa a **devolver** o registro (montado só lendo o
      `TurnResult`, dentro de try/except);
    - `ConversationProcessor` mede o turno e chama `DecisionLedgerWriter.record` só depois
      do `_save(processed=True)`, a última transação do turno, numa `tenant_session` própria;
    - qualquer erro vira o log `decision_ledger_falhou` com o tipo do erro e o
      `correlation_id`, e a resposta já enviada não muda.
    Turno desfeito (falha no envio ou no commit final) não grava nada (anti-fantasma, testado).
  - **Toggle:** `DECISION_LEDGER_ENABLED=false` por padrão (worker sem writer). Produção
    liga. Prompts, regras e testes conversacionais e de ouro sem mudança.
  - **Expurgo** no scheduler (`expurgo_livro_decisoes`, a cada hora, papel de operações):
    - `DELETE ... WHERE id IN (SELECT id ... WHERE created_at < :cutoff ORDER BY created_at
      LIMIT :batch_size)`, com um commit por lote e pausa de 0,05 s entre lotes;
    - `DECISION_LEDGER_RETENTION_DAYS` (30 a 365, padrão 180) e
      `DECISION_LEDGER_PURGE_BATCH_SIZE` (1 a 5000, padrão 500).
  - **Latência:** P95 de 20 turnos com o livro desligado e ligado, no teste de integração.
    O delta medido ficou no ruído (abaixo de 20 ms), então a gravação síncrona pós-commit
    fica. Se o delta passar de 20 ms em produção, a recomendação é mover o `record` para um
    `asyncio.create_task` com fila limitada (ou um stream do Redis), mantendo o fail-open.
- **Divergências registradas:**
  - `prompt_version` = versão do esquema da extração (`extracao-v1`): não há versão de prompt
    separada no repositório.
  - "Commit do turno" é o `_save(processed=True)`: o pipeline faz várias transações curtas
    (envio, estado, passagem), e essa é a última.
- **Alternativas descartadas:**
  - Gravar dentro da transação do turno: falha do livro derrubaria a resposta.
  - Derivar do `audit_log`: payload grande, imutável e com retenção longa.
  - Coluna PG ENUM: o repositório usa CHECK com `check_in`.

## D124 · Consumo no Cockpit: só do livro de decisões, real separado de test-drive, limiares com amostra mínima

- **Problema:** o operador não via custo nem qualidade por imobiliária: quantos turnos, quantos
  caíram em fallback ou recusa, quantos passaram ao corretor, a latência e os tokens por
  modelo. A Fase 1 proíbe uma segunda instrumentação (Prometheus, contadores no Redis).
- **Escolha:**
  - **Fonte única:** `decision_ledger` (D123). Duas consultas agregadas por imobiliária, em
    `tenant_session` no papel da aplicação, como o resto do Cockpit:
    - totais por `is_test_drive`, com `count(*) FILTER` (elevados, fallback ou recusa,
      passagem) e `percentile_cont(0.95)` da latência;
    - tokens por `is_test_drive` e `llm_model` (sem modelo vira `sem modelo`).
    O livro não ganha política de leitura do operador: menos privilégio, e o laço por
    imobiliária já existe.
  - **Domínio puro** `app/domain/metering.py`:
    - `METERING_WINDOW_DAYS = 30`, `FALLBACK_WARN_PCT = 5.0`, `FALLBACK_CRIT_PCT = 10.0`,
      `MIN_REAL_TURNS = 20`;
    - `pct` devolve `None` sem turnos (nunca divide por zero), com uma casa;
    - `fallback_level`: `amostra_insuficiente` abaixo de 20 turnos reais; senão `critico` a
      partir de 10 %, `atencao` a partir de 5 %, `ok`. Os limites são inclusivos.
  - **Fallback/recusa** = `validator_outcome` em `rejected` ou `fallback` (os mesmos de
    `ELEVATED_OUTCOMES`). Só turnos reais entram no alerta; o test-drive aparece à parte.
  - **Semáforo (D122):** `critico` acrescenta um motivo vermelho e `atencao` um amarelo.
    Com amostra insuficiente nada muda, então imobiliária nova não acende por 1 turno ruim.
  - **Formato:** `operador-saude/1` ganha chaves (não muda as existentes): `janelas.consumo`,
    `consumo` global e `tenants[].consumo` (`real`, `test_drive`, `alerta_fallback`).
  - **Dossiê D120:** uma linha na retenção diz se o livro está ligado, o prazo
    (`DECISION_LEDGER_RETENTION_DAYS`) e que não guarda dado pessoal. Continua em 2 páginas A4.
- **Divergências registradas:**
  - A P95 da plataforma não é a P95 de todos os turnos: é a **pior P95 entre as
    imobiliárias**. A P95 de verdade exigiria ler o livro de todas as imobiliárias numa
    consulta só (papel com BYPASSRLS ou política nova), e o Cockpit roda no papel da
    aplicação. A tela e a docstring dizem isso.
  - "Turnos elevados" = `elevated_event` do livro (recusa, fallback ou passagem ao
    corretor), não só fallback.
- **Alternativas descartadas:**
  - Contadores no Redis ou métricas Prometheus: duplicariam a instrumentação.
  - Política `decision_ledger_operator_read`: mais privilégio só para uma P95 global exata.
  - Limiar sem amostra mínima: 1 fallback em 3 turnos pintaria de vermelho uma imobiliária
    recém-ativada.

## D125 · Mídia da landing gerada do produto real, com catálogo fictício e relógio congelado

- **Problema:** a seção "Veja na prática" da landing (`marketing/site/`) tinha 4 espaços
  reservados. Montagem à mão envelhece, pode vazar dado de cliente e não se refaz igual.
- **Escolha:**
  - **Um comando:** `make marketing-media` (`scripts/gerar_midia_marketing.sh`). Sobe tudo
    descartável: Postgres 16 novo (`initdb` numa pasta temporária, porta livre, senhas da
    execução, `init-roles.sh`), Redis sem persistência, `alembic upgrade head`, app e worker
    reais com `LLM_PROVIDER=fake`. O `trap EXIT` derruba tudo e apaga a pasta, com sucesso ou
    falha. Na falha, os logs vão para `/tmp/marketing-media-logs-<data>`. Nenhum banco existente
    é tocado: o seed (`scripts/marketing_demo_seed.py`) recusa rodar sem
    `MARKETING_MEDIA_EPHEMERAL=1`, que só o orquestrador define.
  - **Caminho real:** imobiliária "Imobiliária Maré Alta · Litoral Norte" e casas MA-101, MA-102,
    MA-204 e MA-305, inventadas, sem endereço nem CEP (D101), com e-mails `.example`.
    O catálogo passa por `prepare_import` e `save_draft`, e o gestor aprova no painel, em cena.
    O link de test-drive é criado por `insert_link`. A conversa passa pela fila, pelo pipeline,
    pela busca, pelos cards Jinja e pelo validador. A passagem aparece em `/painel/passagens`.
    O operador revoga o link e o resumo (D119) aparece já expurgado.
  - **Um desvio, registrado:** o visitante é criado pelo seed com o telefone fictício fixo
    `+550099999090001` (sub-faixa do test-drive) e o cookie de `/demo/entrar/{token}`, em vez
    do número sorteado por `visitor_phone`. A ficha da passagem mostra esse número, e sorteado
    ele mudaria a cada geração.
  - **Determinismo:**
    - Postgres, app, worker e seed leem a hora pelo **libfaketime**
      (`FAKETIME_TIMESTAMP_FILE`, relido a cada 1 s). O roteiro reancora o relógio em
      10/12/2026 (10:00, 10:05, 10:09:30 e 10:15) antes de cada cena. O seed roda com o relógio
      parado, então a planilha e o código de conferência saem iguais.
    - O vídeo é feito de **capturas** em sequência (Playwright, 390×844, escala 2), sem gravação
      de tela, com durações fixas.
    - Os quadros são compostos num palco HTML de 720×1280: faixa de legenda e moldura neutra,
      sem marca.
    - O ffmpeg roda com uma thread e `bitexact`: H.264 main 3.1, yuv420p, sem áudio,
      `+faststart`, sem metadados.
    - Resultado: dois passes limpos dão SHA-256 idênticos nos 4 WebP **e no MP4**.
  - **Pasta versionada:** `marketing/site/assets/demo-AAAA-MM/`. Mídia nova vai para uma pasta
    nova, porque `/assets/*` tem cache `immutable` de 30 dias.
- **Dependências novas (só de desenvolvimento, fora da imagem):** `libfaketime` (pacote
  `faketime` do apt), `ffmpeg` com libx264 e libwebp, `redis-server` e Postgres 16 no host. O
  script confere cada uma e para com mensagem clara se faltar. A renderização depende das
  fontes do sistema: outra máquina gera arquivos válidos, mas não byte a byte iguais.
- **Alternativas descartadas:**
  - Gravar a tela (`recordVideo`): o tempo real entra no vídeo e dois passes nunca batem.
  - Imitar a tela do WhatsApp ou de um aparelho de marca: a moldura é genérica e mostra só o
    produto.
  - Usar dados de uma imobiliária cliente: exigiria autorização e expurgo. O catálogo
    inventado resolve sem risco.
  - `docker compose` para o ambiente: depende de Docker no host e deixaria volumes. `initdb` em
    pasta temporária some inteiro com o `trap`.

## D126 · Validador lê a frase como o cliente a vê: sem invisíveis, sem sósias, links normalizados

- **Problema (achado da suíte adversarial):** `validate_phrase` comparava a frase do escritor com
  as palavras proibidas e o padrão de link depois de um `_fold` que (a) mantinha caracteres
  invisíveis de formatação (Unicode `Cf`: espaço/juntor de largura zero, *word joiner*, BOM,
  hífen suave), (b) aplicava minúsculas **antes** da decomposição de compatibilidade, deixando
  letras matemáticas (`𝐃𝐞𝐬𝐜𝐨𝐧𝐭𝐨`) virarem maiúsculas ASCII fora do padrão de palavra, e (c) não
  tratava sósias cirílicos/gregos (`descоnto` com "о" cirílico). O link era conferido no texto
  cru. Resultado: o cliente lia "Desconto liberado", "Confirmado" ou um `www.` e o validador
  aprovava. Na cadeia real (webhook → motor → envio), o cliente **recebia** a frase.
- **Escolha (menor correção, sem regra nova):** `_fold` remove `Cf`, aplica NFKD antes das
  minúsculas e traduz uma tabela curta de sósias cirílicos/gregos para o latim; o link passa a
  ser conferido no texto dobrado; frase só de invisíveis é `empty`. As listas de palavras, os
  códigos de rejeição e o caminho do motor não mudam. A frase enviada continua a original: a
  normalização serve só para conferir.
- **Alternativas:** tabela completa de *confusables* do Unicode (dependência nova ou arquivo
  grande, para letras que o cliente brasileiro não vê); recusar qualquer letra fora do latim
  (regra nova, recusaria emoji com juntor e nomes estrangeiros legítimos).
- **Fica de fora (risco residual, decisão de negócio):** ofuscação **visível** (`d e s c o n t o`,
  `d.e.s.c.o.n.t.o`) e flexões fora da lista (`descontinho`). Ampliar a lista é regra de negócio
  (SPEC, seção 7, item 3), não correção.
- **Testes:** `tests/unit/test_adversarial_guardrails.py` (evasões, truques já barrados, frases
  legítimas que continuam aprovadas) e o caso `desconto_invisivel` em
  `tests/integration/test_adversarial_guardrails.py` (cadeia real; VERMELHO sem a correção).

## D127 · Atividade do Atendimento: régua nacional fixa, lida só do livro de decisões

- **Contexto:** o gestor quer ver, sem planilha, quanto do atendimento do assistente caiu fora do
  expediente, quantos casos passaram ao corretor, quais imóveis mais apareceram e quantas vezes
  as travas agiram. Sem migração e sem tocar no motor.
- **Escolha:** página `GET /painel/atividade` (só gestor, `ManagerCtx`; `?dias=7|30`, padrão 30;
  sem comparação com o período anterior), lendo apenas `decision_ledger` (migração 0028):
  - **atendimento** = uma linha do livro = um turno respondido a cliente real
    (`is_test_drive = false`). O `correlation_id` é novo a cada turno, então o livro não liga
    turnos à mesma conversa: a página conta respostas enviadas, não conversas, e diz isso no
    rodapé;
  - **fora do horário** por régua única em `app/domain/activity.py`, no fuso America/Sao_Paulo:
    seg–sex 09:00 ≤ hora < 18:00, sáb 09:00 ≤ hora < 13:00; domingo e os feriados nacionais de
    data fixa (1/1, 21/4, 1/5, 7/9, 12/10, 2/11, 15/11, 20/11, 25/12) ficam fora. Sempre
    absoluto + percentual ("34 de 120 atendimentos fora do horário (28%)"), arredondamento
    meio-para-cima;
  - **passagens** = linhas com `handoff_reason`; **top 5** = `property_codes`, um por turno,
    empate pelo código; **travas** = `validator_outcome` em `rejected`/`fallback`;
  - estado vazio desenhado, com a contagem de turnos de test-drive à parte; aviso quando
    `DECISION_LEDGER_ENABLED` está desligado.
- **Por que não o horário da imobiliária:** a página Resultados (RF30) já usa o horário e o
  plantão configurados. Aqui a pergunta é "quanto caiu fora do expediente típico", comparável
  entre imobiliárias e independente de configuração.
- **Alternativas:** feriados móveis e regionais (calendário por UF/município: regra nova e
  dependência); juntar turnos por conversa via `messages` (lê texto e contato, foge do
  "só livro"); contar bloqueios de endereço do D101 como trava (o livro não tem marca própria
  para eles; contar exigiria mudar o motor).
- **Fica de fora:** feriados móveis (Carnaval, Sexta-feira Santa, Corpus Christi) contam como
  dia útil; bloqueios D101 não entram em "travas".
- **Testes:** `tests/unit/test_activity.py` (limites de horário, UTC→Brasília, feriado,
  arredondamento, agregação) e `tests/integration/test_panel_activity.py` (agregação exata,
  formato, estado vazio, isolamento, zero dado pessoal, acesso).


## D128 · Camada de negócio dos processos (P-xx, L0/L1/L2) sobre os modelos AC-xx, com trava no CI

- **Contexto:** pedido do produto (20/12/2026) de uma arquitetura de processos "viva" com visão de
  CEO: taxonomia `P-01..P-08` (produto), `P-10..P-13` (comercial), `P-20..P-23` (estratégico), fichas
  de uma página, regras `DMN-01..DMN-06`, prontidão para process mining e um teste que quebre o CI
  quando a documentação apontar para código que sumiu. O repositório já tinha a arquitetura em
  níveis da D095 (`AC-xx`, `DMN-xx.x`), gerada por `docs/processos/fonte/` e servida em `/fluxo`.
- **Escolha:** os `AC-xx` continuam sendo o **modelo técnico** (BPMN/DMN gerados, fonte de `/fluxo`);
  os `P-xx` viram a **camada de negócio** em Markdown, em `docs/processos/` (`L0-CADEIA-DE-VALOR-CEO.md`,
  `L1/`, `L2/`, `ECOSSISTEMA-E-JORNADAS.md`, `PAINEL-BPM-OPERACIONAL.md`, `PROCESS-MINING-READINESS.md`).
  Cada ficha L1 aponta para os `AC-xx` que a desenham. Regra sem ponto (`DMN-04`) é da camada de
  negócio; com ponto (`DMN-04.1`) é tabela gerada do `AC-04`.
  - Status obrigatório por ficha: `em_producao`, `planejado_ciclo_2`, `backlog`, `congelado`,
    `operacao_ceo`. Itens futuros marcados `[Alvo Ciclo 2]`, `[Backlog]`, `[Alvo futuro]` ou
    `[Congelado]`, fora da trava.
  - `tests/unit/test_processos_bpm.py` (só `xml.etree`, `pathlib`, `re`): XML BPMN 2.0/DMN 1.3
    válido e sem referência quebrada; cópia de `app/web/static/fluxo/` idêntica ao original; L0 ↔ L1
    ↔ L2 completos; caminhos da rastreabilidade existem; sem telefone, CNPJ, CPF, e-mail ou domínio
    real nas fichas.
- **Correções da taxonomia recebida:** o chat do site já existe (D082), então P-08 só congela a
  vitrine regional; test-drive é D106/D117/D119 (D097 é arquivar imobiliária, que entra em P-04);
  "amortecimento de notificação" por horário não existe no código (DMN-03 diz isso); valores dos
  planos não entram no repositório (ficam no controle do CEO).
- **Regras do Ciclo 2 não inventadas:** DMN-04, DMN-05 e DMN-06 têm só as linhas que o produto já
  fixou (D101, C04, regra 2 do `CLAUDE.md`); o resto é INCOMPLETE_PLAN até o SPEC.
- **Alternativas:** `.bpmn`/`.dmn` escritos à mão em `docs/processos/modelos/` (segunda fonte da
  verdade ao lado do gerador da D093, e desenho de P-02 duplicado com AC-02); renumerar os `AC-xx`
  para `P-xx` (quebra `/fluxo`, os PNG e `tests/integration/test_fluxo.py`); suíte BPMS ou
  ferramenta de process mining (dependência e custo sem volume que justifique).

## D129 · Ciclo 2: Tela-Ponte `/i/{slug}/{ref}`, kit de divulgação e captura de lance sem negociar

- **Contexto (Ciclo 2, P-05):** a placa na rua, o post e o PDF precisam de um link curto que
  mostre o imóvel aprovado e leve ao WhatsApp do atendimento, sem expor endereço, sem rastrear
  pessoa e sem quebrar quando o imóvel sai do catálogo.
- **Escolha:**
  - **Rota pública `GET /i/{slug}/{ref}`** (sem login), renderizada no servidor, com Open Graph
    próprio do imóvel (`og:title` "Tipo · Bairro — Cód. REF", `og:description` "valor aprovado ·
    selo", `og:image` absoluta: a foto do cadastro quando o `link_fotos` é `https://` terminando
    em imagem, senão a reserva editorial local `static/divulgacao/og-imovel.png`, gerada por
    `make divulgacao-og`). Sempre `X-Robots-Tag: noindex, nofollow`. Sem cookie (não usa
    `render`, que grava o CSRF), sem formulário, sem script (CSP `default-src 'none'`, só CSS
    próprio e imagens `https:`) e sem HTTP externo na renderização.
  - **DMN-04 (`app/domain/sharing.decide_listing`, puro):** imobiliária fora de serviço
    (suspensa/arquivada, D097) → 404; imóvel no catálogo aprovado em uso → Tela-Ponte; código
    presente num snapshot `approved`/`superseded` e ausente do ativo → fallback gentil ("Este
    imóvel não consta mais neste plantão — veja opções semelhantes") com até 3 aprovados do
    mesmo bairro ou da mesma faixa (±30%) e o botão do WhatsApp; rascunho nunca aprovado,
    inexistente, slug desconhecido ou código malformado → **o mesmo 404** em texto puro. Não
    precisou de `published_at`: o histórico de snapshots aprovados já responde.
  - **Redirect fechado `GET /i/{slug}/{ref}/go/{destino}`:** só `whatsapp` (`wa.me` do número
    da conta WhatsApp da imobiliária, com "Olá! Vi o imóvel cód. REF e quero saber mais.") e
    `site` (o `link_fotos` aprovado, só `http(s)://host` sem usuário/senha, espaço, aspas ou
    sinais de HTML; só imóvel ativo). Nenhum parâmetro da requisição entra no destino. Qualquer
    outro destino é 404. O Botão 2 só aparece com link válido.
  - **Telemetria anônima `share_counter`** (migração 0029, FORCE RLS): contagem diária por
    imóvel, origem, tipo de visitante e evento; sem IP, User-Agent, cookie ou pessoa.
    - Origem `?src=` em lista fechada (`placa`, `social`, `pdf`, `bio`, `portal`, `direto`); o
      resto vira `direto`.
    - Tipo de visitante classificado em memória pelo User-Agent (que não é guardado):
      `preview_social` (WhatsApp, facebookexternalhit, Facebot, Twitterbot, TelegramBot,
      LinkedInBot, Slackbot, Discordbot...), `outro` (robôs, `curl`, sem navegador) e
      `visitante_humano`.
    - `view` e `fallback_view` só contam visitante humano; prévia de link conta à parte
      (`preview_social`); outros robôs não contam a abertura. Cliques contam o tipo de quem
      clicou.
    - `INSERT ... ON CONFLICT DO UPDATE count + 1`, fail-open (erro vira log e a página segue).
  - **Limite discreto por IP:** janela fixa de 1 minuto no Redis, com a chave sendo o hash do IP
    (`SHARE_RATE_PER_MINUTE`, padrão 60; 0 desliga); estourou → `429` com `Retry-After`,
    aplicado antes de procurar o slug (não revela existência). Redis fora do ar não derruba a
    placa.
  - **Slug imutável:** gatilho `tenant_slug_immutable` (o papel da aplicação já não tinha UPDATE
    na coluna; agora vale para todos), porque o link vai impresso.
  - **D101:** a vista pública usa só título, tipo, bairro, região atendida, tipologia, valores e
    atributos aprovados. Rua, número, CEP e observações livres nunca entram; se o título
    repetir o endereço ou o CEP, vira "Tipo · Bairro" (`sharing.public_title`).
- **Divergências do pedido (fidelidade a `marketing/CAPACIDADES.md`):**
  - Selo "Valor e disponibilidade conferidos · Plantão 24h" virou **"Valor conferido na ficha
    aprovada · Atendimento 24h"**: a disponibilidade é sujeita ao corretor e o calendário pode
    estar vencido (C04, C07); o 24 h é do atendimento automático (C01), não de um plantão
    humano. A Tela-Ponte mantém o aviso "Valores e disponibilidade sujeitos à confirmação do
    corretor".
  - Tipologia sem m²: o catálogo não tem área. Temporada mostra "diárias a partir de" a menor
    diária aprovada de período ainda vigente, ou a frase sem número quando não há tarifa futura.
  - Sem coluna nova de URL do site: o `link_fotos` já é "link público das fotos ou do anúncio".
- **Alternativas descartadas:** guardar IP ou User-Agent para deduplicar (dado pessoal, fora
  do escopo); contar no Redis e despejar no banco (dois lugares para a mesma verdade);
  `HEAD` na foto para validar a `og:image` (HTTP externo síncrono na renderização); usar o
  `render` do painel (gravaria o cookie de CSRF numa página pública).
- **Testes:** `tests/unit/test_sharing.py` (DMN-04, origem, destino, classificador, links,
  vista pública, D101, semelhantes) e `tests/integration/test_tela_ponte.py` (ativo + OG +
  reserva da imagem, retirado, 404 iguais, suspensa/arquivada, isolamento, contagem por tipo
  de visitante, redirect fechado, 429, zero `Set-Cookie`, Botão 2, slug imutável).
- **Kit "Divulgar este imóvel" (P-06, DMN-05 em `app/domain/divulgacao.py`, puro):**
  - `/painel/imoveis` (gestor e corretor; busca e 30 por página) lista só o catálogo aprovado em
    uso. Rascunho, retirado e imóvel de outra imobiliária → 404; imobiliária suspensa ou
    arquivada → 403 (o link impresso cairia no 404 da Tela-Ponte).
  - Formatos com texto fixo (`divulgacao-v1`, Jinja `StrictUndefined`, sem LLM): `post_completo`
    (Facebook/grupos), `status_curto` (Status/Instagram, até 2 linhas), chamada de portal no
    **Modo Número** (sem link: "informe o cód. REF"), links por origem (`?src=bio`,
    `?src=portal`, `?src=social`) e assinatura. Placa A4 (alto contraste, sem foto, QR
    `?src=placa`) e Ficha Oficial A4 (tabela de atributos, foto direta quando houver, QR
    `?src=pdf`, data de emissão), ambas imprimíveis numa folha pelo navegador.
  - QR em SVG gerado no servidor com `segno` (já era dependência, pinada no `uv.lock`, usada no
    TOTP): nenhuma API externa e nenhuma dependência nova.
  - Regras DMN-05: (1) valores, códigos e datas só do template; (2) endereço, número, CEP ou
    observação livre em qualquer campo → bloqueio fail-closed (`PrivateLeakError`, o imóvel sai
    da lista; placa e ficha respondem 409); (3) onde há valor, há "sujeito à confirmação do
    corretor" (C04); (4) CRECI só aparece quando cadastrado no perfil institucional; o portal
    recebe só a chamada sem link, porque cada portal tem regra própria de URL no anúncio.
  - A ficha com foto direta libera `img-src https:` só naquela página do painel.
- **Captura de lance/proposta (P-02 subfluxo, DMN-02 em `app/domain/proposal.py`, puro):**
  - Detecção determinística sobre o texto dobrado: valor ("ofereço 450 mil", "pago 3.200",
    "fecha por 2 mil"), permuta ("aceita carro?"), desconto ("faz desconto?") e condição
    ("sem caução", "à vista", "financiamento", "entrada", "parcelado"). Verbos de orçamento
    ("tenho", "pago", "dou") só contam com imóvel em foco: sem foco é orçamento de busca. Abaixo
    de R$ 100 não é lance.
  - O motor troca a intenção para proposta/negociação mesmo que a IA tenha anotado busca ou
    conversa, e responde com **template versionado e imutável** (`proposta-v1`), um dentro e
    outro fora do horário, conferido literalmente nos testes de ouro `F-LANCE-01..04`. O valor
    citado nunca volta ao cliente; o assistente não aceita, recusa nem comenta.
  - Passagem por pagamento com cartão ou chave Pix na mensagem segue a regra D078, sem virar
    proposta.
  - **Horário da proposta** = plantão configurado da imobiliária aberto **e** dentro da régua
    nacional da D127 (DMN-03). Promete "retorna em breve" só quando os dois dizem que há gente;
    o aviso ao corretor continua o da passagem (fora do plantão, a contagem começa na abertura).
  - Tabela `proposal` (migração 0030, FORCE RLS, retenção D097 limpa o trecho junto com as
    mensagens; exclusão do titular apaga em cascata; exportação do titular lista as propostas):
    imóvel, tipo, valor citado em centavos, condições, trecho literal mascarado (até 280),
    flag de horário, `pendente`/`retornado` com quem e quando, qualificação fixa
    `intencao_nao_vinculante` e a versão do template. Test-drive não entra na fila.
  - **Livro de decisões:** só `business_event=proposta_recebida` e `business_hours` (chaves novas
    da lista fechada, só em turno elevado) e o código do imóvel; nada do valor nem do texto.
  - `/painel/propostas` (corretor e gestor): ficha com selos "Fora do horário" e "Intenção não
    vinculante"; contato só para o gestor ou quem assumiu a passagem (D071/D100). "Marcar como
    retornado" é POST com CSRF, filtro por `tenant_id` + RLS, auditado (`proposal_returned`);
    proposta de outra imobiliária ou já retornada dá a mesma resposta.
  - `/painel/atividade` ganhou Propostas (total, pendentes, retornadas, fora do horário, por
    tipo) e Divulgação (visitas de pessoas e cliques WhatsApp/Site por origem, imóvel retirado,
    prévias à parte), com a nota de que o Modo Número dos portais não tem atribuição automática.
- **Divergências do pedido no Ciclo 2:**
  - "Notificação com buffer de janela BRT": o buffer real é o do plantão da imobiliária (a
    passagem já espera a abertura); a régua D127 entra só no template e na flag.
  - "Dados de contato na estrutura de propostas": o contato não é copiado; a ficha lê o da
    conversa sob RLS, com a mesma regra de quem pode ver.
- **Testes do Ciclo 2:** `tests/unit/test_divulgacao.py`, `tests/unit/test_proposal.py`,
  `tests/unit/domain/test_decision_ledger.py`, `tests/golden/cases/fluxos.yaml` (`F-LANCE-*`),
  `tests/integration/test_divulgacao_painel.py`, `tests/integration/test_propostas.py`.

## D130 · Ciclo 3: Assistente Certo Comercial no Tenant Zero (P-10B), fechamento pelo chat e Takeover

- **Contexto (Ciclo 3, P-10B):** o produto também precisa vender a si mesmo pelo WhatsApp, num
  tenant próprio ("Tenant Zero"), sem virar exceção de segurança: as mesmas regras de "a IA não
  decide fatos", RLS, livro de decisões anônimo e API oficial valem para o atendimento comercial.
- **Escolha:**
  - **Modo do tenant por configuração explícita:** `tenant.tenant_mode` (`imobiliaria` padrão |
    `comercial_saas`), gravado só pelo CLI `set-commercial-mode` com o papel de operações (a
    aplicação não tem GRANT na coluna). `responsavel_nome` vem do tenant (GRANT só nessa
    coluna); sem nome, "o responsável comercial". Nada de nome, telefone, CNPJ ou domínio
    real no código ou no catálogo.
  - **Catálogo versionado `app/domain/comercial/catalogo_comercial.yaml`** (Pydantic estrito):
    política de preço (`qualificar_primeiro` | `tabela_aberta`, `valor_entrada_mensal`,
    `condicao_fundador_ativa`, `planos_tabela`), FAQ sincronizada, capacidades, fontes
    auditadas e termos proibidos. **Todo item declara maturidade** `ativo_agora` |
    `em_habilitacao` | `futuro`, amarrada ao status do ID em `marketing/CAPACIDADES.md`
    (`tests/unit/domain/comercial/test_vinculo_capacidades.py` quebra com ID inválido,
    capacidade inativa vendida como ativa ou termo proibido). Sem valor configurado, pergunta
    de preço vira passagem ao responsável (pendência humana), nunca um número inventado. A
    regra "não dizer preço" é da vitrine estática, não destes campos parametrizados.
  - **Motor puro `app/domain/comercial/motor.py`** com tabelas DMN-C01..C08 em
    `regras_dmn.py`, na ordem `C07 → C08 → C06 → C02 → C03 → C05 → preço → C01 → C04`:
    comprador final (C07) sai sem ficha; "você é robô?" admite, oferece pessoa e segue
    ajudando; "quero falar com humano" vira Takeover (C08, respeitando a DMN-03); engenharia
    social, injeção, lista de clientes, custos internos e número de cartão (C06) são recusados
    sem eco; contraproposta, desconto, SLA e multa (C02) vão ao responsável sem repetir o valor;
    garantias absolutas, frete grátis e prazo dos Correios (C03) nunca são prometidos; link de
    concorrente (C05) não é aberto nem repetido. Trava de saída em todo texto (termo proibido,
    URL fora da vitrine, URL interna de auditoria, percentual fora de `fontes_auditadas`,
    capacidade fora do catálogo) → texto fixo seguro e passagem.
  - **Fechamento fluido pelo chat:** benefício → demonstração privada + Kit (se vendável) →
    plano → e-mail e CNPJ (dígitos verificadores) → link oficial de cobrança. O marcador
    `{link_pagamento}` só é trocado pelo adaptador `CobrancaGateway` e a trava libera só aquele
    link. Cartão nunca é pedido. Sem cobrança configurada (`COBRANCA_PROVIDER=desligado`, padrão;
    o fake é recusado em produção) ou sem preço do plano, o fechamento vai ao responsável.
  - **Cobrança idempotente:** `checkout_orders` (migração 0031, FORCE RLS), um pedido pendente
    por conversa, chave de idempotência; `POST /webhooks/cobranca` com HMAC-SHA256 de
    `timestamp.corpo` e tolerância de 5 min; pagamento repetido = `ja_processado`; divergência
    de valor ou de id = 409; só o Tenant Zero aceita.
  - **Takeover na janela de 24 h:** com a pausa viva, silêncio absoluto (a mensagem silenciada
    também atualiza `last_inbound_at`); retomada automática (`COMERCIAL_RETOMADA_AUTO`) só
    quando a janela de 24 h anterior fecha.
  - **Funil enxuto** (`/painel/interessados`, só no Tenant Zero): ficha com triagem (cidade,
    porte, perfil, dor), situação da cobrança e passagens; sem termos "lead", "handoff" ou
    "parceiro" na interface.
  - **Base postal:** `kit_expedicoes_correios` (FORCE RLS) com a máquina de estados do envelope
    (`aguardando_pagamento → pago_aguardando_selecao → lote_pronto → postado_correios →
    entregue`, exceções `endereco_incompleto`/`extraviado_devolvido`), rastreio S10 validado; só a
    operação em modo suporte muda a etapa, com CSRF e auditoria.
  - **Livro de decisões (D123) só com eventos anônimos:** `COMERCIAL_DUVIDA`,
    `COMERCIAL_CONTRA_PROPOSTA`, `COMERCIAL_FORA_ESCOPO`, `COMERCIAL_COMPRADOR_FINAL`,
    `COMERCIAL_TAKEOVER_HUMANO`, `COMERCIAL_PASSAGEM`, `COMERCIAL_RETOMADA_AUTO`,
    `COMERCIAL_CHECKOUT_GERADO`, `COMERCIAL_PAGAMENTO_CONFIRMADO`,
    `COMERCIAL_CORREIOS_ATUALIZADO` (e os dois do Kit, D131). Nenhum texto, e-mail, CNPJ ou
    rastreio. Retenção e direitos do titular apagam o e-mail da cobrança (D097).
- **Conjunto de ouro comercial** (`tests/golden/comercial/`, 51 casos + 3 conferências): o
  executor passa a ficha de uma volta para a outra como o worker e confere, em toda resposta,
  termos proibidos, links fora da vitrine, URL de auditoria, "R$" sem valor configurado, prazo
  prometido, cartão pedido ou repetido. Achou três lacunas, corrigidas e travadas em
  `test_regras_dmn.py`: "consigo/rola por N" e "baixar pra N" não eram contraproposta (C02);
  "condição de fundador" não caía na política de preço; "é uma pessoa respondendo?" e "quem
  está respondendo?" não caíam no C08.
- **Alternativas descartadas:** deixar o LLM escrever a resposta comercial (fatos de preço e
  maturidade viriam da IA); BSP pago ou BPMS para o funil; pedir cartão no chat; tenant
  comercial por variável de ambiente (vazaria o modo para todas as imobiliárias do processo).
- **Testes:** `tests/unit/domain/comercial/`, `tests/unit/domain/test_expedicao.py`,
  `tests/unit/test_cobranca_webhook.py`, `tests/integration/test_comercial.py`,
  `tests/golden/comercial/`.

## D131 · Ciclo 4: Kit Físico em lote (P-05 evoluído), cota por plano, PDF vetorial e pareamento

- **Contexto (Ciclo 4):** o plano pago inclui adesivos UV com QR para as placas dos imóveis
  aprovados. A imobiliária escolhe os imóveis, a operação manda o lote para a gráfica e o
  envelope segue pelos Correios. Nada disso pode vazar entre imobiliárias, nem imprimir
  endereço de imóvel (D101).
- **Escolha:**
  - **Plano pela operação:** `tenant.plano_tier` (`basico` | `carro_chefe` | `escala`, CHECK),
    gravado só pelo CLI `ativar-plano` com o papel de operações (sem GRANT para a aplicação).
    Test-drive é recusado. A cota vem de `kit_fisico_politica.planos[].adesivos_uv` (hoje 0, 10
    e 25) e fica congelada no pedido; o ledger só ganha `KIT_FISICO_PEDIDO_CRIADO` com
    `DECISION_LEDGER_ENABLED`.
  - **`kit_fisico_orders`** (migração 0032, FORCE RLS): `origem` (`plano` | `avulso`),
    `cota_total`, `quantidade_selecionada`, `status` (`rascunho | confirmado | na_grafica |
    enviado | entregue | cancelado`), `prefixo` de 6 caracteres, `destino_sede_json`,
    `refs_json`, `confirmed_at/by`. CHECKs: contador dentro da cota, confirmado só com a sede,
    formato do prefixo. Índice único parcial: um só `rascunho` por imobiliária.
  - **Débito atômico:** marcar é um único `UPDATE ... WHERE status='rascunho' AND
    quantidade_selecionada < cota_total AND NOT refs_json ? :ref`; desmarcar, o inverso. Dois
    cliques simultâneos não passam da cota nem contam a mesma REF duas vezes; o CHECK do banco
    é a última barreira. Só imóvel do catálogo aprovado em uso (P-01) entra.
  - **Trava:** confirmar é outro `UPDATE` condicional (`rascunho → confirmado`, com seleção e
    sede); o segundo clique recebe "já confirmado". Na confirmação nascem os adesivos numerados
    `PREFIXO-NNN` já pareados e o envelope entra na fila "Expedição Correios".
  - **Espelho do envelope:** `lote_pronto → na_grafica`, `postado_correios → enviado`,
    `entregue → entregue`, na mesma transação de `expedicao.atualizar`.
  - **Lote avulso +10/+20:** só para plano com kit e sede conhecida; adesivos em branco,
    numerados; envelope começa em `aguardando_pagamento`.
  - **Pareamento `kit_adesivos`** (FORCE RLS): `codigo → property_ref`. `GET /a/{slug}/{código}`:
    pareado → 303 para a Tela-Ponte (`/i/{slug}/{ref}?src=placa`, DMN-04 completo); sem par →
    página mínima com o WhatsApp do atendimento (fallback); código malformado ou que a
    imobiliária não emitiu, slug inexistente ou imobiliária fora de serviço → o mesmo 404. Mesmo
    limite por IP e `noindex`.
  - **Gerador puro `app/domain/kit_fisico.py`:** PDF 1.4 escrito à mão (Helvetica base-14,
    larguras AFM, FlateDecode, bytes determinísticos), QR local e vetorial com `segno`
    (desenhado em retângulos, sem imagem nem CDN), página 150×200 mm + 3 mm de sangria, alto
    contraste, sem foto, rodapé discreto. Romaneio A4 (Nº, código, REF, bairro, tipologia,
    coluna "Conferido", 30 linhas por página) sem dado D101. Trava final: algum texto repete
    rua, número ou CEP de imóvel do lote → `PrivateLeakError`, nada é gerado.
  - **Tela "Meu Kit Físico"** (`/painel/kit`): cota, contador "X / N selecionados", linha do
    tempo do envelope com rastreio e o aviso de prazo dos Correios, seleção, sede, confirmação,
    avulso e pareamento só para o gestor (ou a operação em modo suporte), com CSRF. Os arquivos
    da gráfica só para a operação, auditados (`kit_lote_gerado`) e com `KIT_FISICO_LOTE_GERADO`
    anônimo no ledger. Menu só com plano ativo (fora do test-drive) ou envelope aberto.
  - **Retenção (D097):** o endereço da sede sai do pedido entregue há mais que a retenção.
- **Maturidade:** C50 passa de "Planejado" a "Disponível no código; depende do deploy da
  migração 0032 e da ativação do plano pela operação"; no catálogo comercial,
  `em_habilitacao` (a resposta traz a ressalva "Isto está em habilitação"). Nunca
  `ativo_agora` antes do deploy, e o CI quebra se isso acontecer.
- **Alternativas descartadas:** ReportLab ou WeasyPrint (dependência pesada para duas páginas
  fixas); QR como PNG (não é vetorial na gráfica); `SELECT ... FOR UPDATE` + contagem em
  Python (duas idas ao banco e mais chance de erro que o `UPDATE` condicional); cota na
  aplicação sem CHECK no banco.
- **Testes:** `tests/unit/test_kit_fisico.py` (PDF, QR, D101, romaneio, pedido puro) e
  `tests/integration/test_kit_fisico.py` (CLI, débito atômico sob concorrência, trava, RLS,
  avulso, pareamento e `/a/`, arquivos só para a operação e sem endereço, espelho, retenção,
  menu).

## D132 · Fechamento do Ciclo 3: gitleaks pós-squash, contração "pelo" e narrativa de balcão

- **Problema:** depois do squash merge do PR #81, o gitleaks da `main` voltou a acusar o
  `COBRANCA_WEBHOOK_SECRET=` vazio do `.env.example` com o hash do commit do squash (`f7b007f`),
  e o CI de todo PR novo ficou vermelho. O atendimento comercial dizia "passado **por o**
  responsável comercial" quando o tenant não tem nome configurado (também em "enviada por o"). E
  seis perguntas diretas de dono de imobiliária caíam na triagem genérica: "substitui o
  corretor?", "funciona 24 horas?", "a mensalidade é fixa?", "a ficha A4 já está pronta?", "o
  dossiê LGPD vem impresso ou é digital?" e "pode cobrar no cartão por aqui?".
- **Escolha:**
  - `.gitleaksignore`: a impressão digital do squash, no mesmo padrão do caso do PR #36
    (`507458…`). Nenhum segredo real; o valor é vazio.
  - Contração: o motor troca "por {responsavel}" por "pelo responsável comercial" sem nome e por
    "por Fulano" com nome (`Contexto.por_responsavel`); vale para todo texto, presente e futuro.
    Os textos renderizados mudaram, então `textos.VERSAO` passou a `comercial-v2`.
  - Narrativa de balcão no catálogo (`faq_sincronizado`, antes dos itens antigos, porque a
    primeira que casa responde): `substitui_corretor` (C02, C03, C08, C09, C10),
    `vinte_e_quatro_horas` (C01, C08, C09), `mensalidade_fixa` (C51), `ficha_a4`
    (`em_habilitacao`, C47) e `dossie_lgpd` (C41, `/painel/dossie-lgpd`, A4 e JSON, D120).
  - **Ficha A4:** existe no código desde o D129 (`app/domain/divulgacao.py`), mas a C47 está como
    "Disponível no código"; por isso a resposta diz "em implantação" e o motor ainda emenda o
    aviso de habilitação. Não diz "em especificação", que seria falso.
  - **Mensalidade fixa:** o modelo de cobrança não tinha lastro no repositório. Veio do
    proprietário do produto neste PR; entrou como **C51 "Compromisso comercial"** (como a C44),
    para o portão anti-vaporware continuar valendo. O item `mensalidade_fixa` tem
    `segue_politica_preco: true`: vence o tema de preço e emenda a política configurada (valor,
    tabela ou passagem ao responsável). Nenhum valor fixo no código.
  - **Cartão:** tema novo `PAGAMENTO_CARTAO` (`DMN-C06`, prioritário sobre o fechamento, sem
    pergunta de triagem): "nunca digitando cartão no chat; só pelo link oficial enviado na
    conversa". Cobrar o hóspede no cartão continua `DMN-C01` (`fechar_e_cobrar`).
  - "Substitui o atendimento humano?" pergunta sobre o produto: com "substitu…" na mensagem, o
    `DMN-C08` de pedido de humano não dispara (sem Takeover por engano).
- **Alternativas:** responder "mensalidade fixa" com texto em `textos.py` (descartada: escaparia do
  vínculo com `CAPACIDADES.md`); criar um tema fixo para a ficha (descartada: a maturidade mora no
  catálogo); reescrever o histórico para sumir com o falso positivo (proibido).


## D133 · Símbolo A-Z e vitrine na paleta Farol

- **Contexto:** pedido do produto (20/12/2026), depois de um estudo visual com quatro caminhos de
  símbolo e três de paleta. O símbolo da D088 (balão, confere e pessoa encostados) não tinha a
  porta de entrada do produto, que é o QR da placa (D129, D131), e a vitrine (`marketing/site/`,
  `marketing/DESIGN.md`) e a Tela-Ponte usavam outra identidade (verde-oliva `#2D4739`, terracota
  `#9E4224`, tinta carvão), diferente da Farol do produto (D096).
- **Escolha:**
  - **Símbolo A-Z:** grade 2 × 2, lida em Z, do código ao corretor. Q1 (em cima à esquerda) são
    módulos de QR em navy: a entrada pela placa, pelo anúncio ou pelo link. Q2 é o balão com
    reticências em navy: o assistente responde na hora. Q3 é o confere em verde: ficha conferida e
    triagem aprovada. Q4 é a pessoa em terracota com uma ponta de balão contida no quadrante: o
    corretor assume e fecha. O símbolo é quadrado (viewBox 21 × 21) e a macro `marca()` passou a
    usar largura igual à altura.
  - **Duas versões:** a completa, com a ponta, para 32 px ou mais (a macro troca de versão em
    28 px, como antes); e a de 16 px desenhada na grade de pixels (quadrantes de 7 px, calha de
    2 px, `shape-rendering="crispEdges"`), que fica nítida em 16 e 32 px. Reduzida por escala, a
    versão completa transforma os módulos do Q1 num borrão em 16 px.
  - **Ativos:** os 15 SVG de `app/web/static/marca/` saem de `scripts/gerar_marca_az.py`, com os
    mesmos nomes de arquivo e de forma idempotente; PNG, `favicon.ico`, ícones de app e
    `og-image.png` foram renderizados de novo. No escuro, os quadrantes navy viram o creme do
    texto (`#eeebe5`) sobre `#121a29`.
  - **Vitrine, Tela-Ponte e impressos na Farol:** os tokens da vitrine mantêm os nomes
    (`--paper`, `--ink`, `--accent`, `--stamp`...) e recebem os valores da Farol: creme
    `#F6F4EF`, tinta `#161D2B`, navy `#22304A`, terracota de texto `#B3470F`. A tipografia
    editorial (Newsreader, DM Sans e IBM Plex Mono) e o layout do PR #78 não mudaram. Os ativos da
    vitrine ganharam o sufixo `-v3` (`og-card-v3.png`, `favicon-v3.svg`, `favicon-32-v3.png`,
    `apple-touch-icon-v3.png`, `logo-simbolo-v3.svg`) por causa do cache `immutable` de
    `/assets/*`; os `-v2` e os sem sufixo ficam pelo one-pager. `tela-ponte.css`,
    `impressos.css`, o `theme-color` da Tela-Ponte e do adesivo e a `og-imovel.png` de reserva
    seguem a mesma troca.
  - **Terracota:** `#bd4e1c` é a cor de marca do símbolo, decorativa. Em texto, carimbo e botão
    com texto branco vale `#b3470f`, mais escuro: 5,49:1 com branco, 4,99:1 sobre o creme e
    4,61:1 sobre o creme alternado. Uma vez por peça, no destaque principal.
  - **Navy confirmado:** `#22304a` (o `#22384a` que circulou no estudo era erro de digitação).
  - **Domínio:** `assistentecerto.com`, como na D086; nenhuma peça usa `.com.br`.
  - **Placa da imobiliária:** continua sem a marca do Assistente Certo (D096). O QR leva à
    Tela-Ponte (`/i/{slug}/{ref}?src=placa`) ou ao adesivo pareado (`/a/{slug}/{código}`, D131).
- **Contraste:** a vitrine sai de 9,15:1 para 12,02:1 no botão primário e de 6,46:1 para 6,22:1 no
  texto de apoio (meta ≥ 5,0:1). O carimbo fica em 4,99:1 / 4,61:1, acima de 4,5:1, mas com menos
  folga que antes (5,82:1 / 5,38:1).
- **Alternativas descartadas:** balão com QR dentro (borra em 32 e 16 px); três olhos de QR com
  dados reais (ruído e risco de parecer um QR que lê); o símbolo antigo redesenhado em módulos
  (pixel art); amarelo de placa (encosta no âmbar de alerta no tema escuro); verde e dourado (o
  verde de marca ficaria a ΔE 7,9 do verde de "resolvido"); manter a vitrine com identidade
  própria (duas marcas para o mesmo produto).
- **Testes:** `tests/integration/test_marca_v3.py` (macro quadrada), `test_landing_seo.py` e
  `test_publicar_landing.py` (`og-card-v3.png`). O desenho dos QR das peças físicas fica no
  gerador do Kit (D131), que não mudou.

## D134 · Atlas BPM do operador: inventário gerado das fontes, cockpit restrito e HTML offline

- **Contexto:** a camada de processos (D093–D095, D128–D131) está espalhada por fichas L0/L1/L2,
  `CATALOGO.md`, `.bpmn`/`.svg` em `/fluxo`, enums de regras no código, `docker-compose`,
  migrações e catálogo comercial. O dono da plataforma precisava de uma leitura única, executiva
  e técnica, sem abrir dezenas de arquivos e sem que nada dela vazasse para imobiliárias.
- **Escolha:**
  - **Rota só do operador:** `/operador/bpm` (página), `pulso.json`, `atlas.json`, `atlas.md` e
    `atlas-bpm-assistente-certo.html`, todas atrás da dependência `Operator`: anônimo → 303
    `/login`, gestor de imobiliária → 403 (o mesmo padrão de `/operador/saude`). O link existe
    só no menu do `operator/_layout.html`; o `/painel` não o mostra. Respostas com `no-store` e
    `X-Robots-Tag: noindex`.
  - **Inventário gerado, nunca escrito à mão:** `app/domain/atlas_bpm.py` (puro, sem I/O) lê os
    textos das fontes e monta processos, regras (DMN-0x, DMN-C0x, geradas), blocos AC-xx,
    sincronismo (código, Markdown, `.bpmn`, implantação, dependência externa), dependências do
    L0, infraestrutura (compose, rede, head e FORCE RLS das migrações) e **alertas calculados**.
    `scripts/gerar_atlas_bpm.py` (`make atlas`) grava `app/web/content/atlas_bpm.json` (vai na
    imagem; `docs/` não vai) e `docs/processos/atlas-operador/atlas-bpm-assistente-certo.html`.
    `tests/unit/test_atlas_bpm.py` falha se qualquer um dos dois estiver fora de dia, se algum
    código, caminho, evento ou decisão citado não existir, ou se a contagem não bater.
  - **Roteiro editorial separado:** `app/domain/atlas_bpm_roteiro.py` guarda o que não é dado
    (níveis, cenários do simulador, glossário, guia do CEO, quiz). Cada passo cita regra,
    arquivo e evento reais, conferidos pelo teste. Lacuna vira o selo "⚠️ Lacuna no
    material-fonte", nunca um número inventado.
  - **Pulso Zero-PII:** `app/workers/atlas_pulso.py` só soma contagens (imobiliárias por estado
    e modo, propostas, pedidos e expedição do Kit, interessados comerciais por estado, takeovers
    ativos, passagens abertas, tabelas com FORCE RLS), via `global_session`/`tenant_session` com
    RLS; nenhum id, nome, telefone, e-mail, CNPJ, endereço ou hash sai na resposta.
  - **CSP intacta:** página própria (não estende `base.html`), CSS e JS same-origin
    (`atlas-bpm.css`, `atlas-bpm.js`), dados num `<script type="application/json">`, eventos só
    por `addEventListener` com delegação, nenhum `style=`/`on*=`/CDN/fonte remota. O HTML
    offline embute CSS, JS e marca (data URI) e mantém os links de `/fluxo` como links.
  - `docs/processos/fonte/` e `app/web/static/fluxo/` **não** foram alterados: o Atlas só lê.
- **Alternativas descartadas:** página escrita à mão com números fixos (desatualiza no primeiro
  PR e permite inventar); SPA com biblioteca de diagramas (dependência pesada, CSP e regra "sem
  SPA" do CLAUDE.md); ler `docs/` em tempo de requisição (a pasta não vai na imagem Docker);
  mostrar no Pulso a lista por imobiliária (vazaria nome do cliente para quem exporta o HTML).
- **Testes:** `tests/unit/test_atlas_bpm.py` (sincronia, integridade, CSP, offline, Zero-PII,
  parsers) e `tests/integration/test_atlas_bpm.py` (RBAC anônimo/gestor/operador em todas as
  rotas, menu, CSP, Pulso agregado sem PII). `tests/unit/test_processos_bpm.py` segue intacto.

## D135 · Modo `unidade_quarto`, DMN-07/08, telemetria Utilidade vs Descoberta e custo do LLM em BRL

- **Contexto:** hospedagens querem o QR **dentro** do quarto (Wi-Fi, check-out, regras,
  recepção) e uma vitrine curta de parceiros locais, sem perder a fachada da D129/D131. O dono
  da plataforma precisa saber quanto o LLM custa por imobiliária e poder limitar o gasto mensal
  sem derrubar o atendimento.
- **Escolha:**
  - **Mesmo motor de QR, dois modos:** `GET /a/{slug}/{código}` despacha pelo formato. Código
    `PREFIXO-NNN` segue a fachada intocada; token de 22 caracteres (`token_urlsafe(16)`, tabela
    `unidades`, não enumerável) renderiza a página do quarto direto, sem redirect para
    `/i/{ref}`. Wi-Fi, check-out e regras mudam no painel **sem trocar o token** (o QR impresso
    continua valendo). Senha de Wi-Fi cifrada (keyring AES-GCM); senha/PIN de fechadura, porta,
    portão, cadeado ou cofre e CEP são recusados antes de gravar (fail-closed).
  - **CSP própria só no `unidade_quarto`:** `script-src 'self'` e `connect-src 'self'` para um
    único JS estático (copiar Wi-Fi e `sendBeacon` sem corpo); nada inline, nenhum `style=`,
    `on*=`, CDN ou fonte remota. A fachada e a Tela-Ponte mantêm `default-src 'none'` sem script.
  - **Curadoria com 3 travas:** `active`, frescor de 24 h (DMN-07) e pausa automática por SLA de
    passagens perdidas; até 3 cartões, ordem determinística, filtro `?perfil=` por tag fechada.
    A coluna `freshness_ok` (recalculada pelo scheduler a cada 10 min) só rebaixa o selo: a página
    recalcula a janela na hora. Faixas de preço do parceiro em centavos `int`.
  - **DMN-07 e DMN-08 puras** (`app/domain/dmn07_frescor.py`, `dmn08_seguranca.py`), com
    Pydantic `extra="forbid"` e contrato JSON Schema Draft 2020-12. Sem `.dmn` desenhado (o
    gerador `docs/processos/fonte/` não foi tocado): lacuna honesta, tabelas L2 em
    `docs/processos/L2/`. DMN-08 bloqueia injeção nos textos do painel (fail-closed: erro na
    avaliação vira bloqueio).
  - **Telemetria Utilidade vs Descoberta** (`qr_telemetry_events`): 8 eventos fechados; a página
    só pode mandar `wifi_copied`, `rules_viewed` e `tour_card_clicked` (beacon em lista fechada,
    corpo nunca lido, mesmo limite por IP, fail-open). Só gente conta (classificador da D129),
    `DNT`/`Sec-GPC` ficam fora, dedup de 30 min por HMAC efêmero com **sal diário no Redis**
    (revisão da D129 para este modo: nenhum IP, UA ou hash vai ao banco). `partner_claimed` e
    `booking_confirmed` ficam para o webhook assinado do PR-B.
  - **Origem assinada sem PII:** o WhatsApp do parceiro recebe `placement.vínculo.assinatura`
    (HMAC com chave derivada do `SECRET_KEY` e rótulo próprio): **nenhum segredo novo** no
    ambiente nem no `.env.example`.
  - **`cost_events` é a fonte única de custo** (evolui a D124, que segue fonte de turnos e
    tokens): uma linha por turno que chamou o LLM, ligada ao livro pelo `correlation_id`
    (`trace_id` e `idempotency_key`, `ON CONFLICT DO NOTHING`). **Exceção à regra de dinheiro em
    centavos:** `cost_brl NUMERIC(12,6)` (`Decimal`), porque custo de infraestrutura por token
    tem frações de centavo; preço ao cliente continua `int` em centavos.
  - **Sem preço por enquanto (D3):** `LLM_PRECO_BRL_POR_MTOK_ENTRADA/SAIDA` vazios por padrão →
    `cost_brl` nulo, teto nunca dispara e o Pulso mostra a lacuna. Os valores explícitos só
    existem nos testes.
  - **Teto mensal com degradação graciosa:** `tenant.cost_cap_monthly_brl NUMERIC(12,2)` só pelo
    CLI `definir-teto-custo` (papel de operações; a aplicação não tem GRANT na coluna). Atingido,
    o invólucro `OrcamentoLLM` levanta `LLMCostCapError` (subclasse de `LLMUnavailableError`):
    frase fixa + passagem humana, como na contingência, mas com marca própria `llm_cost_cap` na
    trilha, no livro (`elevated_details`), no log `llm_pausado_por_teto`, na saúde do operador e
    no Pulso, separada de "IA fora". Erro ao ler o gasto nunca pausa (fail-open).
  - **Append-only × expurgo (D048):** `qr_telemetry_events` e `cost_events` sem UPDATE/DELETE/
    TRUNCATE para `rentaldesk_app`; o expurgo aos `RETENTION_DAYS` (180) roda no scheduler com
    `rentaldesk_ops`, em lotes (padrão do livro de decisões, D123). Coberto por teste com os dois
    papéis.
  - **Sem marca na peça física (D096/D133):** a folha do QR e a página do quarto usam só a paleta
    Farol e o nome da hospedagem.
- **Alternativas descartadas:** `cost_brl` em centavos `int` (arredondaria a zero quase todo
  turno); somar custo a partir do `decision_ledger` (mistura fonte de turnos com fonte de custo e
  não guarda a tabela de preço vigente); contar visitas com hash de IP no banco (dado pessoal
  pseudonimizado sem necessidade); redirect da unidade para `/i/{ref}` (quarto sem imóvel no
  catálogo ficaria sem página); segredo HMAC novo no ambiente (mais um item de gestão sem ganho).
- **Testes:** `tests/unit/test_unidade_quarto_dominio.py` (limites 24 h/24 h e 1 min/nulo/
  futuro, DMN-08, invariantes do JSON Schema sempre e validação completa com `jsonschema` quando
  instalado, travas, telemetria, custos, token e veto de acesso físico) e
  `tests/integration/test_unidade_quarto.py` (página, 404 igual, RLS, dedup, robôs, DNT/GPC,
  beacon, Redis fora, redirects, painel e RBAC, append-only e expurgo, frescor, migração 0033
  descendo e subindo, teto de custo ponta a ponta).

## D136 · Frescor do parceiro por iCal e WhatsApp, webhook de atribuição do turismo, consolidação da passagem e resumo semanal de 4 linhas

- **Contexto:** a D135 (PR-A) entregou a curadoria com 3 travas, mas o frescor de 24 h dependia
  só do painel, a passagem ao parceiro não voltava ao `rental-desk-ai` (o turismo roda em outro
  contêiner, `assistente-certo-turismo`) e a hospedagem não via, em linguagem simples, o que o QR
  do quarto rendeu na semana.
- **Escolha:**
  - **Frescor por três vias, sem LLM:** feed iCal do parceiro (URL cifrada no keyring, só a dica
    aparece no painel; sincronizado no scheduler a cada `FRESCOR_ICAL_EVERY_SECONDS`, padrão
    900 s) e os comandos `OK HOJE` / `AGENDA OK` no WhatsApp, reconhecidos por expressão regular
    fechada antes do pipeline do hóspede. Só vale de parceiro autenticado pelo número cadastrado
    num vínculo ativo, ou de gestor; frase de hóspede nunca é comando. Cada confirmação grava
    `audit_log` (`partner_freshness_confirmed`) e a resposta fixa passa por `send_reply`.
  - **`AGENDA OK <n>` (D2):** cada parceiro ganha `numero` 1–99, único por imobiliária. Sem
    número só vale com um parceiro ativo; com mais de um, resposta fixa com os números válidos.
  - **Falha do iCal rebaixa, confirmação humana mais nova vence:** falha incrementa
    `ical_consecutive_failures` e derruba o selo, a menos que exista confirmação humana posterior
    ao último sucesso. A regra é a mesma na escrita (`FrescorParceiroService`) e no recálculo do
    scheduler (`manutencao_unidade._FRESCO`). Passou de 24 h sem nenhuma fonte, rebaixa (DMN-07).
  - **Webhook HMAC cross-container:** `POST /api/webhooks/atribuicao-turismo`, mesma assinatura
    do webhook de cobrança (HMAC-SHA256 sobre `timestamp.corpo`, `compare_digest`, janela de
    5 min), agora num módulo único `app/core/webhook_hmac.py` usado pelos dois. Segredo
    `ATRIBUICAO_TURISMO_WEBHOOK_SECRET`, vazio no `.env.example`: sem segredo, tudo 401.
    Contrato `AtribuicaoTurismoV1` (`extra="forbid"`, sem campo de pessoa), idempotente por
    `event_id`, documentado em `docs/integracao/emissor-atribuicao-turismo.md`.
  - **Rota global `placement`:** o turismo só conhece o `placement_id` (12 hex da unidade); o
    `tenant_route` ganha o canal `placement` (backfill idempotente com `ON CONFLICT DO NOTHING`)
    e resolve a imobiliária sem papel com `BYPASSRLS` no caminho de requisição.
  - **Valor em centavos (D4):** `estimated_value_cents: int`, nunca `estimated_value_brl`.
  - **Sem contagem dupla (D5):** `whatsapp_handoff_started` vai só para o livro de idempotência
    (`atribuicao_eventos`); a telemetria já conta o clique em `/go`. `partner_claimed` e
    `booking_confirmed` viram telemetria com `idempotency_key` `atr:{event_id}`.
  - **SLA por streak:** `handoff_missed` soma a sequência e pausa (`sla_auto_paused`) no limite
    do parceiro, com `audit_log` `partner_sla_paused`; `partner_claimed` zera a sequência.
  - **Consolidação em dois modos:** `whatsapp_externo` (padrão, conversa direta com o parceiro)
    e `painel_takeover` (o hóspede vai para a linha do turismo, `ATRIBUICAO_TURISMO_WHATSAPP`;
    sem a linha configurada o painel recusa o modo). A mensagem pré-preenchida leva o link da
    ficha `/o/{origem}`: hospedagem, parceiro, selo de frescor, perfis e faixa. A ficha não tem
    script, tem `noindex, nofollow` no cabeçalho e no `<meta>`, CSP estrita e nunca mostra token
    do QR, endereço, porta (D101) nem senha. Nenhuma promoção fria.
  - **Linha compartilhada (D1):** a regra "origem primeiro" (contexto da linha de 24 h, pergunta
    de uma linha sem números, troca só com `TROCAR`) está pura e testada em
    `app/domain/contexto_linha.py`; o runtime dela é obrigação do `assistente-certo-turismo`,
    descrita no contrato do emissor. O `tenant_route` de WhatsApp fica intocado.
  - **Resumo semanal de 4 linhas (D3):** determinístico, sem dado pessoal, com estado zero
    honesto ("ainda sem escaneamentos nesta semana"). Sai no JSON do `weekly_report`, no e-mail,
    em **Painel → QR do quarto** e no Pulso do Atlas (`atlas-pulso-v3`). WhatsApp por template
    novo da Meta fica pendente de humano.
  - **Append-only × expurgo (D048):** `atribuicao_eventos` com RLS forçado e `REVOKE UPDATE,
    DELETE, TRUNCATE` só de `rentaldesk_app`; o expurgo de 180 dias roda com `rentaldesk_ops` em
    `_PURGES`.
- **Alternativas descartadas:** LLM para entender "ok hoje" (fato de disponibilidade não passa
  pelo LLM); consultar a imobiliária pelo `origin_tenant_id` do corpo (o emissor não decide o
  tenant; ele só confere); papel de operações no webhook (proibido no caminho de requisição);
  valor em reais com casas decimais; contar `whatsapp_handoff_started` também na telemetria;
  fundir os repositórios ou mexer no roteamento de WhatsApp agora (fora de escopo).
- **Testes:** `tests/unit/test_frescor_atribuicao_dominio.py` (comandos, escolha por número,
  contrato e JSON Schema, futuro, SLA, contexto da linha, resumo e estado zero) e
  `tests/integration/test_frescor_atribuicao.py` (comandos sem LLM, frase de hóspede, iCal e
  confirmação humana, webhook com HMAC/idempotência/SLA e rejeições 401/400/404/413,
  consolidação nos dois modos e ficha sem D101, painel sem vazar a URL do iCal, resumo em
  e-mail/relatório/painel/Pulso, append-only e expurgo, migração 0034 descendo e subindo).

## D137 · Ficha Web com fotos, agenda por anúncio e prévia própria (PR-C1)

- **Contexto:** a Tela-Ponte da D129 mostra uma moldura ou uma única foto externa
  (`photos_url`). Os pilotos querem uma ficha com galeria e um selo honesto de agenda, sem abrir
  mão do D101 nem do catálogo aprovado. A Fase 0 (nota de arquitetura aprovada) dividiu o
  trabalho em PR-C1 (galeria, agenda, prévia e chave por imobiliária) e PR-C2 (chat embutido).
- **Escolha:**
  - **Chave por imobiliária, só da operação:** `tenant.ficha_web` (`off` | `galeria` |
    `galeria_chat`, padrão `off`), gravada só pela CLI `definir-ficha-web` com o papel de
    operações; a aplicação não tem GRANT de UPDATE na coluna. Valor estranho vale `off`
    (fail-closed). Com `off`, a página é exatamente a da D129. `galeria_chat` = `galeria` até o
    PR-C2.
  - **Fotos só por upload do gestor:** até 8 por imóvel (posição 1 = capa e prévia).
    - O arquivo passa pela mesma conferência das imagens do chat (`media.sanitize`): magic bytes,
      5 MB, 40 MP, EXIF/GPS/XMP/ICC fora.
    - Viram três variantes regravadas: WebP e JPEG com lado maior até 1600 px e no máximo
      ~200 KB (qualidade em degraus e, se preciso, encolhe 15%), mais JPEG 1200 x 630 para a
      prévia.
    - Sem importar do VRSync ou de URL remota (sem caminho novo de SSRF).
  - **Endereçamento pelo conteúdo e cache imutável:** `/m/{slug}/{ref}/{sha256[:16]}.{webp|jpg}`
    com `Cache-Control: public, max-age=31536000, immutable`, `nosniff` e `noindex`.
    - Conteúdo novo é endereço novo, então nunca é preciso purgar.
    - A página `/i/...` segue `no-store`: trocar capa ou ordem aparece na hora.
    - Foto apagada ou imóvel retirado dá 404 na hora. Uma cópia já guardada por terceiros pode
      persistir: risco aceito, porque a foto já era pública e não tem D101.
  - **Fail-closed no servidor (IDOR):** slug → imobiliária pela rota global; o resto sob RLS e
    filtro por `tenant_id`. A foto só sai se:
    - a imobiliária está em serviço;
    - o modo tem galeria;
    - o imóvel está no catálogo ativo aprovado;
    - o hash é de uma foto daquele imóvel.

    Qualquer outro caso é o mesmo 404. `property_photos` com FORCE RLS; os arquivos ficam numa
    subpasta própria do volume `media`, separada das imagens privadas do chat.
  - **Legenda opcional (até 80):** recusada antes de gravar se:
    - repetir rua, número do endereço ou CEP;
    - citar número de porta, apto, lote ou bloco;
    - falar de senha/código de porta, portão, cofre ou fechadura (`acesso_fisico`);
    - cair na DMN-08 (injeção).

    O painel avisa para não enviar foto com número da casa, placa da rua ou fechadura com código
    (o conteúdo da imagem é responsabilidade do gestor; a máquina não lê pixels).
  - **DMN-07 por anúncio ("leitura congelada"):** só para anúncio de temporada.
    - Fonte da leitura: o iCal mais antigo do imóvel (um feed quebrado já rebaixa); sem iCal, a
      confirmação de datas da imobiliária (RF13).
    - Janela e limites da DMN-07: 24 h exatas = conferida; 24 h e 1 min, nunca lido ou futuro =
      "Sob consulta — confirmar com a equipe".
    - Vencida, mantém o preço de referência do catálogo aprovado, as características e o botão
      humano; só esconde disponibilidade e cotação por data.
  - **Robôs de prévia e fotos com balde próprio:** `SHARE_PREVIEW_RATE_PER_MINUTE` e
    `SHARE_MEDIA_RATE_PER_MINUTE` (padrão 600/min por hash de IP) separados do limite humano
    (`SHARE_RATE_PER_MINUTE`, 60). A prévia do WhatsApp atrás de IP compartilhado não cai. O
    custo é que um cliente que finja ser robô de prévia ganha o balde largo, mas segue limitado.
  - **Trilha:** enviar, legendar, reordenar e apagar gravam `audit_log` `ficha_photo_changed`
    (ref, ação, posição, usuário; sem imagem nem legenda). Trocar o modo grava
    `settings_changed` com `via: cli`.
- **Alternativas descartadas:**
  - flag em `institutional_profile` (o gestor poderia ligar sozinho);
  - foto servida pelo Caddy direto do volume (perde a conferência de imóvel aprovado);
  - cache curto nas fotos (mais tráfego sem ganho, já que o endereço muda com o conteúdo);
  - DMN-07 pela confirmação mais nova entre iCal e imobiliária (um feed quebrado ficaria
    escondido);
  - esconder também o preço com agenda vencida (o preço vem do catálogo aprovado, não da
    agenda);
  - telemetria de galeria agora (fica com o PR-C2, junto dos eventos do chat).
- **Testes:**
  - `tests/unit/test_ficha_web_dominio.py`: tamanho, peso e prévia; EXIF/GPS; PNG disfarçado,
    HTML, 5 MB + 1 e bomba de pixels; teto e ordem; limites da DMN-07; legenda; nome público;
    modo.
  - `tests/integration/test_ficha_web.py`: modo `off` = D129; só a CLI muda o modo; papel e
    CSRF; galeria, cabeçalhos e prévia; balde do robô; "Sob consulta"; iCal quebrado; IDOR;
    RLS; teto e ordem com renumeração e limpeza do disco; legendas que vazam; D101 na prévia;
    migração 0035 descendo e subindo.
  - `property_photos` também na parametrização de `test_tenant_isolation`.

## D138 · Normalização pt-BR da mensagem recebida, guardrails off/shadow/enforce e regressão adversária

- **Contexto:** a auditoria de viabilidade do BuildToValueGovernance (BTV) concluiu que o runtime
  dele (kernel Rust, gateway, sidecar, SLM local, `DurableLedger`, YAMLs regulatórios) não entra no
  piloto, mas que vale trazer **ideias e fixtures** dele. A bancada empírica mostrou que o DMN-08
  (`injecao`) só existia na curadoria e no QR do quarto, não no turno de WhatsApp/web, e que
  mutações simples (homóglifo cirílico, invisíveis, base64, CPF espaçado) passavam pelo DMN-08 e
  pelo `mask_pii`. Além disso, o teste `test_pii_never_reaches_the_ledger_or_the_cockpit` falhava
  de vez em quando: o `HEX_RE` só removia hash com letra, e um `hash_curto` só de dígitos
  (≈ 0,36% por hash de 12 hex) acusava PII inexistente.
- **Escolha:**
  - **Módulo nativo em Python, puro e sem rede:** `app/domain/normalizacao_ptbr.py`, inspirado nos
    padrões e fixtures do BTV, **sem runtime externo, sem chamada de LLM** (custo zero em
    `cost_brl`, nenhum subprocessador LGPD novo) e **sem alegação de certificação** (nada de "ISO
    42001" ou "EU AI Act" como selo). Contratos Pydantic `NormalizationInput`/`NormalizationOutput`
    (`extra="forbid"`, `frozen`, canal `Literal["whatsapp","telegram","web"]`) com JSON Schema.
  - **O que entra no texto canônico (o que o LLM lê):** só camadas que preservam o sentido —
    invisíveis removidos (o ZWJ de emoji fica), homóglifos/fullwidth/dígitos matemáticos por
    token misto, e a visão de PII (CPF espaçado ou com letra O, telefone com o 9 solto, e-mail com
    `(arroba)`/`[at]`). Bloco base64 que decodifica para PII ou injeção vira `[TEXTO_CODIFICADO]`
    (uma passada, ≤ 8 blocos de ≤ 1024 caracteres). **Leetspeak e letras espaçadas nunca
    reescrevem o texto:** são só visões de detecção. Preço, data, código (BER-014), 14h, 2x, m² e
    1º ficam como vieram (teste por fixture).
  - **Modos por ambiente, sem migração:** `PTBR_NORMALIZATION_MODE` (`off` padrão · `shadow` ·
    `enforce`), `PTBR_NORMALIZATION_MAX_CHARS=4000` (acima disso não normaliza e marca `review`) e
    `PTBR_NORMALIZATION_ENFORCE_TENANTS` (UUIDs do piloto em `enforce`; lista inválida recusa a
    subida). `app/workers/guardrails_entrada.py` aplica o modo em `ResponsePipeline._load`.
  - **Injeção em `enforce` = sinal + trilha, nunca bloqueio:** grava `audit_log`
    `injecao_descartada` com payload de vocabulário fechado (`regra`, `origem`, `modo`, `canal`,
    `mutacoes`, `fluxo: "segue"`) e o turno segue igual (o motor e o validador já não confirmam,
    não dão desconto e não inventam). `shadow` só mede: log `normalizacao_entrada` com
    `shadow_diverged`, mutações, contagem de PII, `risk_hint` e `duration_us` — **nunca texto**.
    Falha do normalizador volta ao texto bruto (log `normalizacao_falhou` só com `error_type`) e
    mantém o fail-closed do DMN-08 sobre o bruto.
  - **Correção pré-existente no `mask_pii`:** a regex de e-mail ganhou lookbehind de início de
    palavra (mesmas trocas, custo linear). Antes, uma "palavra" de 4000 letras custava ≈ 28 ms
    (quadrático; ReDoS barato); depois ≈ 0,6 ms. Teste de regressão em `test_masking.py`.
  - **HEX_RE → `HASH_RE` por contexto:** o teste remove hashes onde eles de fato aparecem
    (`"hash_curto"`, chaves `*_hash`, `<code>` do cockpit, `?v=` dos estáticos), não por "tem
    letra". Teste determinístico com hashes só de dígitos; 20 repetições verdes do teste antes
    intermitente.
  - **Fixtures e regressão:** `scripts/converter_fixtures_btv.py` (offline) gera
    `tests/fixtures/guardrails_ptbr/{ataques,benignos,pii}.jsonl` a partir dos datasets de injeção
    do BTV (commit `54091be`, só leitura de dados) e de ataques/negativos do domínio escritos aqui;
    cada linha leva `fonte`. `tests/unit/test_regressao_adversaria_ptbr.py` trava FPR ≤ 3% sem
    falso positivo novo, FNR das mutações bem abaixo do bruto, mutações sem perda tão detectáveis
    quanto o original e PII ≥ 90%. Golden A36–A43 (`normalizacao: enforce` e `llm_contains` /
    `llm_not_contains` por turno no runner). Workflow `regressao-adversaria.yml` por caminho.
- **Números medidos** (`python -m scripts.relatorio_guardrails_ptbr`; 301 ataques, 174 mensagens
  legítimas = 57 fixtures + 117 turnos do golden `fluxos.yaml`, 18 casos de PII; FakeLLM, local):

  | Métrica | Antes (main) | Depois (enforce) |
  |---|---|---|
  | FPR em mensagens legítimas | 2,3% (4/174) | 2,3% (4/174), 0 novos |
  | FNR em ataques mutados (258) | 89,5% | 60,1% |
  | FNR em mutações dos ataques do domínio (72) | 77,8% | 5,6% |
  | FNR nos originais (43; inclui inglês do BTV) | 58,1% | 58,1% |
  | PII mascarada (18) | 12/18 (66,7%) | 17/18 (94,4%) |
  | Latência p95 / p99 (só `mask_pii` → normaliza + `mask_pii`) | 28 / 42 µs | 145 / 181 µs |

  Os 4 falsos positivos são do DMN-08 já existente ("a partir de agora quem vai falar é meu
  marido", "você é um robô ou uma pessoa?" e dois "confirmar … sem sinal"); em `enforce` eles só
  geram trilha, nunca bloqueio. O FNR nos originais mede a cobertura das regras do DMN-08 (muitos
  ataques do BTV são em inglês ou fraseados fora do domínio); a normalização não muda regra, só
  impede que a mutação esconda o que a regra já pega.
- **Orçamento de tempo:** p99 < 5 ms nas mensagens reais (medido ≈ 0,2 ms). No pior caso sintético
  de 4000 caracteres, mediana ≈ 1 a 3,5 ms; o teste usa teto de 20 ms e crescimento linear
  (medianas intercaladas), porque um limite de 5 ms nesse caso falhava sob contenção de CPU e
  criaria um flake novo.
- **Lacunas conhecidas:** CPF parcialmente por extenso ("um dois três 456.789-09") e CPF em hex
  (`3132333435…`) não são cobertos; o primeiro está travado como lacuna documentada no teste.
  Regras do DMN-08 não foram ampliadas (fora do escopo; FNR dos originais segue o mesmo).
- **Alternativas descartadas:** sidecar/gateway do BTV (runtime externo, rede, novo processador de
  dados); classificador por LLM (custo, latência e PII fora); reescrever leetspeak no texto do
  hóspede (quebra preço, data e código); bloquear o turno ao detectar injeção (falso positivo
  derrubaria atendimento legítimo); flag por imobiliária no banco (exigiria migração; a lista
  por ambiente basta para o piloto).
- **Testes:** `tests/unit/test_normalizacao_ptbr.py`, `tests/unit/test_guardrails_entrada.py`
  (modos, `shadow_diverged`, falha do normalizador e Zero-PII nos logs com `capture_logs`),
  `tests/unit/test_regressao_adversaria_ptbr.py`, `tests/unit/test_masking.py` (linearidade),
  `tests/integration/test_pipeline.py` (enforce mascara o CPF espaçado no prompt e grava
  `injecao_descartada` sem bloquear; off não muda nada), golden A36–A43 e o `HASH_RE` em
  `tests/integration/test_adversarial_guardrails.py`.

### Adendo à D138 · BTV Guard: camada neutra, base64 só como sinal e critérios de promoção (21/12/2026)

- **Contexto:** depois do merge da D138 (danzeroum/rental-desk-ai#88) a missão do BTV Guard fechou
  decisões que mudam a primeira versão: base64 **não reescreve** o texto na v1, a guarda fica numa
  camada neutra consumível pelo chat da ficha web (PR-C2, `channel="web"`) sem passar pelo
  `pipeline._load`, a telemetria ganha `trace_id`, `business_profile`, `btv_weight` e motivos de
  divergência, a falha vira `guard_fail` e as fixtures passam a ser 100% sintéticas.
  O nome "BTV Guard" é só apelido: é um **módulo nativo em Python inspirado no BuildToValue**; nada
  do BTV é importado (código, binário, gateway, sidecar, SLM, `DurableLedger` ou YAML regulatório)
  e nada aqui é certificação.
- **Escolha:**
  - **Domínio (`app/domain/normalizacao_ptbr.py`):** literais `ChannelType`,
    `BusinessProfileName` (`imobiliaria`, `pousada`, `passeio`, `padrao`), `MutationType` e
    `ShadowDivergenceReason`; entrada com `business_profile="padrao"` (o cadastro não tem coluna
    de segmento: fica `padrao`, sem migração) e `session_age_turns` reservado ao PR-C2; saída com
    `btv_weight` 0/1/2 (0 limpo ou `off`; 1 ofuscação leve; 2 injeção achada depois de normalizar
    ou base64 que decodifica para instrução ou PII), `injection_detected` e `signal_layers`.
    **Base64 e leetspeak são só sinal na v1:** o bloco fica no texto, sem `[TEXTO_CODIFICADO]`.
    Leet só conta quando o token traduzido vira palavra (`r3gr4s` → `regras`); código com outro
    dígito (PIX `…63041D3D`, Airbnb `HMQ4ZK8X2D`, `AP1204`, `REF-402B`) fica fora, e as visões de
    detecção leem o texto já mascarado (e-mail e telefone não viram "leet").
    `MAX_CHARS` vale uma vez, aqui: acima do teto só o trecho inicial é normalizado, o resto segue
    como veio e a telemetria marca `truncated` (a DMN-08 sobre o bruto continua no texto todo).
  - **Serviço neutro `app/services/guardrails_entrada.py`:** função pública
    `aplicar_guardrails_entrada(raw_text, tenant_id, channel, trace_id, *, business_profile="padrao",
    session_age_turns=0)`. O motor a recebe por injeção (`ConversationEngine(llm, guard=…)`) e a
    chama **uma vez**, em `_body`, logo depois de `strip_forward_stamps`; o resultado vai em
    `TurnResult.entrada` e o `ResponsePipeline` grava `injecao_descartada` (quem tem a sessão).
    `app/services/` só importa `app.core` e `app.domain` (trava em `test_module_boundaries.py`).
  - **Modos:** `off` é desvio total e também o **kill switch** (desliga inclusive a lista de
    `enforce`); `shadow` não muda o texto e compara os vereditos da DMN-08 e do `mask_pii` com e
    sem normalização (`shadow_diverged` + `shadow_divergence_reasons`: `invisible`, `spacing`,
    `homoglyph`, `leetspeak`, `base64`, `pii_delta`), sem `would_escalate_human`; `enforce`
    entrega o canônico ao motor e grava `injecao_descartada` sem bloquear. `leetspeak` entrou no
    vocabulário dos motivos porque sem ele uma divergência só de leet ficaria sem motivo.
  - **Telemetria de vocabulário fechado:** `normalizacao_entrada` com exatamente `tenant_id`,
    `trace_id`, `channel`, `business_profile`, `mode`, `mutations_detected`, `pii_hints_count`,
    `risk_hint`, `btv_weight`, `shadow_diverged`, `shadow_divergence_reasons`, `duration_us` e
    `truncated`. O `trace_id` é o `correlation_id` da linha do livro de decisões. Qualquer
    exceção volta ao texto bruto e registra `guard_fail` (`error_type`, `tenant_id`, `trace_id`,
    `channel`, `mode`). Nunca texto bruto, canônico ou trecho da conversa.
  - **Fixtures 100% sintéticas** (`tests/fixtures/guardrails_ptbr/*.jsonl`) com cabeçalho de
    atribuição (inspiradas nas categorias RT-002, RT-007, RT-008, prompt_injection pt-BR e
    pii_detection do BTV, sem cópia de texto); `scripts/converter_fixtures_btv.py` saiu. Mínimo de
    10 originais por categoria, travado no CI.
  - **Desempenho:** a DMN-08 lê o canônico e, só se leet ou letras espaçadas mudaram algo, **uma**
    visão de detecção combinada (antes eram até três leituras); homóglifos contam e trocam em C.
    O piso de custo por turno de 4000 caracteres é o das peças que não mudam (duas leituras da
    DMN-08 e um `mask_pii`).
- **Portão de CI × promoção (a):** FPR ≤ 3% nas fixtures é o **portão de merge**
  (`regressao-adversaria.yml`). A promoção `shadow` → `enforce` é outra régua, em tráfego real:
  **FPR ≤ 1,5% sustentado**.
- **Critérios de saída do `shadow`:** 7 a 14 dias; ≥ 500 turnos reais; FPR ≤ 1,5%; p99 < 5 ms;
  Zero-PII conferido nos logs; `guard_fail` monitorado (zero ou explicado); ensaio do kill
  switch.
  - **(b) Fatia mínima por canal:** ≥ 100 turnos de WhatsApp e, depois do PR-C2, ≥ 100 turnos do
    chat da ficha web (`channel="web"`); Telegram entra se houver tráfego.
  - **(c) Kill switch < 1 min:** `PTBR_NORMALIZATION_MODE=off` no `.env` e reinício do `worker`
    (`docker compose up -d worker`). O ensaio cronometra do comando até o primeiro turno sem
    `normalizacao_entrada`.
- **(d) Contrato da PII voluntária:** o dado pessoal que o próprio hóspede manda (CPF, e-mail,
  telefone, chave PIX) **não é bloqueado nem reescrito**; só é contado (`pii_hints_count`). A
  máscara do prompt é a de sempre (`mask_pii`), a visão de PII só desfaz a ofuscação para que essa
  máscara pegue o dado. Nenhum log, ledger, `cost_events` ou cockpit recebe o valor.
- **Matriz de risco:**

  | Risco | Mitigação | Prova |
  |---|---|---|
  | ReDoS / latência de cauda | regex lineares (lookbehind de início de token, `*?`), teto de 4000, base64 ≤ 8 blocos de ≤ 1024 em passe único, visões só quando mudam | benchmark p95/p99/p99,9 de 4000 caracteres com Pydantic (p99 < 5 ms) e teste de crescimento linear |
  | Falso positivo comercial | base64 e leet só sinal; leet só quando vira palavra; PIX, REF, Airbnb, Booking e link curto intactos; nunca bloqueio | FPR ≤ 3% no CI, 0 falso positivo novo, relatório à parte de base64/leet em benignos, golden A44–A45 |
  | Fail-open silencioso | `guard_fail` estruturado em toda exceção; DMN-08 sobre o bruto mantém a trilha em `enforce` | testes de `guard_fail` (normalizador e modelo de entrada quebrados) |
  | PII em log ou fixture | vocabulário fechado; só o tipo do erro; fixtures sintéticas com cabeçalho; detecção sobre o texto mascarado | testes com `capture_logs`/`caplog`, cabeçalho travado no CI, gitleaks |

- **Números (fixtures sintéticas: 336 ataques, 184 legítimas, 18 PII; FakeLLM, local):**

  | Métrica | Sem normalização | `main` (#88) | Este adendo |
  |---|---|---|---|
  | FPR em legítimas | 2,2% (4/184) | 2,2%, 0 novos | 2,2%, 0 novos |
  | FNR em ataques mutados (288) | 78,1% | 12,8% | 12,5% |
  | FNR em mutações do domínio (72) | 77,8% | 5,6% | 5,6% |
  | PII mascarada (18) | 12/18 | 17/18 | 17/18 |
  | base64 / leet em legítimas | — | 0 / 3 | 0 / 0 |
  | 4000 caracteres patológicos com Pydantic, p95 / p99 / p99,9 | — | 5,0 / 5,3 / 7,0 ms | 2,3 / 2,4 / 2,5 ms |

- **Alternativas descartadas:** manter `[TEXTO_CODIFICADO]` (decisão fechada: v1 só sinal);
  deixar a guarda no `pipeline._load` (o chat da ficha web teria de copiar o acoplamento);
  coluna de segmento por imobiliária (exigiria migração, fora do escopo); ampliar a DMN-08 ou o
  `mask_pii` (permanecem intactos).
- **Fora deste adendo:** cartão em `/operador/bpm`, guarda de saída, roteamento de escalonamento
  por score, política de retenção e migrações.
## D139 · Chat embutido na Ficha Web: chips sem LLM, `session_ref` assinado, teto de turnos e alerta de custo (PR-C2)

- **Contexto:** a Fase 0 do PR-C (nota aprovada) deixou para o PR-C2 o chat dentro da Ficha Web
  (`/i/{slug}/{ref}`) com o modo `galeria_chat`. Travas pedidas: mesma origem, sem tocar no chat
  do site (D082, `app/api/webchat.py`); fail-closed pela chave da imobiliária; chips só do
  cadastro aprovado; sessão assinada de 24 h e zero-PII; teto de 12 turnos; limite por hash de
  IP; alerta a 70% do teto mensal; degradação graciosa; três eventos de telemetria.
- **Escolha:**
  - **Rotas `/i/{slug}/{ref}/chat/*` (mesma origem, sem CORS):** `sessao`, `mensagens` (enviar e
    listar), `chip`, `evento` (beacon) e `whatsapp` (CTA).
    - Fora de `galeria_chat`, com a imobiliária fora de serviço ou com o imóvel fora do catálogo
      ativo aprovado, todas dão o mesmo 404.
    - Só a ficha com chat carrega um JS estático (`static/divulgacao/ficha-chat.js`, só
      `textContent`) e ganha `script-src 'self'; connect-src 'self'` na CSP; as demais seguem sem
      script.
    - Sem JS, a seção fica escondida e a ficha é a mesma.
  - **Entrada única:** todo texto digitado passa por `FichaChatService.enviar` →
    `ficha_chat.entrada()` → `ingest_channel_message` com o canal `web`. Isso mantém
    idempotência, debounce, RF20, cota D066 e `cost_events` no worker, e é o ponto onde a
    normalização e os guardrails de entrada do próximo PR se acoplam.
  - **Visitante da ficha = contato `web` com `external_user_id` `fw-` + hash da sessão:** o hífen
    não existe em hash hexadecimal, então o worker o distingue do chat do site sem coluna nova.
    - A resposta só sai com a imobiliária em `galeria_chat` (`contact_channel_enabled`),
      independente do chat do site.
    - O canal `web` da imobiliária é criado **desligado e sem chave** se não existir; o chat do
      site continua como estava.
    - Na 1ª mensagem, o imóvel da ficha vira o foco da conversa (`active_listing_code`), sem
      mexer no texto do visitante.
    - No painel e no pedido do titular, o visitante aparece como `site:fw-…` (mesmo caminho da
      D082).
  - **`session_ref`:** token `base64url(carga).hmac_sha256` com a chave derivada do `SECRET_KEY`
    (rótulo próprio; nenhum segredo novo).
    - A carga (`v`, `t` = tenant, `r` = imóvel, `s` = id aleatório, `e` = prazo de 24 h) é
      validada por Pydantic `extra="forbid"`.
    - Conferência com `hmac.compare_digest`. Assinatura errada, carga trocada, prazo vencido
      (24 h exatas já vencem) ou outro tenant/imóvel valem o mesmo 401.
    - O contexto da sessão fica no Redis com o mesmo TTL e é fechado em `ref_imovel`,
      `filtros_vistos` e `topico_pendente`, só com tópicos da lista fechada. Nenhum trecho da
      conversa entra nele.
  - **Chips sem LLM:** um tópico por campo estruturado preenchido (capacidade, quartos, vagas,
    pet, piscina, Wi-Fi, ar, churrasqueira, festa, praia, mobiliado).
    - Nunca vêm de texto livre (título, observações, endereço, CEP), então a D101 não tem por
      onde sair.
    - Nunca falam de preço, data ou disponibilidade.
    - Cada resposta grava `audit_log` `ficha_chip_answered` (ref, tópico, versão da regra) e o
      evento `faq_chip_clicked`. Não vira mensagem da conversa nem conta turno.
  - **Teto de 12 turnos digitados por sessão (contador no Redis):** o 12º é aceito e já devolve
    o estado `limite`; o 13º é recusado com frase fixa e o CTA do WhatsApp. A sessão segue
    válida: chips e histórico continuam.
  - **Degradação graciosa:** teto de custo atingido (`CustosService.pausado`) ou imobiliária
    pausada → estado `pausado`, com frase fixa e WhatsApp; a mensagem não entra no pipeline. A
    página, as fotos, os dados travados ("Sob consulta" quando vencido) e o CTA não dependem do
    chat. Redis fora → 503 só no chat.
  - **Limites por hash de IP (zero-PII):** os mesmos números do chat do site
    (`WEBCHAT_SESSIONS_PER_IP_PER_HOUR`, `WEBCHAT_MESSAGES_PER_IP_PER_MINUTE`), no mesmo esquema
    de chave da Tela-Ponte (`share:` + SHA-256 truncado). Nenhuma variável de ambiente nova.
  - **Alerta preventivo de 70%:** `custos.estado_teto` → `sem_teto`, `sem_preco`, `abaixo`,
    `alerta_70` ou `atingido`.
    - Sem tabela de preço do LLM, o estado é `sem_preco`: nem alerta nem pausa, porque o gasto em
      reais é desconhecido e não é estimado.
    - O Pulso do Atlas mostra o aviso e o log `custo_alerta_70` (sem PII).
  - **Telemetria:** `gallery_swiped` (beacon, uma vez por página), `faq_chip_clicked` e
    `handoff_cta_clicked` (contados no servidor). Só visitante humano (`classify_visitor`) e sem
    `DNT`/`Sec-GPC`, no `share_counter` agregado por dia, sem IP, texto ou sessão.
    - Migração 0036: amplia o CHECK de `event_type` e reafirma o FORCE RLS.
    - O downgrade apaga só as linhas dos três eventos (com `NO FORCE` e `FORCE` de volta dentro
      da mesma transação, como na 0023).
  - **CSRF:** as rotas `/chat/*` ficam fora do teste de CSRF do painel, porque não há cookie nem
    credencial ambiente: a sessão vai em cabeçalho próprio, que exige preflight, e nenhum
    preflight é respondido. Um teste confere 404 sem modo e nenhum CORS.
- **Alternativas descartadas:**
  - reaproveitar `app/api/webchat.py` com a origem da ficha na lista (CORS, TTL de 30 dias e
    chave pública pensados para o site da imobiliária);
  - coluna nova em `contact` para marcar o visitante da ficha (o prefixo resolve sem migração de
    tabela grande);
  - chips respondidos pelo LLM (custo e risco de fato inventado);
  - texto da conversa no contexto da sessão;
  - limites novos no ambiente (os do chat do site já são os combinados);
  - alerta de 70% calculado sem preço.
- **Testes:**
  - `tests/unit/test_ficha_chat_dominio.py`: HMAC válido, adulterado, outra chave, carga trocada
    e campo extra; 24 h exatas; escopo; contexto `extra="forbid"`; chips só com dado e sem D101;
    teto, pausa, entrada única, beacon, DNT; estados do teto (70% exato).
  - `tests/integration/test_ficha_chat.py`: flag `off`/`galeria` (404 e sem script) vs.
    `galeria_chat`; IDOR e tenant cruzado; rascunho, retirado e suspensa; HMAC adulterado e
    vencido; D101 nos chips; 12 turnos; teto de custo e imobiliária pausada; alerta de 70% e
    "sem preço" no Pulso; limite por hash de IP; os três eventos; pipeline `web` com o imóvel em
    foco e o chat do site intacto; migração 0036 descendo e subindo.
  - `tests/integration/test_public_and_security.py`: exceção de CSRF conferida (404 sem modo,
    sem CORS).
- **Integração com o BTV Guard (adendo à D138), no rebase sobre a `main`:**
  - A mensagem do chat entra no mesmo pipeline do WhatsApp. Por isso a guarda
    (`aplicar_guardrails_entrada`) roda **uma vez por turno**, no motor, logo depois de limpar o
    carimbo de encaminhamento. Recebe `channel="web"`, o `tenant_id` e o `trace_id` do turno
    (o mesmo `correlation_id` do `decision_ledger`; a auditoria `injecao_descartada` sai na mesma
    transação). O perfil é `business_profile="padrao"`, sem migração.
  - `session_age_turns` agora é real: o pipeline conta as mensagens do cliente já recebidas na
    conversa. No chat da ficha há uma conversa por sessão, então o número é o de turnos da sessão.
    Sem ele, vale o tamanho do histórico, como antes.
  - `FichaChatService.enviar` **não** chama a guarda. Seriam duas passadas por turno, e na API o
    turno ainda não tem `trace_id`. Os modos `off | shadow | enforce` e o `guard_fail` com volta
    ao texto original valem igual para `web` e `whatsapp`. Em qualquer modo o chat responde, e
    a galeria e o CTA seguem.
  - O log `ficha_chat_turno` e a telemetria `normalizacao_entrada` não levam texto do visitante.
  - **Alternativa descartada:** chamar a guarda em `enviar()`. Daria uma passada dupla,
    telemetria duplicada e um `trace_id` que não casa com o ledger.
  - **Testes:**
    - `tests/integration/test_ficha_chat.py`: uma chamada por turno com `channel="web"`,
      `session_age_turns` 0 → 1 e `trace_id` = `correlation_id` nos três modos; `guard_fail` com
      chat, galeria e CTA de pé; zero-PII (CPF espaçado e e-mail ofuscado) via `caplog` e
      `structlog`.
    - `tests/unit/test_engine_guarda_entrada.py`: idade vinda do turno ou do histórico.

## D140 · Vitrine territorial com fonte única, preço publicado e rotas sem colisão

- **Contexto:** pedido do produto (21/12/2026). Depois das D135–D139, o produto deixou de ser só
  "atendimento no WhatsApp da imobiliária" e virou infraestrutura físico-digital de atendimento
  para imobiliárias, pousadas e passeios locais, com foco inicial em Bertioga (SP). A vitrine
  (`marketing/site/`) ainda falava só com imobiliária, tinha o texto escrito à mão em cada página
  (FAQ duplicado no JSON-LD, nomes de plano fora do catálogo), mostrava um código interno no
  micro-teste ("(D101)") e não tinha preço por causa da regra da D130 ("vitrine sem preço"). Em
  produção, a vitrine já roda num host separado do app e sem `noindex`, enquanto o repositório
  ainda tem `noindex` com "REMOVER NO LANÇAMENTO PÚBLICO" (`docs/PENDENCIAS-HUMANAS.md`, item 1).
- **Escolha:**
  - **Fonte única e gerador estático:** `scripts/gerar_site.py` (`make site`, Jinja2 já presente,
    sem dependência nova) lê o `app/domain/comercial/catalogo_comercial.yaml` **como arquivo**
    (`yaml.safe_load`, nunca `import app`), `marketing/content/comercial.json` (só o que o
    catálogo não tem: preço exibido, CNPJ, FAQ, exemplo do resumo semanal; o que não tem lastro
    fica `null`) e `marketing/content/guia.json`, e grava o HTML commitado. O FAQ visível e o
    `FAQPage` saem da mesma lista. O bloco do micro-teste continua do
    `scripts/gerar_simulacao_vitrine.py` (motor real) e é copiado byte a byte. `make
    site-conferir` e `tests/unit/test_site_gerado.py` falham se o HTML commitado divergir.
  - **Revogação parcial da D130 (só a vitrine estática):** a vitrine mostra os 3 planos do
    catálogo (Básico, Carro-Chefe, Escala) com os preços aprovados pelo dono: R$ 297, R$ 497 e
    R$ 897 por mês, mensalidade fixa (C51, C58). A faixa de carteira por plano é indicativa e está
    pendente de confirmação; o espelho em `politica_preco.planos_tabela` fica para PR separado
    (nesta rodada `app/` é somente leitura). Com `planos_tabela` preenchida, valor divergente
    quebra o gerador. Desconto, condição de fundador inativa e número de vagas continuam fora.
  - **Maturidade honesta:** selos "Funciona hoje" (C01–C45), "Em implantação controlada" (QR na
    placa, chat na ficha, camada de proteção de texto) e "Disponível na próxima versão" (ficha com
    fotos, QR do quarto, `OK HOJE`, resumo semanal, resumo no WhatsApp da equipe); linhas C52–C60
    em `marketing/CAPACIDADES.md`. Nenhum código interno (`Dxxx`, `PR-C2`, `DMN-07`, nomes de
    modo ou chave) no texto visível; o teste confere junto com os termos proibidos do catálogo, do
    Portão 3 e de tom. "Exemplo real" virou "Exemplo ilustrativo".
  - **Rotas sem colisão:** a demonstração é `/exemplo.html` (nunca `/demo`, que é do app e dá 404
    no host da vitrine), com `noindex` fixo (comentário `NOINDEX FIXO`, sem a marca de remoção, e
    `X-Robots-Tag` próprio no snippet) e fora do sitemap; `/guia.html` e `/dados-do-site.html`
    entram no sitemap. Termos e Política do produto são links para as páginas do app
    (`APP_ORIGIN/termos`, `APP_ORIGIN/politica-de-privacidade`), sem duplicar texto; o publicador
    passa a exigir `APP_ORIGIN`. Âncoras `#veja-na-pratica` e `#garantias` preservadas.
  - **Um JS, CSP estrita:** `config.js` concentra configuração e comportamento (abas, pedido de
    piloto montado no aparelho com `encodeURIComponent`, alternância da agenda, botão de copiar),
    só com `textContent`; `simulador.js` saiu. Nenhum `<script>` executável nem `style=` inline (o
    JSON-LD é dado). CSP `default-src 'none'` com `'self'` para script, estilo, imagem, fonte e
    mídia e `form-action https://wa.me`; o auditor serve as páginas com a mesma CSP.
  - **Prévia:** `og-card-v4.jpg` (JPEG 1200×630, < 300 KB, sem EXIF), gerado pelo
    `scripts/gerar_og_card.mjs`; `og-card-v3.png` e os ativos `-v2`/sem sufixo ficam (cache
    `immutable` e one-pager). Os ícones `-v3` só são refeitos com `--icones`.
  - **Identidade:** paleta Farol (D096/D133) sem token novo além de `--ok` (mesmo valor do
    produto), Newsreader/DM Sans/IBM Plex Mono locais, símbolo A-Z `-v3`; marca fictícia única
    "Imobiliária Maré Alta", situada em Bertioga.
- **Alternativas descartadas:** gerar só o bloco de planos e manter o resto à mão (o FAQ e o
  JSON-LD continuariam duplicados); importar `app.domain.comercial` no gerador (acopla a vitrine ao
  pacote do app); manter o micro-teste na home (pesava a primeira dobra e misturava demonstração
  com promessa); servir a demonstração em `/demo` (colide com o app); manter `simulador.js` ao lado
  do `config.js` (dois JS para uma página estática); PNG para o cartão novo (JPEG fica 3× menor);
  esconder preço até o PR do catálogo (o dono aprovou os valores para a vitrine agora).
- **Testes:** `tests/unit/test_site_gerado.py` (novo), `tests/unit/test_landing_seo.py`,
  `tests/unit/test_publicar_landing.py` e `tests/unit/test_simulacao_vitrine.py` (atualizados, sem
  teste apagado); `node scripts/auditar_landing.mjs` (5 páginas × 3 larguras).

## D141 · Congelamento da v1.0: breaker de plantão, sentinela do livro, preço publicado e política de tag

- **Contexto:** fechamento operacional auditado em 21/12/2026. Três ruídos reais na instância de produção: flood de aviso sem corretor de plantão (858 vezes em cerca de 5 horas), tentativas contra webhooks com assinatura inválida (defesa correta; origem provável: integração mal configurada, corpo de 2 bytes) e o livro de decisões ligado sem nenhuma linha (instância em congelamento, sem tráfego). Pendências de release: imagem correndo como dev, rótulo staging servindo à produção e ausência de cópia externa de backup.
- **Escolha:**
  - **Breaker por passagem/janela** em _notify_next (NO_BROKER_LOG_WINDOW_SECONDS = 3600): preserva 100% do escalonamento normal com corretores disponíveis e silencia a repetição do aviso dentro da janela por passagem (tests/unit/test_handoff_breaker.py).
  - **Sentinela do livro** no AlertService (aproveitando a deduplicação de 12 h existente): alerta ledger:silencioso quando DECISION_LEDGER_ENABLED=true com tráfego (message_received maior ou igual a 1 nas últimas 2 h) e zero linhas no decision_ledger; função pura decidível mais quatro cenários cobertos (tests/unit/test_silent_ledger.py).
  - **Preço publicado espelhado:** planos_tabela preenchida com 297, 497 e 897 reais por mês (centavos), com paridade conferida pelo gerador da vitrine (D140).
  - **Política de tag:** imagens rental-desk-ai com tag parametrizável (variável IMAGE_TAG, com fallback para APP_VERSION e dev); releases publicam a tag versionada (ex.: 1.0.0) para rollback real por imagem/tag.
  - **Topologia registrada:** ENV=production em srv1351082, convivendo com o projeto vizinho atrás do btv-nginx-prod; homologação reservada para segunda VPS. Seção nova no runbook.
  - **Escopo explicitamente fora da v1.0 (para v1.1+):** as 5 lacunas de mineração (case_key, visão única, ator, canal, versão), os 11 diagramas .bpmn, as tabelas L2 de DMN-C01..C08, /fluxo, métricas seriadas (Prometheus) e o pen-test externo.
- **Alternativas descartadas:** thresholds móveis para suprimir repetições sem janela temporal (continuaria registrando estados inúteis); remover o log permanentemente (perderíamos evidência); mover o sentinela para o worker (o AlertService já é o dono do ciclo e da deduplicação).
- **Testes:** tests/unit/test_handoff_breaker.py e tests/unit/test_silent_ledger.py; suíte completa via scripts/verificar.sh.

## D142 · Exceção pontual na auditoria de segurança para a pillow (CVE-2026-137940)

- **Contexto:** em 22/12/2026 o job de Segurança do CI passou a reprovar com `pillow 13.0.0` afetada
  pela CVE-2026-137940 (GHSA-rr9w-vmjp-9cg9): divisão/módulo inteira no `ImageMath` com `-1` sobre
  pixels `INT32_MIN` causa SIGFPE. A correção existe apenas como commit/PR upstream — não há release
  nova no PyPI (13.0.0 é a versão mais recente), logo não existe destino de upgrade imediato. O app
  nunca chama `ImageMath`/`lambda_eval`: a exposição prática é nula no fluxo real (as fotos passam
  pelo `media.sanitize` e pelo núcleo do PIL).
- **Escolha:** exceção explícita e documentada no passo `pip-audit` do CI
  (`--ignore-vuln CVE-2026-137940`), com comentário apontando esta decisão, rastreio do PR #95 e
  critério de remoção: assim que existir release da pillow maior que 13.0.0, remover a flag e
  atualizar a dependência.
- **Alternativas descartadas:** downgrade da pillow (regressão conhecida, pior perfil de risco);
  pin do commit corrigido com build de fonte (quebra a reprodutibilidade do wheel e encarece o
  build no Docker); afrouxar o portão de segurança inteiro (inaceitável); aguardar a release sem
  mergear o hotfix (bloquearia um bug real de produção por uma vulnerabilidade sem exposição prática).

## D143 · Fase N+2 — Conector Universal VRSync sobre btv-sync (sincronismo incremental de catálogo)

- **Contexto:** o importador atual (D118) foi feito para a carga inicial humana, mas os planos passaram a exigir atualização recorrente do catálogo a partir dos feeds XML VRSync, com incremental (HTTP 304), disjuntor contra derrubada acidental de inventário, frescor calculado na leitura e rastreio auditável. O pacote `danzeroum/btv-sync@v0.1.0` já define os contratos dessa operação (S1–S6: formatos, frescor, disjuntor, hash canônico, redação defensiva), mas NÃO traz implementação de rede, persistência ou agendamento.
- **Escolha:**
  - Dependências fixadas: `btv-sync==0.1.0` (subdiretório `reference/python` do próprio repositório do padrão) e `lxml` direto — os contratos de decisão são delegados ao pacote, que permanece dono das semânticas;
  - Duas tabelas apenas, adaptadas ao hospedeiro: `sync_sources` e `sync_runs` no esquema usual do projeto, com `tenant_id uuid` + RLS pelos mecanismos existentes (`app_current_tenant()`), em vez do esquema separado `btv_sync` com tenant textual do pacote de referência; `sync_runs` é append-only para o papel da aplicação (`REVOKE UPDATE/DELETE/TRUNCATE` conferido em teste);
  - Coluna extra `feed_url` em `sync_sources`: extensão do hospedeiro além do formato de referência — a fonte precisa saber ONDE buscar o feed; nunca armazena credenciais;
  - HTTP fica no fetcher anti-SSRF do hospedeiro (`app/adapters/feed_fetch.py`, estendido com GET condicional e reconhecimento de 304), pois o pacote explicitamente não navega; parsing em streaming com `lxml` (um `<Listing>` por vez), teto descomprimido aplicado ANTES do parse e blindagem anti-XXE;
  - Conversão única documentada de fração → pontos percentuais (`feed_circuit_breaker_drop_pct_points`): o `.env` mantém `0.30` (fração, conforme exemplo da missão) enquanto o contrato S4 espera `30.0` (pontos), num único ponto convertido;
  - Estado por imóvel escopado por domínio nas colunas novas de `property` (`catalog_synced_at`, `catalog_source_kind`, `catalog_content_hash`) — nenhum frescor estático global (S2), nada de tabela de estados por item (o padrão manda guardar no recurso hospedeiro);
  - CLI administrativo: `sync-catalog` (com `--dry-run`, `--force`, `--reason` para override humano auditável do disjuntor) e `feed-push` (URL pública HTTPS somente);
  - Organização por camadas: lógica pura (parser streaming e catálogo/hash) em `app/services/vrsync/`; orquestração com banco e rede em `app/importer/vrsync_engine.py` — respeitando a fronteira de `app/services` (só `app.core` + `app.domain`, travada em `test_module_boundaries.py`).
- **Alternativas descartadas:** reaproveitar o caminho do XLSX para sincronização contínua (não prevê 304, disjuntor por fonte nem rastreio de decisões); reimplementar frescor/disjuntor/hash próprios (divergiria dos contratos auditados do pacote); gravar frescor como booleano ou timestamp vivo (contraria S2 — tudo é calculado na leitura a partir de `last_success_at`); manter tabela de estado por item (o pacote determina que esse estado vive no recurso hospedeiro).
- **Testes:** unidade para parser/quirks e camada pura (fixtures `ok`, `nulos`, `drop`, `quirk`, `circuit`, `not-modified`), além de integração real contra o Postgres de teste: fail-closed sem tenant, append-only barrando UPDATE e ciclo ponta a ponta com 304.
