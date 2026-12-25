# Runbook de operação

Escrito para que outra pessoa opere o sistema sem o autor: instalação, rotina, alertas,
backup e restauração, falhas e incidentes.

## Instalar numa VPS nova

1. VPS Ubuntu LTS no Brasil (sugestão inicial: 4 vCPU, 8 GB), domínio com registro A apontando para ela.
2. `git clone` do repositório na VPS e, na raiz dele:
   ```bash
   sudo DOMAIN=app.suaempresa.com.br ./deploy/install.sh
   ```
   Homologação, em outra VPS: `sudo ENV=staging DOMAIN=homolog.suaempresa.com.br ./deploy/install.sh`.
3. O script instala o Docker, gera `.env` (permissão 600) com segredos aleatórios, sobe os serviços,
   aplica as migrações e confere o `/health`.
4. **Ordem obrigatória (`deploy/postgres/init-roles.sh` antes de `make migrate`):** as migrações
   dependem dos papéis de banco criados pelo script de init — inclusive o papel estreito
   `rentaldesk_lookup`, usado pela migração 0038. Em máquina nova isso acontece sozinho na primeira
   subida do Postgres; em upgrade que traga papel novo, rode primeiro
   `bash deploy/postgres/init-roles.sh` (idempotente) e só então `make migrate`.
5. **Guarde uma cópia do `.env` fora da VPS** (cofre de senhas). Sem o `BACKUP_PASSPHRASE` os backups
   não podem ser abertos.

O `install.sh` pode ser rodado de novo: não troca o `.env` nem apaga dados. Para mudar o domínio,
edite `DOMAIN` no `.env` e rode `make up`.

## Conectar o WhatsApp e a transcrição

No `.env` (depois `make up`):

| Variável | Valor |
|---|---|
| `WHATSAPP_PROVIDER` | `cloud_api` |
| `WHATSAPP_API_BASE_URL` | URL da Cloud API da Meta ou do parceiro |
| `WHATSAPP_AUTH_HEADER` / `WHATSAPP_AUTH_SCHEME` | ex.: `Authorization` + `Bearer` (Meta); `D360-API-KEY` + vazio (parceiro) |
| `WHATSAPP_APP_SECRET` | segredo do app, para conferir a assinatura do webhook |
| `WHATSAPP_VERIFY_TOKEN` | gerado pelo `gen-env.sh`; cadastrar o mesmo no parceiro/Meta |
| `TRANSCRIBER_PROVIDER` / `TRANSCRIBER_API_KEY` | `openai_compatible` + chave (contrato sem uso para treino) |
| `LLM_PROVIDER` / `LLM_MODEL` / `LLM_API_KEY` | `anthropic` + modelo escolhido pelo `make golden-live` + chave |
| `LLM_EFFORT` | `low` (padrão); subir só se o conjunto de ouro mostrar ganho |

URL do webhook para cadastrar: `https://<domínio>/webhooks/whatsapp`.
O token de acesso de cada imobiliária fica cifrado no banco (assistente de implantação, M10).

## Primeiro acesso, imobiliárias e equipe

O painel exige e-mail + senha + autenticador (TOTP) para todos.

| Comando | O que faz |
|---|---|
| `make operator EMAIL=voce@exemplo.com` | Cria o operador e imprime o convite (72 h; também por e-mail com SMTP). O `install.sh` já pergunta no fim. |
| `make tenant NAME="Imobiliária Sol" EMAIL=gestor@sol.com` | Cria a imobiliária (em implantação), o aviso de privacidade v1 e convida o gestor. Roda no contêiner do scheduler, o único com o papel de operação. O caminho do dia a dia é o painel: Operador → **Nova imobiliária** (D084). |
| `make provision-demo OPERATOR=... EMAIL=... CATALOG=...` | Demo comercial em um comando: imobiliária em implantação com perfil, catálogo aprovado e link de test-drive (D119; veja a seção própria). |
| `make reset-totp EMAIL=pessoa@exemplo.com` | Perdeu o celular: apaga o autenticador e encerra as sessões; no próximo login a pessoa cadastra outro. |
| `make seed-demo` | Cria ou renova a "Imobiliária Demo Riviera" (10 casas fictícias, temporada corrente). As conversas das imobiliárias demo são apagadas às 3h (menos as do test-drive, que têm expurgo próprio). Test-drive por link: Operador → Test-drive por link (`/operador/demo`); revogar fecha e apaga na hora (D106). |

O gestor convida a equipe em **Configurações**; cada pessoa aceita os avisos no WhatsApp na própria página
**Meus avisos** (sem aceite, nenhuma mensagem ativa sai). O operador vê a saúde de todas as imobiliárias
em `/operador` e entra em qualquer uma com "Entrar como suporte", **escolhendo o motivo** (chamado,
comprovação, implantação, incidente, auditoria) e, se quiser, um detalhe curto como o nº do chamado.
Sem motivo não entra. Quem, quando e para quê fica no `audit_log`, e o gestor vê em **Painel → Acessos
do suporte**.

**Gestão das imobiliárias (D084):** Operador → **Nova imobiliária** cria com nome, modalidades e o
e-mail do gestor (convite de 72 h por e-mail; o link também aparece uma vez na tela, para mandar
por outro meio). Em cada linha da Saúde, **Gerenciar** abre:
- **Dados básicos:** nome e modalidades (o endereço do aviso de privacidade não muda).
- **Gestor:** e-mail que já é da equipe reenvia o convite; e-mail novo convida e cancela o
  convite pendente anterior. Gestor que já ativou a conta continua (a equipe tira em Equipe).
- **Suspender / Reativar**, com motivo obrigatório (vai para a trilha, sem dado pessoal).
  Suspensa: o assistente não responde (as mensagens ficam guardadas), o chat do site mostra
  "indisponível", o escalonamento para e o painel da imobiliária fica **só para consulta**, menos
  os direitos do titular. Reativada: quem atendia volta a atender; quem estava na implantação
  volta em modo sombra se já tem planilha aprovada e número, senão volta à implantação.
- Exclusão definitiva não existe no painel (guarda legal da trilha e dos backups).

**Chip de teste e número oficial (D087, D090):** o operador vincula o número em Operador →
Gerenciar → Número do WhatsApp → "Vincular número": ID do número (`phone_number_id`), telefone,
WABA (opcional) e token de acesso, com "Chip de teste" marcado. O token é testado na Meta antes de
gravar, fica cifrado e nunca aparece de novo; o mesmo número não pode estar em duas imobiliárias.
A equipe conversa com ele e recebe os avisos de passagem de verdade.
- **Fechou contrato:** em "Trocar de número ou renovar a credencial", informe o número oficial
  (ID e token do parceiro, Embedded Signup) e desmarque "Chip de teste": a troca é imediata e o
  chip para de receber mensagens por aqui. Mesmo ID com token novo só renova a credencial.
- **Não fechou:** "Desconectar número" com "Também suspender a imobiliária".

Em todos os casos, catálogo, equipe, conversas, passagens, agenda e Google Agenda ficam como
estavam; a trilha grava `whatsapp_linked`, `whatsapp_credentials_updated`, `whatsapp_migrated`
ou `whatsapp_disconnected` com o operador, sem token nem telefone.

**Piloto com chip de teste (D090), em ordem:**
1. `make check-piloto SLUG=<slug-da-imobiliária>`: migrações, configuração, Postgres, Redis,
   marca, contraste, a camada do app móvel (variáveis `APP_JWT_SECRET`/`APP_JWT_ISSUER`/
   `PUSH_PROVIDER` sem mostrar valores, push, migração 0024 com FORCE RLS em `app_session` e
   `app_device`, `/api/v1/app/auth/me` respondendo 401 `UNAUTHENTICATED`, Redis pub/sub e o
   Caddyfile em uso com `flush_interval -1` no SSE) e a imobiliária (situação, número,
   planilha aprovada, equipe com WhatsApp).
   Qualquer FALHA devolve código 1; AVISO é decisão sua. "Em implantação" quer dizer que o
   assistente ainda não responde: inicie o modo sombra (painel > Implantação > Situação e modo
   sombra) antes do teste.
2. Comece em modo sombra (Operador → Gerenciar) e passe a "atendendo" quando a equipe aprovar as
   respostas gravadas.
3. Teste como cliente com um celular **fora da equipe**: mensagem de quem está na equipe é lida
   como comando do corretor ("1", "2", PARAR), não como cliente.
4. `WHATSAPP_ECHO_MUTE=true` só depois de conferir a coexistência
   (`docs/verificacao-coexistencia.md`); antes disso, a resposta pelo app não pausa o assistente.
5. Pausa geral ou modo sombra não travam a agenda: o "1" do corretor confirma e o "2" libera o
   horário; o cliente só é avisado quando a imobiliária está atendendo, e sem nova oferta a
   equipe combina direto com ele.

**Retomada humana (D087):** com `WHATSAPP_ECHO_MUTE=true`, quando alguém da imobiliária responde
pelo app do WhatsApp, o assistente fica em silêncio só naquela conversa, pelo tempo de
Configurações → Assistente (30 min a 24 h). O botão "Devolver ao assistente", em Passagens →
"Em atendimento humano", encerra o silêncio antes do prazo.

**Demonstração com o número de teste da Meta:** exporte o token só no shell e passe o `phone_number_id`:
```bash
export DEMO_WHATSAPP_TOKEN='...'   # não vai para o .env nem para o histórico do git
make seed-demo PNID=123456789012345
```

## Calendários e planilha Google

- O scheduler lê os calendários iCal e as planilhas Google a cada 15 min (`job=calendarios`,
  `job=planilha_google`). Logs: `calendario_sincronizado`, `calendario_falhou`,
  `planilha_google_sincronizada`, `planilha_google_falhou`.
- **Conta de serviço do Google (uma vez):** no Google Cloud, crie um projeto, ative a **Google Drive
  API**, crie uma conta de serviço, gere uma chave JSON e cole o JSON inteiro em uma linha em
  `GOOGLE_SERVICE_ACCOUNT_JSON` no `.env` (depois `make up`). O e-mail da conta aparece no painel para
  os gestores compartilharem a planilha.
- Ajuda para o gestor: `app/web/content/ajuda/calendarios.md`.

## Feed XML VRSync / CanalPro (D118)

- **Pelo painel:** Planilha → "Importar de Feed XML (VRSync / CanalPro)", com o arquivo `.xml` ou
  o link do feed. Entra como rascunho; a conferência mostra o que entrou e o que ficou de fora, por
  motivo. Nada vai ao ar sem a aprovação do gestor.
- **Pela linha de comando** (conferir o feed de um cliente antes da implantação):
  `docker compose exec app python -m app.importer check-vrsync <arquivo.xml|https://...>` (não grava
  nada) ou `vrsync-convert <arquivo|link> --out imoveis.xlsx --report relatorio.json` (gera a
  planilha para enviar pelo painel). Saída 0 só com 0 erros do validador e contas fechando
  (`lidos = válidos + excluídos`).
- **Limites:** `IMPORTER_MAX_FEED_BYTES` (padrão 30 MB) e `IMPORTER_MAX_PROPERTIES` (padrão
  3.000). Pelo painel, o envio de arquivo também esbarra no limite do Caddy (20 MB); feed maior
  vai por link. Acima do limite de imóveis a importação é recusada com a contagem (nunca corta).
- **Recusas comuns:** "o link não aponta para a internet pública" (IP interno ou rede privada),
  "o link não devolveu um XML" (página de login ou HTML), "o XML traz DTD ou entidades" (feed
  fora do padrão; peça ao CRM o XML sem DOCTYPE), "redirecionamentos demais".
- **Rastro:** auditoria `vrsync_imported` (hashes do XML, do `.xlsx` e do catálogo, contagens);
  log `vrsync_importado`. O link do feed nunca é gravado.

## Demo comercial em um comando e resumo do test-drive (D119)

- **Preparar a demonstração de um cliente novo** (no servidor):
  `make provision-demo OPERATOR=voce@exemplo.com EMAIL=gestor@cliente.com CATALOG=/caminho/catalogo.xlsx PROFILE=/caminho/perfil.json ARGS="--dry-run"`.
  Confira o plano (modalidades, contagens, `catalog_hash`) e rode de novo sem `--dry-run`: o
  `catalog_hash` tem de ser o mesmo. `CATALOG` aceita `.xlsx`, `.xml` (VRSync) ou o link
  `https://` do feed. Opções em `ARGS`: `--name`, `--modalities venda,locacao_anual`,
  `--demo-days 3|7` (padrão 7), `--demo-mode cliente|apresentacao`, `--demo-limit 10..2000`,
  `--json`. O arquivo precisa estar dentro do contêiner `app` (por exemplo, copiado com
  `docker compose cp`).
- **Perfil (`--profile`)**: JSON com `razao_social`, `creci`, `endereco`,
  `horario_atendimento`, `telefone`, `regiao_atendida` e, se quiser, `horarios_semana`
  (`{"0": [["09:00", "18:00"]], ...}`, segunda = 0). `email` é aceito mas não é gravado.
- **Saída:** Tenant ID, convite do gestor (72 h, também por e-mail) e o link do test-drive com
  validade e modo. A imobiliária fica **em implantação**; nada vai ao WhatsApp de ninguém.
- **Recusas comuns (nada é gravado):** "a extensão diz .xml mas o conteúdo é planilha .xlsx",
  "o catálogo tem N erro(s)", "modalidade sem imóvel válido no catálogo", "o e-mail do gestor já
  tem conta no painel", "--operator-email precisa ser de um operador ativo".
- **Resumo do test-drive:** Operador → Test-drive por link → **Resumo** na linha do link.
  "Imprimir / Salvar PDF" gera a folha para o cliente; "Baixar JSON" leva os mesmos números. Ao
  revogar ou vencer, o resumo é congelado antes de as conversas serem apagadas e continua
  disponível ("Congelado no encerramento"). Links encerrados antes desta versão mostram
  "indisponível".
- **Rastro:** auditoria `demo_provisioned` (contagens, `catalog_hash`, `source_sha256`; nunca o
  link do feed) e `test_drive_purged`. Falha ao congelar: log `test_drive_expurgo_falhou` com o
  id do link; o expurgo daquele link tenta de novo em 5 min.

## Dossiê LGPD & Governança (D120)

- **Onde:** gestor em Painel → Privacidade → **Dossiê LGPD** (`/painel/dossie-lgpd`); operador
  em Operador → Saúde → "Dossiê LGPD" na linha da imobiliária, ou no detalhe dela
  (`/operador/imobiliarias/<id>/dossie-lgpd`). "Imprimir / Salvar PDF" gera a folha A4 (até 2
  páginas); "Baixar JSON" leva os mesmos fatos e o `dossier_sha256`.
- **Conferir uma cópia antiga:** baixe o JSON de novo; o mesmo `dossier_sha256` quer dizer o
  mesmo estado. Hash diferente: algo mudou (catálogo, pausa, perfil, aviso, provedor
  configurado ou nova linha da trilha). Por isso o documento pede para **reemitir após
  alterações**.
- **"Não configurado (provedor simulado neste ambiente)"** num subprocessador: a variável
  (`LLM_PROVIDER`, `WHATSAPP_PROVIDER`, `TRANSCRIBER_PROVIDER`…) está em `fake`. Em produção o
  app não sobe assim; em homologação, é esperado.
- **Localização "Não declarado na configuração da aplicação":** correto. O país do servidor e
  do backup não é uma variável do app; informe-o no contrato (DPA) com a imobiliária.
- **Nada de dado pessoal sai no dossiê.** Se aparecer telefone, nome, e-mail, endereço de
  imóvel ou link de feed, é defeito: abra incidente e não envie o documento.
- **Antes de usar com clientes:** a nota de papéis e os textos fixos (em
  `app/domain/lgpd_dossier.py`) devem ser revisados pelo jurídico, junto com o DPA (pendência
  humana da SPEC, seção 13, item 5).

## Google Agenda dos corretores (agenda de visitas, D089)

Item humano, uma vez por instalação. Sem ele, a tela "Agenda de visitas" mostra o Google Agenda
como indisponível e vale só a agenda interna (nada quebra).

1. **Projeto e API:** no Google Cloud, use o mesmo projeto da conta de serviço (ou crie um) e
   ative a **Google Calendar API**.
2. **Tela de consentimento OAuth:** tipo **Externo**; nome "Assistente Certo", e-mail de suporte,
   domínio autorizado (o de `PUBLIC_BASE_URL`), links da política de privacidade
   (`<PUBLIC_BASE_URL>/privacidade`) e dos termos. Escopos: só
   `https://www.googleapis.com/auth/calendar.freebusy` e
   `https://www.googleapis.com/auth/calendar.events`.
3. **Cliente OAuth:** "ID do cliente OAuth" do tipo **Aplicativo da Web**, com a URI de
   redirecionamento exata `<PUBLIC_BASE_URL>/painel/agenda/google/retorno` (com `https`, sem
   barra no fim). Copie o ID e o segredo para `GOOGLE_OAUTH_CLIENT_ID` e
   `GOOGLE_OAUTH_CLIENT_SECRET` no `.env` e rode `make up`.
4. **Publicação e verificação:** em "Teste", só os e-mails cadastrados como testadores (até 100)
   conectam, e o Google pede reconexão a cada 7 dias. Para uso real, publique o app; os escopos
   do Calendar são **sensíveis** e o Google exige a verificação do app (vídeo da tela de
   conexão, política de privacidade publicada, justificativa dos escopos) antes de liberar acima
   de 100 usuários e tirar o aviso de "app não verificado".
5. **Conferir:** um corretor entra no painel, abre "Agenda de visitas" → "Conectar Google
   Agenda", autoriza as duas permissões e volta com "Conectado". Log `agenda_externa_conectada`,
   trilha `calendar_connected`.

**No dia a dia:**
- "Token expirado" no painel: o Google recusou a credencial (senha trocada, acesso retirado em
  myaccount.google.com/permissions ou app em "Teste" há mais de 7 dias). O corretor clica em
  "Reconectar". Trilha `calendar_token_expired`.
- Google fora do ar ou lento (> 6 s): log `agenda_externa_falhou`; a oferta segue só com a
  agenda interna e a conexão continua "Conectado".
- **Revogação:** "Desconectar" (o corretor, a própria; o gestor, qualquer uma) apaga os tokens e
  revoga no Google. Corretor que sai da equipe: desconecte antes de desativar o acesso. Trocar o
  segredo do cliente no Google Cloud derruba todas as conexões (todos reconectam).
- O evento leva só imóvel, horário e o link da passagem; nenhum dado do cliente vai ao Google
  (a política de privacidade não muda).

## App móvel da equipe (D098)

API do app em `/api/v1/app/*` (contrato: `mobile/docs/contrato-api.md`). Só gestor e corretor
entram; operador usa o painel. Cada pessoa precisa ter o autenticador (TOTP) cadastrado no painel.

**Instalar ou atualizar no servidor:**

1. `deploy/gen-env.sh .env` acrescenta ao `.env` existente só o que falta: `APP_JWT_SECRET`
   (aleatório, obrigatório em produção: sem ele o app não sobe), `APP_JWT_ISSUER` e
   `PUSH_PROVIDER=fake`. Nada do que já está lá muda. Trocar o segredo derruba todos os access
   tokens (o app renova pelo refresh na hora).
2. Push: deixe `PUSH_PROVIDER=fake` até existir o projeto Firebase (abaixo, "Ligar o push").
3. `make migrate` aplica a 0024 (`app_session`, `app_device`, plantão, `client_id`, observação do
   bloqueio). Volta: `alembic downgrade 0023`.
4. Recarregue o Caddy para o SSE sair sem buffer (`flush_interval -1` em `/api/v1/app/stream`):
   `docker compose -f deploy/docker-compose.yml exec caddy caddy reload --config /etc/caddy/Caddyfile`.

**Pendências humanas:** contas Apple Developer e Google Play (publicar o app), projeto Firebase
(push) e aprovação na Meta dos modelos `retomada_atendimento` e `retomada_visita`
(`docs/whatsapp-templates.md`).

**Ligar o push (FCM), no dia em que o projeto Firebase existir (D099):**

1. Firebase → Configurações do projeto → Contas de serviço → "Gerar nova chave privada". O papel
   precisa ser "Firebase Cloud Messaging API Admin" (o padrão do Admin SDK serve).
2. Copie o JSON para o servidor, **fora do Git**, com dono e permissão do usuário do contêiner:
   ```bash
   install -m 0400 -o 10001 -g 10001 ~/Downloads/<projeto>-firebase-adminsdk.json deploy/secrets/fcm.json
   ```
   A pasta `deploy/secrets/` é montada só leitura em `/run/secrets/push` no app, worker e
   scheduler; tudo nela, menos o README, é ignorado pelo Git.
3. No `.env`:
   ```
   PUSH_PROVIDER=fcm
   FCM_PROJECT_ID=<id do projeto no Firebase>
   FCM_CREDENTIALS_FILE=/run/secrets/push/fcm.json
   ```
4. `make up` (recria app, worker e scheduler). Com `fcm` e arquivo ausente, ilegível ou
   inválido, **o processo não sobe** e o log diz o motivo (`credencial_fcm_invalida`): volte a
   `PUSH_PROVIDER=fake` para subir sem push enquanto corrige.
5. `make check-piloto`: a linha `push` precisa sair `OK FCM do projeto <id>, conta de serviço
   legível`.
6. Teste: entre no app com um build `PUSH_FCM=true` (`mobile/docs/push-notificacoes.md`), aceite
   as notificações, deixe o app em segundo plano e gere uma passagem (cliente de teste fora da
   equipe pedindo corretor). O log do worker mostra o envio; nada de nome, telefone ou texto.
7. Volta: `PUSH_PROVIDER=fake` e `make up`. Os aparelhos registrados ficam (cifrados); nada se
   perde.

**Quem recebe push:** `passagem.criada` vai à equipe no plantão (`online`; a pausa corta só
este aviso); `mensagem.nova` do cliente vai a quem assumiu a conversa (mesmo em pausa) e aos
gestores no plantão; visita confirmada vai ao corretor dono (mesmo em pausa) e aos gestores no
plantão, menos quem confirmou. Erro passageiro do Firebase (rede, 429, 5xx) não desfaz nada:
fica no log `push_nao_entregue` e o próximo evento tenta de novo. Token recusado
(`UNREGISTERED` e afins) apaga o aparelho na hora (`aparelhos_descartados`).

**No dia a dia:**
- Celular perdido ou pessoa saindo: o gestor encerra as sessões no app (Equipe → Encerrar
  sessões) ou remove a pessoa. Vale na hora, inclusive no tempo real. Trilha
  `app_sessions_revoked`.
- "Sessão encerrada por segurança" sem ninguém ter pedido: um refresh antigo foi reapresentado
  (`REFRESH_REUSED`) e a família foi revogada. A pessoa entra de novo; se repetir, troque a senha.
- Push não chega: confira `make check-piloto` (linha `push`), se o build do app é `PUSH_FCM=true`
  com o arquivo do Firebase, se a pessoa aceitou as notificações, o plantão (`pausa` não recebe
  passagem nova), se o aparelho está registrado (`app_device`) e o log `push_nao_entregue` /
  `aparelhos_descartados`.
- Logs: `app_login`, `app_stream_aberto`, `evento_app_nao_publicado`, `push_falhou`. Nenhum leva
  nome, telefone ou texto de mensagem.

## Lembrete das 9h e relatório semanal

- O scheduler manda o template `lembrete_datas` uma vez por dia (9h-18h) ao gestor que aceitou em "Meus
  avisos". Respostas: `OK` confirma as datas; `CASA12 28/12-02/01` bloqueia (a noite da saída fica livre).
- Toda segunda (8h-18h) gera o relatório da semana anterior, guarda em `weekly_report` e envia por e-mail
  aos gestores. Logs: `tarefa_agendada_concluida job=lembrete_9h` / `job=relatorio_semanal`.
- A qualidade do número na Meta é consultada a cada hora (`job=qualidade_numero`) e aparece em `/operador`.

## Direitos do titular (LGPD)

- Hóspede que escreve **PARAR** recebe uma confirmação e deixa de receber qualquer mensagem automática
  (inclusive o aviso de espera da passagem). **VOLTAR** reativa.
- Pedido de acesso ou exclusão: gestor em **Painel → Titulares**, pelo telefone: exportar (JSON) ou
  apagar (digitando APAGAR). Apagar remove conversas, mensagens, transcrições e passagens, e tira o
  telefone das confirmações enviadas a corretores. O `audit_log` fica, sem telefone nem texto do hóspede.
- **Retenção automática (D048):** todo dia às 4h, hóspede sem mensagem há mais de `RETENTION_DAYS`
  (180) e sem passagem aberta perde nome e telefone nas conversas; a trilha registra
  "Retenção aplicada" com as contagens. Log: `retencao_aplicada`. Quem pediu PARAR mantém só o
  telefone, para o pedido continuar valendo.
- Aviso de privacidade público: `https://<domínio>/privacidade/<slug>` (a versão vai na 1ª resposta).
  **Texto-base em `app/domain/privacy.py` precisa de revisão jurídica** antes do lançamento.

## Rastreio: comprovar a um cliente o que aconteceu

Operador → **Rastreio** (`/operador/rastreio`):

1. **Escolha a imobiliária, o período e o motivo da consulta.** Sem motivo, nada é listado; o
   motivo vai para a trilha e o gestor da imobiliária o vê. Para uma conversa específica, digite o telefone do
   hóspede, com ou sem o 55 e com ou sem o 9. O telefone vai no corpo do formulário, nunca na
   URL: um link com `?telefone=` é ignorado (a URL fica no log de acesso). O Caddy também apaga
   `telefone`/`phone` da URL e encurta o IP nos próprios logs.
2. **Confira o selo "cadeia íntegra".** O banco recalcula o hash de todos os eventos daquela
   imobiliária na hora. Se aparecer **"cadeia QUEBRADA"**, trate como incidente de segurança
   (seção abaixo): não apague nada.
3. **Abra "ver conversa".** Aparece cada mensagem com hora, quem enviou e o status da Meta
   (enviada, entregue, lida ou **NÃO ENTREGUE** com o código). Os códigos mais comuns:

   | Código | O que é |
   |---|---|
   | 130497 | Conta bloqueada para enviar ao país do destinatário. Peça a verificação da empresa e abra chamado na Meta. |
   | 131047 | Passou a janela de 24 h: só por template aprovado. |
   | 131026 | Destinatário não alcançável (sem WhatsApp ou bloqueou o número). |
   | 190 | Token inválido ou vencido: gere outro e rode `scripts/numero-teste-meta.sh` ou reconecte em Configurações. |

4. **"Exportar CSV"** gera o arquivo com o hash de cada evento. Ele serve de prova: qualquer
   alteração no banco quebraria a cadeia.

Toda consulta e exportação fica registrada na própria trilha, com quem consultou e quando.

## Canais de atendimento: WhatsApp, Telegram e chat do site

Painel → **Canais** (gestor ou suporte dentro da conta). Cada imobiliária liga/desliga os canais
de forma independente; catálogo, regras, perfil e corretores são os mesmos em todos.

**Telegram (teste no celular e demonstração presencial):**

1. No Telegram, fale com o **@BotFather** → `/newbot` → copie o token (`123456789:ABC…`).
2. Painel → Canais → Telegram: marque **Ativar**, cole o token, salve. O token é cifrado e não
   volta à tela.
3. (Opcional, piloto) Em **Chat IDs autorizados**, ponha os chats da equipe separados por
   vírgula: só eles recebem resposta. Vazio = qualquer cliente.
4. **Testar conexão e registrar webhook**: confere o token (`getMe`), registra
   `https://<PUBLIC_BASE_URL>/webhooks/telegram/<id do canal>` com segredo no cabeçalho
   (`setWebhook`) e mostra o link `https://t.me/<bot>` para abrir no celular.

Precisa de `PUBLIC_BASE_URL` em HTTPS e acessível pela internet (o Caddy já atende
`/webhooks/*`). Um bot só pode estar ligado a uma imobiliária. **Desconectar bot** remove o
webhook, o token e a rota. O hóspede do Telegram aparece nas passagens como
`Telegram <chat id>`; para os direitos do titular, busque por `telegram:<chat id>`.

O corretor recebe o aviso da passagem pelo WhatsApp (se a imobiliária tiver número) e fala com o
cliente pelo contato de retorno que ele deixou na passagem (D083, abaixo).

**WhatsApp:** com número conectado, o card mostra o número e o liga/desliga. Desligado, as
mensagens continuam gravadas, mas o assistente não responde por esse canal. Sem número: "usando
Simulador / Telegram".

**Chat do site (D082):**

1. Painel → Canais → **Chat no site**: em **Sites autorizados**, um endereço por linha, com
   https (ex.: `https://www.suaimobiliaria.com.br` e `https://suaimobiliaria.com.br`, se o site
   abre dos dois jeitos). Marque **O assistente responde pelo chat do site** e salve.
2. Copie o código que aparece e cole no site, antes de `</body>`:
   `<script src="https://<PUBLIC_BASE_URL>/static/webchat.js" data-canal="wc_…" defer></script>`.
3. Abra o site: o botão **Converse com a gente** fica no canto inferior direito. Em qualquer
   outro endereço o chat não responde (403).

**Trocar chave…** invalida o código colado na hora (use se a chave for copiada para um site que
não é da imobiliária); depois, cole o código novo. Desligar o canal faz o widget mostrar "O chat
está indisponível" e nada é gravado. O visitante aparece nas passagens como
`Chat do site (site:<código>)`; para os direitos do titular, busque por `site:<código>`.

Proxy na frente do app (Caddy do compose ou o nginx da VPS): precisa repassar `/api/webchat/*`
e `/static/*` para o app e mandar o IP real em `X-Forwarded-For` (os limites por visitante usam
esse IP). Limites: `WEBCHAT_SESSIONS_PER_IP_PER_HOUR` (20), `WEBCHAT_MESSAGES_PER_IP_PER_MINUTE`
(30); validade da sessão: `WEBCHAT_SESSION_TTL_DAYS` (30).

**Retorno do corretor no site e no Telegram (D083):** na passagem, o assistente pede um WhatsApp
ou telefone só para o retorno. O número aparece no cartão da passagem ("retorno: +55…"), no aviso
ao corretor e, depois de assumir, no botão "Abrir conversa no WhatsApp". Se o cliente não quiser
informar, a passagem fica no painel sem contato.

### Guardrail de entrada pt-BR no chat do site (v1.0.3)

Cada mensagem do visitante no **chat da Ficha Web** passa pela MESMA guarda de entrada dos demais
canais (`app/services/guardrails_entrada.py`), invocada pelo motor (`app/workers/engine.py`) com o
canal do turno: os modos `off` (padrão), `shadow` e `enforce` vêm de `PTBR_NORMALIZATION_MODE`,
com piloto por imobiliária em `PTBR_NORMALIZATION_ENFORCE_TENANTS`. No turno web a telemetria sai
com `channel="web"` e o `trace_id` liga o evento à linha do livro de decisões daquela conversa.

- **Rollout sugerido (ficha web):** subir `PTBR_NORMALIZATION_MODE=shadow` na VPS e acompanhar os
  eventos `normalizacao_entrada` (`shadow_diverged`, `mutations_detected`, `btv_weight`) e a trilha
  `injecao_descartada`; estável e sem divergências relevantes, promover as imobiliárias para
  `enforce` na lista piloto. Kill switch (< 1 min): `PTBR_NORMALIZATION_MODE=off` e reinício do
  `worker`.
- **Zero-PII:** nem o texto do hóspede nem dado pessoal entram nos logs ou na trilha; só
  vocabulário fechado (motivos, contagens). Verificação:
  `tests/unit/test_ficha_chat_guard_web.py` (off/shadow/enforce/guard_fail + Zero-PII) e
  `tests/unit/test_guardrails_entrada.py`.
- **Latência:** o portão rígido p99 < 5 ms roda no runner dedicado do CI
  (`.github/workflows/regressao-adversaria.yml`); fora do CI vale o teto folgado anti-colapso
  descrito em `tests/unit/test_normalizacao_ptbr.py` (depende do hardware da máquina).

## Auditoria de isolamento entre imobiliárias

```
make check-isolation
```

Roda `scripts/check_isolation.sql` com o papel da aplicação (`rentaldesk_app`, sem BYPASSRLS):
sem contexto, toda tabela com `tenant_id` precisa devolver 0 linhas; depois, para cada
imobiliária, abre transação com o contexto dela (`set_config('app.current_tenant_id', …, true)`,
o mesmo que `SET LOCAL`) e confere que nada de outra aparece, mostrando perfil, imóveis
aprovados, conversas, mensagens, passagens e canais. Qualquer vazamento sai com `FALHA` e código
1. Contra outro banco: `CHECK_DATABASE_URL=postgresql://rentaldesk_app:...@host/db bash
scripts/check_isolation.sh`.

## Perfil da imobiliária (endereço, horário, telefone, CRECI, região)

Painel → **Configurações → Perfil da imobiliária**, ou no servidor (só muda o que for informado;
`""` apaga o campo; repetir não muda nada):

```
docker compose --project-directory . -f deploy/docker-compose.yml --env-file .env \
  exec -T app python -m app.cli set-institutional-profile --slug <slug> \
  --office-address "Rua X, 10 - Centro, Cidade - UF" \
  --business-hours "Segunda a sábado, das 9h às 18h" --service-region "Bairros/cidades"
```

O assistente responde "onde fica?", "que horas abre?", "qual o CRECI?" com estes textos, sem
chamar o corretor. Use só dados confirmados pela imobiliária.

## Modalidades: temporada, locação anual e venda

Painel → **Configurações → O que a imobiliária atende** (gestor ou suporte), ou no servidor:

```
docker compose --project-directory . -f deploy/docker-compose.yml --env-file .env \
  exec -T app python -m app.cli set-modalities --slug <slug> --modalities locacao_anual,venda
```

Cada imóvel precisa da coluna `modalidades` na planilha (vazio = temporada) e do preço da
modalidade: `valor_venda` para venda, `aluguel_mensal` para locação anual (condomínio e IPTU por
mês são opcionais). Gere o modelo atualizado em Painel → Planilha ou com `make template`.

### Catálogo de demonstração só de temporada → venda/locação anual

Só em imobiliária de demonstração (`is_demo`); os valores são estimados a partir das diárias:

```
docker compose --project-directory . -f deploy/docker-compose.yml --env-file .env \
  exec -T app python -m app.cli convert-demo-listings --slug <slug> --dry-run
```

Sem `--dry-run`, grava uma versão nova da planilha (aparece em Painel → Planilha como aprovada).
`--mode sale` ou `--mode annual` põem todos os imóveis numa modalidade só. Rodar de novo não muda
nada. Para voltar ao catálogo anterior, reenvie a planilha antiga em Painel → Planilha ou restaure
o backup feito antes (`make backup` primeiro, sempre).

## Demonstração ao Vivo (atendimento WhatsApp simulado)

Operador → **Demonstração ao Vivo** (`/operador/simulador`):

1. Escolha a imobiliária de demonstração (ex.: Demo Rodrigues) e o motivo ("Demonstração comercial");
   o acesso fica na trilha da imobiliária. Só aparecem imobiliárias `is_demo`, com número de teste ou
   sem número conectado.
2. À esquerda, o "WhatsApp" do cliente; à direita, o que o assistente anotou (pedido, decisão,
   linha do tempo, imóveis consultados, passagens). Use os cenários prontos abaixo do celular.
3. Clientes de teste: `+55 00 99999-0001` a `-0003` (DDD 00 não existe). As respostas ficam
   gravadas como "simulada" e **nunca** vão para a Meta; passagens não avisam corretor no WhatsApp.
4. "Resetar conversa" apaga só a conversa daquele cliente de teste (catálogo, tarifas e número ficam).

Se o celular fica em "digitando…" por mais de 90 s, a tela avisa: confira `make logs` (worker e
Ollama). Para a imobiliária responder, ela precisa estar **atendendo** (não em sombra ou pausada).

## Comandos do dia a dia

| Comando | O que faz |
|---|---|
| `make ps` | Estado dos serviços |
| `make logs` | Logs ao vivo (JSON, sem dados pessoais). O log de acesso do Caddy fica em arquivo, 30 dias: `docker compose ... exec caddy tail -f /data/logs/acesso.log` |
| `make up` | Sobe ou atualiza tudo |
| `make down` | Para tudo (dados preservados nos volumes) |
| `make migrate` | Aplica migrações |
| `make backup` | Backup cifrado imediato (fica no volume `backups`) |
| `make pre-push` | Checagem rápida antes do push (ruff, mypy, shellcheck e drift de mapa/atlas) |

**Caddy opcional na stack padrão:** o serviço `caddy` só sobe com perfil — `UP_PROFILES=caddy make up` (ou `docker compose ... --profile caddy up -d`). Em instalações standalone é assim que o HTTPS público entra; na infra BTV (VPS com o gateway `btv-nginx-prod` nas portas 80/443) o `make up` padrão permanece sem ele, sem conflito.

## Passagens ao corretor

- Templates obrigatórios na conta do WhatsApp: `docs/whatsapp-templates.md`.
- Corretor e gestor só recebem aviso com WhatsApp cadastrado e consentimento registrado.
- O `scheduler` escalona a cada minuto (log `tarefa_agendada_concluida job=escalonamento`); se ele parar,
  passagens não giram nem alertam. Ele precisa de `DATABASE_OPS_URL` (montada pelo compose).
- Logs úteis: `passagem_assumida`, `passagem_sem_corretor_de_plantao`, `aviso_passagem_falhou`,
  `alerta_operador_falhou`, `passagem_na_fila_fora_do_horario`.

## Chat embutido nas Passagens (D100)

- Em **Passagens**, a fila fica à esquerda e a conversa aberta à direita (no celular, uma de
  cada vez). Gestor e corretor leem o histórico e respondem pelo navegador com as mesmas regras
  do app:
  - assumir antes de responder;
  - corretor só nas conversas dele;
  - fora das 24 h do WhatsApp, só modelo aprovado;
  - PARAR bloqueia o envio;
  - implantação e sombra não enviam ao cliente;
  - suspensa e arquivada ficam só para consulta.
- Tempo real: `GET /painel/stream` (SSE, sessão por cookie). No Caddy, a rota precisa de
  `flush_interval -1` e de ficar fora da compressão, como `/api/v1/app/stream`. O
  `make check-piloto` confere as duas rotas no Caddyfile que está rodando.
- **Implantar numa instalação que já existe** (sem migração nova nem variável nova):
  1. `git pull` na `main`;
  2. `make up`, que reconstrói a imagem e sobe com `--wait`;
  3. recarregue o Caddy para valer o Caddyfile novo, sem derrubar conexões:
     `docker compose --project-directory . -f deploy/docker-compose.yml --env-file .env exec caddy caddy reload --config /etc/caddy/Caddyfile`;
  4. `make check-piloto`: as linhas "Caddy SSE" das duas rotas e "Caddy compressão" devem sair
     OK.
- Sintoma "a conversa não atualiza sozinha", com o selo "Reconectando…" parado:
  - confira o `handle /painel/stream` no Caddyfile e rode o reload do passo 3;
  - logs úteis: `painel_stream_aberto` (app) e `evento_app_nao_publicado` (Redis fora).
  - Sem tempo real, a tela continua funcionando: recarregar a página traz tudo.
- Trilha do que a equipe enviou pelo painel: `panel_message_sent`, `panel_template_sent`,
  `panel_property_card_sent` e `handoff_reassigned` (`via=panel`).

## Imagens no chat e endereço do imóvel (D101)

- A equipe envia **foto** ao cliente pela conversa no app ("Anexar") e no painel ("Anexar
  imagem"): JPEG, PNG ou WebP até 5 MB, com legenda opcional. O servidor confere o tipo pelos
  primeiros bytes, **remove localização e dados da câmera** e só então grava e envia. Valem as
  mesmas regras do texto: assumir antes, janela de 24 h, PARAR, implantação/sombra não enviam,
  suspensa/arquivada só leem.
- **Variáveis:**
  - `MEDIA_STORAGE_DIR`: pasta das imagens. Na VPS o compose já fixa
    `/var/lib/rentaldesk/media` no volume `media`; não precisa ir para o `.env`.
  - `MEDIA_RETENTION_DAYS` (padrão 90): depois disso o job `expurgo_midias` (de hora em hora,
    no scheduler) apaga o arquivo; a conversa mostra "Imagem removida pela política de
    retenção" e a trilha (`audit_log`) fica. Log: `midias_expurgadas` com a contagem.
- **Implantar numa instalação que já existe** (migração 0025, volume novo):
  1. `git pull` na `main`;
  2. se quiser outro prazo, `MEDIA_RETENTION_DAYS=<dias>` no `.env` (de 1 a 3650);
  3. `make migrate` (constrói a imagem nova e aplica a 0025: tabela `conversation_media` com
     FORCE RLS e as colunas `endereco`/`cep` do imóvel);
  4. `make up` (sobe a versão nova e cria o volume `media`);
  5. confira: `make ps` (todos `healthy`) e, no painel, anexe uma foto numa conversa de teste.
- **Voltar a migração** (raro; a versão anterior funciona com a 0025 aplicada): o banco volta
  limpo, mas **os arquivos do volume ficam**. Antes, esvazie o volume e depois desça:
  `docker compose --project-directory . -f deploy/docker-compose.yml --env-file .env run --rm --entrypoint sh app -c 'rm -rf /var/lib/rentaldesk/media/*'`
  e `docker compose --project-directory . -f deploy/docker-compose.yml --env-file .env --profile tools run --rm migrate alembic downgrade 0024`.
- **Backup:** `make backup` cobre o banco, não o volume `media` (as imagens são temporárias).
  Depois de restaurar um backup antigo, imagens sem arquivo aparecem como "não foi possível
  abrir" e o expurgo as marca no vencimento.
- **Saneamento único (v1.0.3):** título e bairro exibidos ao cliente — página pública, cards,
  cotações, briefs e alternativas de bairro nas respostas do assistente — consomem TODOS a mesma
  função (`app/domain/privacidade.py`). Nomes com forma de código interno (“Módulo NN”), logradouro
  ou sufixos de planilha (“- SP”, cidade+UF repetida) não vazam para o visitante; restam saídas
  genéricas. Testes: `tests/unit/domain/test_d101_chat_web.py`.

- **Endereço do imóvel:** colunas opcionais `endereco` e `cep` na aba Imóveis da planilha
  (planilhas antigas continuam valendo, sem nova aprovação). O endereço aparece só para a
  equipe, na agenda do painel e do app, e entra no link "Abrir no mapa". Fichas e respostas ao
  cliente mostram só o bairro. CEP inválido aparece como erro na célula.
- Trilha: `app_image_sent`, `panel_image_sent` (com `media_id` e `sha256`, sem telefone ou
  nome), `media_purged` e `subject_erased` com o número de imagens apagadas.
- **Imagem do cliente (D102):** a foto que chega pelo WhatsApp ou pelo Telegram é baixada
  pelo **worker**, limpa e guardada no mesmo volume `media`, com o mesmo prazo. Não há
  variável nova nem migração: basta `git pull` + `make up`. Por isso o volume `media` precisa
  estar montado também no `worker`; o compose já monta.
  - Logs: `imagem_recebida_guardada` (com o tamanho), `imagem_recebida_descartada` (com o
    motivo) e `imagem_recebida_falhou` (status do canal). Nenhum deles leva telefone, legenda
    ou id da mídia.
  - Trilha: `inbound_image_received` e `inbound_image_not_received`. Motivos:
    `media_unsupported_type`, `media_too_large`, `download_failed`, `channel_missing`,
    `storage_failed`, `tenant_inactive`.
  - Muitas `download_failed` seguidas: confira o token da Meta (Painel → Canais) ou o bot do
    Telegram. Imobiliária suspensa não baixa nada, de propósito.

## Divulgação do imóvel, Tela-Ponte e fila de propostas (D129)

- **O que é:** link curto público `/i/{slug}/{ref}` (Open Graph por imóvel, `noindex`, sem
  cookie), redirect fechado `/i/{slug}/{ref}/go/whatsapp|site`, **Painel → Divulgar imóveis**
  (posts, chamada de portal, placa e ficha A4 com QR) e **Painel → Propostas e lances** (fila do
  corretor com "Marcar como retornado").
- **Implantar numa instalação que já existe** (migrações 0029 e 0030):
  1. `make backup` (sempre antes de migrar) e `git pull` na `main`;
  2. se quiser outro limite da Tela-Ponte, `SHARE_RATE_PER_MINUTE=<n>` no `.env` (padrão 60 por
     minuto por IP; o IP fica só como hash no Redis);
  3. `make migrate` (aplica a 0029: tabela `share_counter` com FORCE RLS e o gatilho que torna o
     `slug` da imobiliária imutável; e a 0030: tabela `proposal` com FORCE RLS);
  4. `make up` e confira: `make ps` (todos `healthy`); abra `/i/<slug>/<código>` de um imóvel
     aprovado (ficha leve, sem login) e um código inexistente (404).
- **Voltar a migração** (raro): `docker compose --project-directory . -f deploy/docker-compose.yml --env-file .env --profile tools run --rm migrate alembic downgrade 0028`.
  Apaga a fila de propostas e os contadores de divulgação; volte também para a versão anterior
  do código.
- **Retenção:** o trecho da proposta é mascarado na gravação e anonimizado junto com a conversa
  (D097); o contato do cliente não é copiado para a fila (é lido da conversa, sob RLS).

## Situação da imobiliária e modo sombra

Implantação → **modo sombra** → atendendo, em **Painel → Situação** (gestor ou operador como suporte).
No modo sombra o assistente lê as conversas reais e só registra o que responderia; a equipe segue
atendendo pelo app e nenhuma passagem real é criada. Confira as respostas por 2 dias: preço, data ou
casa errada é problema na planilha ou no calendário. Ativar antes de 2 dias exige confirmação. Cada
mudança fica no `audit_log` (`status_changed`).

## Fila

- Trabalhos que falharam 3 vezes vão para o stream `rd:jobs:dead` no Redis
  (`docker compose ... exec redis redis-cli XRANGE rd:jobs:dead - +`).
- Logs úteis: `webhook_processado`, `lote_processado`, `lote_sem_resposta`, `limite_anti_abuso_atingido`,
  `transcricao_falhou`, `trabalho_falhou`.

## Capacidade

- O worker atende `WORKER_CONCURRENCY` conversas ao mesmo tempo (padrão 40), porque quase todo o
  tempo é espera pela IA. Medido em `docs/carga.md`: 200 conversas em 10 imobiliárias com p95 de
  10,8 s com IA rápida. Com modelo mais lento, use 64. Para dobrar, suba outra réplica do worker.
- O Postgres sobe com `max_connections=200`.

## Saúde

Rotina de governança (monitor externo, custódia de chaves, dois relógios de retenção, Game Day
e matriz de gatilhos para as próximas fases): [governanca-operacional.md](governanca-operacional.md).

- `https://<domínio>/health` → `{"status":"ok", "checks": {"postgres":"ok","redis":"ok"}}`.
  Status 503 indica qual dependência falhou; o motivo está em `make logs` (evento `health_check_falhou`).
- `worker` e `scheduler` gravam heartbeat no Redis a cada 10 s; o Docker marca o contêiner como
  `unhealthy` se o heartbeat sumir.
- **Cockpit** (Operador → Cockpit, `/operador/saude`, e `/operador/saude.json`): Postgres e
  Redis com latência, versão (`APP_GIT_SHA`), semáforo por imobiliária e **consumo em 30 dias**
  (só do livro de decisões, D124): turnos reais e de test-drive, elevados, fallback/recusa,
  passagem ao corretor, P95 e tokens por modelo.
  - Fallback/recusa em 5 %+ dos turnos reais deixa a imobiliária amarela; 10 %+, vermelha.
    Com menos de 20 turnos reais aparece "amostra insuficiente" e não pesa no semáforo.
  - Vermelho por fallback: veja `make logs` (`llm_indisponivel`, `llm_erro_api`, `llm_fallback_de_recusa`), o
    catálogo aprovado e o provedor de IA antes de mexer em qualquer coisa.
  - Consumo zerado com tráfego real: confira `DECISION_LEDGER_ENABLED=true` no `.env` e procure
    `decision_ledger_falhou` em `make logs` (a gravação é fail-open: a resposta segue).

## Alertas

O scheduler confere tudo a cada 5 min e manda **um e-mail aos operadores** com os alertas novos (o
mesmo alerta não se repete por 12 h). Também aparecem em `/operador` e no log `alerta_operacional`.
Configure ainda um **monitor externo** (ex.: UptimeRobot) chamando `https://<domínio>/health` a cada
minuto: ele avisa se a VPS inteira cair, coisa que o próprio sistema não consegue avisar.

| Alerta | O que fazer |
|---|---|
| Tarefas acumuladas na fila (≥ 100; erro com ≥ 500) | `make ps`: o worker está `healthy`? `make logs` (`trabalho_falhou`, `worker_dependencia_indisponivel`). Limite da conta de IA? Se for volume, suba `WORKER_CONCURRENCY` ou outra réplica. |
| Tarefa(s) na fila de falhas | Ver o motivo nos logs (`trabalho_falhou` com `conversation_id`); a conversa precisa de um corretor. |
| Mensagem sem processar há mais de 10 min | O scheduler reagenda sozinho a cada minuto (`mensagens_paradas_reagendadas`); se persistir, o worker está parado. |
| Disco ≥ 80% (erro com ≥ 90%) | `docker system prune` (imagens antigas), `du -sh` no volume de backups; aumente o disco. |
| Nenhum backup nas últimas 26 h | `make logs` do serviço `backup` (`backup_falhou`); rode `make backup`. |
| Backup sem cópia externa | Configure `BACKUP_S3_*` no `.env` e rode `make up` (ou veja `backup_envio_externo_falhou`). |
| Respostas em contingência (IA fora) | Status do provedor de IA; chave e saldo; o hóspede recebe resposta fixa e passagem. |
| Frases recusadas pelo validador | Normal em pequeno número; muitas seguidas indicam mudança de modelo ou de prompt: rode `make golden-live`. |
| Sem planilha aprovada / datas vencidas | Avise o gestor (painel ou lembrete das 9h). |
| Passagem aguardando há mais de 15 min | O gestor já recebeu o alerta; confirme que há corretor com aviso aceito. |
| Nenhuma mensagem em 48 h | Webhook desligado no parceiro? Número desconectado? Teste mandando uma mensagem. |
| Qualidade do número amarela/vermelha | Muitos bloqueios ou denúncias de hóspedes; revise os templates e a frequência de mensagens ativas. |

## Backup e restauração

- Todo dia às `BACKUP_HOUR` (03h) o serviço `backup` gera um dump **cifrado** (gpg AES-256 com
  `BACKUP_PASSPHRASE`), guarda 30 dias no volume `backups` e, com `BACKUP_S3_*` preenchido, envia uma
  cópia para o armazenamento externo (S3 compatível), que também guarda 30 dias. `make backup` faz um
  agora.
- **Dump oficial sob FORCE RLS:** o dump sai pela rota do contêiner de backup (`make backup`, que
  dispara `backup-now`), e não por `pg_dump` direto pelo papel dono — só o caminho oficial cifra,
  cumpre a retenção, envia a cópia externa e mantém o livro de eliminações junto do arquivo esperado
  pela restauração.
- **Exercício de restauração (trimestral, e antes de cada temporada):** `make restore-drill` restaura o
  último backup num banco à parte, confere as tabelas e a corrente do `audit_log` de cada imobiliária,
  mostra o tempo e apaga. Anote o tempo no registro de exercícios. `make restore-drill FILE=remote`
  testa a cópia externa.
- **Restauração isolada com RPO/RTO (D121, Game Day trimestral):** `make test-restore` (ou
  `FILE=remote`, ou `FILE=/caminho/no/host.dump.gpg`) sobe um Postgres **descartável** numa rede
  Docker interna, restaura com o mesmo `restore-backup` da VPS, confere `alembic current` = head,
  as tabelas essenciais e `verify-audit-chain`, imprime o RPO e o RTO observados e destrói tudo
  ao sair (também quando falha). Não toca o banco em uso; o volume `backups` entra só leitura.
  O RPO vem do carimbo no nome do arquivo, que está na hora de `America/Sao_Paulo` (o `TZ` do
  serviço `backup`). Se esse `TZ` mudar no compose, rode com `BACKUP_TZ=<fuso>`.
- **Corrente de auditoria fora do banco (D121):**
  `docker compose ... exec -T scheduler python -m app.cli verify-audit-chain [--tenant-id UUID] [--json]`
  recalcula cada hash com o algoritmo da migração 0001 e sai com 1 se algum elo estiver
  quebrado (`tenant_id`, `seq`, motivo e papel `gestor`/`operador`/`sistema`; sem payload).
- **Restaurar de verdade** (RTO ≤ 4 h, RPO ≤ 24 h):
  1. `make restore FILE=latest CONFIRM=sim` (ou `FILE=remote`, ou o caminho de um arquivo em
     `/backups`). Isso para app, worker e scheduler, restaura num banco à parte, confere, troca pelo
     banco em uso (o antigo fica como `rentaldesk_antes_<data>`), aplica migrações, **reaplica o
     livro de eliminações** e sobe tudo. A saída mostra "Livro de eliminações reaplicado: N
     titular(es) apagado(s) de novo": quem pediu exclusão depois do backup volta a ser apagado.
  2. Confira `/health`, entre no painel e veja a última conversa.
  3. Mensagens recebidas entre o backup e a falha: a Meta reenvia o que não teve resposta 200; o
     resto se perde (RPO). Avise as imobiliárias.
  4. Depois de alguns dias, apague o banco antigo:
     `docker compose ... exec postgres dropdb -U postgres rentaldesk_antes_<data>`.
- **VPS perdida:** instale uma nova com o `install.sh`, copie o `.env` guardado no cofre (sem o
  `BACKUP_PASSPHRASE` original os backups não abrem), rode `make restore FILE=remote CONFIRM=sim` e
  aponte o domínio para a nova VPS. O livro de eliminações vem junto da cópia externa e é juntado
  ao local automaticamente; exclusões feitas depois do último backup se perdem com a VPS (RPO 24 h):
  peça às imobiliárias que repitam as do último dia.
- **Livro de eliminações (D049):** cada exclusão de titular grava uma linha (data, imobiliária,
  contato; nenhum telefone) no volume `erasures`, fora do banco. O backup copia o livro para
  `/backups/erasures.jsonl` e para a cópia externa. Não apague o volume `erasures`. Para reaplicar à
  mão: `docker compose ... run --rm scheduler python -m app.cli replay-erasures`.
- **Teste automatizado do backup** (`tests/system/test_backup_restore.py`): roda os scripts de
  verdade e cria bancos como **superusuário** do Postgres de teste. Pré-requisito:
  `TEST_DATABASE_ADMIN_URL` (padrão `postgresql://postgres:postgres@localhost:55432/postgres`),
  que já vale para `make test-deps-up` (Docker) e `make test-deps-local` (sem Docker; o script
  define essa senha de teste). Com outro Postgres de teste, exporte a URL do superusuário dele;
  sem ela o teste falha com `password authentication failed for user "postgres"` (não é
  defeito do backup).

## Falhas

| Falha | O que acontece | O que fazer |
|---|---|---|
| IA fora do ar | Respostas fixas (contingência) e passagem ao corretor; alerta "contingência". | Esperar o provedor; trocar `LLM_MODEL` se for um modelo só. |
| Redis fora | `/health` 503; o webhook grava a mensagem e responde erro, a Meta reenvia; o worker espera e tenta de novo sem cair. Quando o Redis volta, o scheduler reagenda as mensagens paradas em até 1 min. | `make ps`, `make logs redis`; `make up`. |
| Postgres fora | `/health` 503; webhook responde erro e a Meta reenvia (por até alguns dias). | `make logs postgres`; disco cheio? `make up`. Se corrompido: restauração. |
| WhatsApp (parceiro/Meta) fora | Respostas falham com `whatsapp_api_erro`; tentativas automáticas; depois vão para a fila de falhas. | Status do parceiro; após a volta, as conversas com falha precisam de corretor. |
| VPS inteira fora | O monitor externo avisa. | Provedor da VPS; se perdida, "VPS perdida" acima. |

## Incidente de segurança ou de dados pessoais

1. **Detectar e conter:** pause o assistente das imobiliárias afetadas (painel) ou `make down`; troque
   as credenciais expostas (`.env`, tokens do parceiro, chave da IA) e encerre sessões do painel
   (`make reset-totp` para quem for preciso).
2. **Avaliar:** o que vazou, de quem, desde quando (`audit_log`, logs de 30 dias).
3. **Avisar a imobiliária (controladora) em até 24 h**, por escrito, com o que se sabe; ela decide sobre
   avisar a ANPD e os titulares.
4. **Registrar** em `docs/incidentes/AAAA-MM-DD.md`: linha do tempo, causa, dados afetados, ações.

## Atualizar e voltar versão

1. `git fetch --tags && git checkout v<nova versão>`, ajuste `APP_VERSION=<nova versão>` no `.env`
   (mesma tag da imagem) e rode `make migrate` e `make up`. O `make up` grava o commit atual em
   `APP_GIT_SHA` no `.env` antes de subir; `/health` e o cockpit mostram então exatamente a
   versão e o commit que estão rodando.
2. Rollback: `git checkout v<versão anterior>`, volte `APP_VERSION` e rode `make up`. A imagem da
   versão anterior continua no Docker com a sua tag. As migrações são sempre compatíveis com a versão
   anterior (SPEC, seção 10), então não é preciso desfazê-las.

## Ambiente desta instalação (VPS srv1351082)

- `ENV=production`: esta instância serve ao uso real das imobiliárias. A homologação fica
  reservada para quando houver uma segunda VPS separada (documentado em `lancamento.md`).
- Convive, no mesmo host, com o projeto vizinho `assistente-certo-turismo-*` atrás da mesma
  borda (`btv-nginx-prod`); os bancos, redes Docker e volumes são separados.
- Política de release: imagens versionadas (`rental-desk-ai:<tag>`, ex.: `1.0.0`) via
  `IMAGE_TAG`; o rollback usa a imagem/tag anterior (ver “Atualizar e voltar versão”).

## Congelamento

De 20/12 a 02/01 e no Carnaval: só correções urgentes.
