# Análise do processo de atendimento: da primeira mensagem ao desfecho

Este documento descreve, em linguagem de processo, o caminho de uma conversa no Assistente Certo:
da primeira mensagem do hóspede no WhatsApp até o último estado em que ela pode ficar, inclusive a
conversa "esquecida" (o hóspede teve a informação e não escreveu mais). Ele é a base dos modelos
BPMN e DMN de `docs/processos/` (arquitetura em níveis, `CATALOGO.md`) e foi feito lendo o código, não só o SPEC: onde os dois diferem,
vale o que o código faz hoje, e a diferença está apontada.

Fontes: `docs/SPEC.md` (seções 3, 4 e 7), `app/api/webhook.py`, `app/workers/ingest.py`,
`queue.py`, `processor.py`, `engine.py`, `pipeline.py`, `responder.py`, `handoffs.py`,
`visits.py`, `takeover.py`, `retention.py`, `subject_rights.py` e `app/scheduler/app.py`.

---

## 1. Escopo e unidade do processo

- **Unidade:** uma **conversa** (`conversation`) entre um contato e uma imobiliária. Ela nasce na
  primeira mensagem do contato e recebe todas as seguintes. Cada mensagem (ou lote de mensagens
  seguidas) dispara uma **volta** do atendimento.
- **Canal modelado:** WhatsApp (Cloud API oficial, via parceiro ou Meta). Telegram e o chat do site
  seguem o mesmo caminho a partir da gravação da mensagem; as diferenças estão no item 7.
- **Fora do escopo do modelo:** implantação da imobiliária (planilha, aprovação, calendários),
  lembrete das 9h, relatório semanal e painel do operador. Eles alimentam o atendimento (catálogo
  aprovado, datas confirmadas), mas não fazem parte do caminho da mensagem.

## 2. Participantes

| Participante (pool) | Raia (lane) | O que faz no processo |
|---|---|---|
| **Hóspede** | — | Escreve ou manda áudio; lê as respostas; decide continuar, fechar, sumir ou pedir PARAR |
| **WhatsApp (Meta)** | — | Entrega as mensagens ao webhook e as respostas ao hóspede; devolve o status de entrega. Nos modelos não tem pool própria: aparece nos rótulos dos fluxos de mensagem |
| **Assistente Certo** | Recepção (webhook) | Confere a assinatura, grava a mensagem uma vez só, agenda o processamento |
| | Fila e processador (worker) | Debounce, portões de atendimento, transcrição de áudio |
| | Motor de resposta (worker) | Extração pela IA, decisão, busca, cálculo, texto por template, validador |
| | Envio e trilha (worker) | Envia pelo gateway, grava a mensagem de saída e o `audit_log` |
| | Tarefas agendadas (scheduler) | Escalonamento da passagem, vencimento do pré-agendamento, retenção |
| **Imobiliária** | Corretor de plantão | Recebe o aviso, assume, atende pelo app WhatsApp Business, confirma ou recusa visita |
| | Gestor | Recebe cópia e alertas, assume pelo painel, devolve a conversa ao assistente, marca o desfecho |

## 3. Eventos de início

| Evento | Tipo BPMN | De onde vem |
|---|---|---|
| Hóspede escreve pela primeira vez | Início de mensagem | Webhook da Meta (`POST /webhook`) |
| Hóspede escreve de novo | Mensagem intermediária (mesma conversa) | Webhook; a conversa aberta é reaproveitada |
| Corretor ou gestor escreve "1" ou "2" ao número da imobiliária | Mensagem | Webhook; tratado como comando de equipe, não como hóspede |
| Resposta dada pelo app WhatsApp Business (eco) | Mensagem | Webhook (coexistência); só silencia a conversa com `WHATSAPP_ECHO_MUTE=true` |
| Status de entrega (enviada, entregue, lida, falhou) | Mensagem | Webhook; atualiza a mensagem de saída na trilha |
| Relógio do escalonamento (a cada 60 s) | Timer | Scheduler |
| Relógio da retenção (diário, de madrugada) | Timer | Scheduler |

## 4. Desfechos possíveis de uma conversa

Uma conversa **não tem um "fim" registrado** no WhatsApp: o sistema nunca a fecha por inatividade
(o único fechamento é o `/reset` do Telegram, para testes). Os desfechos abaixo são, portanto,
**estados em que a conversa para**, e é assim que o modelo os trata.

| # | Desfecho | Como chega lá | Onde fica registrado |
|---|---|---|---|
| D1 | **Informada e esquecida** | Recebeu opções, valores ou resposta e não escreveu mais | Nada muda: conversa aberta, sem passagem; só a última mensagem marca o tempo |
| D2 | **Fora do que a imobiliária atende** | Assunto fora do imobiliário, cidade fora da região, modalidade não atendida: resposta fixa, sem corretor | Igual a D1, com a resposta fixa na trilha |
| D3 | **Passagem fechada: fechou** | Corretor assumiu, atendeu e o gestor (ou ele) marcou "fechou" | `handoff.outcome = won`, `status = closed` |
| D4 | **Passagem fechada: perdeu** | Idem, marcada "perdeu" | `handoff.outcome = lost`, `status = closed` |
| D5 | **Passagem pendente** | Assumida e sem desfecho, ou marcada "pendente" | `handoff.status = assumed` (segura o contato na retenção) |
| D6 | **Passagem sem ninguém** | Ninguém assumiu: girou entre os corretores, alertou o gestor e avisou o hóspede aos 60 min | `handoff.status = open`, alertas na trilha |
| D7 | **Saiu (PARAR)** | Hóspede escreveu PARAR | `contact.opted_out_at`; nada automático sai até ele escrever VOLTAR |
| D8 | **Sem resposta por portão** | Imobiliária pausada ou inativa, conversa com humano, anti-abuso, canal desligado | Mensagem gravada e marcada tratada, sem resposta |
| D9 | **Anonimizada pela retenção** | Mais de `RETENTION_DAYS` (padrão 180) sem atividade e sem passagem aberta | Nome e telefone saem; `contact.anonymized_at`; evento `retention_applied` |
| D10 | **Apagada a pedido do titular** | Gestor executa o direito de exclusão (RF21) | Contato, conversa e mensagens apagados; a trilha fica sem dado pessoal |

D1 e D2 são os desfechos mais comuns e os únicos que o produto **não mede**: o relatório conta
passagens e desfechos de passagem, mas não "atendidos sem passagem que pararam de responder".

## 5. Processo de ponta a ponta (AC-02, nível 1)

1. O hóspede manda a mensagem; a Meta entrega ao webhook.
2. **Recepção** (subprocesso 1): assinatura, gravação idempotente, eco ou status, anti-abuso e
   debounce. Sai um lote de mensagens agendado na fila.
3. **Portões** (subprocesso 2): o worker reserva o lote e decide se responde. Se não, o lote fica
   gravado sem resposta (D7, D8). Áudio vira texto aqui.
4. **Motor de resposta** (subprocesso 3): extração, decisão, busca e cálculo, texto e validação.
   Sai a resposta e, quando há gatilho, uma passagem.
5. **Envio e trilha** (subprocesso 4): envia (ou só registra, em modo sombra), grava saída e
   auditoria, abre a passagem.
6. Com passagem: **passagem ao corretor** (subprocesso 5) e, se o pedido é visita, **visita**
   (subprocesso 6). Depois, **atendimento humano e desfecho** (subprocesso 7).
7. Sem passagem: o assistente espera a próxima mensagem. Chegou → volta ao passo 2, mesma
   conversa. Não chegou → **conversa parada** (subprocesso 8): D1/D2 e, depois do prazo, D9.

## 6. Subprocessos: entradas, passos, decisões e saídas

### SP1 · Recepção da mensagem (webhook → fila)

- **Entradas:** corpo bruto do webhook; cabeçalho `X-Hub-Signature-256`; segredo do app.
- **Passos:** corpo acima do limite → 413 → valida a assinatura (inválida → 401, nada é gravado)
  → JSON inválido → 400 → separa o tipo de evento:
  - **status de entrega** → atualiza a mensagem de saída pelo `wamid` e grava na trilha (fim);
  - **eco do app WhatsApp Business** → grava; com `WHATSAPP_ECHO_MUTE=true`, silencia a conversa
    pelo tempo da imobiliária (30 min a 24 h) e marca a passagem aberta como assumida (fim);
  - **mensagem do contato** → encontra a imobiliária pelo número (número que não é de nenhuma
    imobiliária → ignorada, só log), cria ou atualiza o contato, reaproveita a conversa aberta
    (ou abre uma), grava a mensagem (repetida → ignora, RF01).
- **Cota da imobiliária (D066), primeiro:** estourou a janela de 60 s do tenant → a mensagem fica
  guardada, **não é agendada e ninguém recebe aviso** (proteção contra enxurrada, não contra um
  hóspede).
- **Limite por contato (RF20), depois:** mais de 15 mensagens por minuto → **um** aviso educado
  (na fila prioritária) e 10 min de silêncio; o que chegar nesse silêncio fica guardado, sem
  aviso nem resposta.
- **Debounce:** agenda o lote para 6 s depois da última mensagem (máximo 20 s desde a primeira);
  contato novo vai para a fila prioritária.
- **Saídas:** `message` de entrada gravada; lote agendado em `jobs:priority` ou `jobs:normal`;
  resposta 200 à Meta (erro interno → 500, a Meta reenvia).

### SP2 · Portões de atendimento (worker)

- **Entradas:** lote de mensagens não tratadas da conversa; imobiliária, contato e conversa.
- **Passos e decisões, nesta ordem:**
  1. reserva atômica do lote (outra entrega da fila não responde de novo, D057);
  2. **PARAR / VOLTAR**: PARAR confirma uma vez e liga o opt-out (D7); VOLTAR religa;
  3. **comando de equipe**: o número é de corretor ou gestor → "1" assume (e confirma visita),
     "2" recusa o horário, outro texto recebe a ajuda; vai ao SP5/SP6;
  4. **reset** (`/reset` no Telegram autorizado): fecha a conversa;
  5. portões de silêncio: imobiliária pausada, imobiliária fora de "atendendo" ou "sombra",
     contato com opt-out, conversa com humano (`muted_until` no futuro), anti-abuso, canal
     desligado → marca o lote tratado, **sem resposta** (D8);
  6. **áudio** → transcrição (falhou → segue com a marca de falha; o motor pede para escrever).
- **Saídas:** lote pronto para o motor (texto) ou lote tratado sem resposta, com o motivo no log.

### SP3 · Motor de resposta (uma volta)

- **Entradas:** últimas mensagens (sem nome e telefone, com máscara), `state_json`, catálogo
  aprovado e bloqueios, horário dos corretores, modalidades da imobiliária, passagem aberta.
- **Passos (ordem de `engine.py`, D096):**
  1. só áudio que a transcrição não entendeu → **resposta fixa** pedindo para escrever (sem IA);
  2. atalhos sem IA: `/start`, botão do menu, resposta de horário de visita, menu numérico,
     reações curtas, telefone de retorno, pedido de fotos;
  3. **extração** pela IA (JSON com esquema). JSON inválido → conta tentativa de esclarecimento;
     IA fora do ar → frase fixa e passagem `llm_unavailable`;
  4. **mescla** do resultado no estado (código), com o código citado lido do catálogo;
  5. **antes da decisão** (D080): conversa que não é pedido de imóvel → resposta por template;
     reclamação de preço sem pedir desconto ("achei caro") → pergunta o teto do orçamento;
  6. **decisão** (código, DMN-02.3): perguntar o que falta, perguntar **qual imóvel** (pergunta
     sobre imóvel sem nada em foco; na 2ª vez sem entender, passagem), buscar, responder atributo,
     regra ou informação, dizer que não achou o imóvel citado, fora de escopo, fora da região,
     modalidade não atendida, **passagem**;
  7. imóvel em foco com datas ou pessoas novas → **cota esse imóvel** sem nova busca e sem frases
     da IA (D068);
  8. **busca**: temporada pelo `AC-02.3.1` (tarifa por noite, pacote, mínimo, limpeza); venda e
     locação anual por busca própria, com o preço do cadastro. No máximo 3 opções; dados
     vencidos → "disponibilidade a confirmar". **Sem resultado → texto fixo, sem frases da IA**;
  9. **texto**: cards por template Jinja (valores, datas, códigos, aviso legal). **A IA só escreve
     a abertura e o fechamento dos cards de busca**, sem números; perguntas, atributos, respostas
     fixas e passagem saem por template;
  10. **validador** das frases: reprovada → reescreve uma vez → reprovada de novo → frases fixas.
- **Gatilhos de passagem:** escolheu casa, visita, proposta, garantia (locação), captação,
  negociar, reclamação, pagamento, cancelamento, pediu humano, outro idioma, duas tentativas sem
  entender, IA fora do ar.
- **Saídas:** texto da resposta; novo `state_json`; extração e busca para a trilha; passagem a
  abrir (motivo + resumo); pré-agendamento de visita, se houve.
- **Primeira resposta:** sempre se identifica como assistente virtual e traz o link do aviso de
  privacidade (RF02).

### SP4 · Envio e trilha

- **Entradas:** resultado do motor.
- **Passos:** chegou mensagem nova do hóspede enquanto o motor pensava? → descarta esta resposta e
  o lote é refeito (D062) → modo sombra? → só registra `shadow_response` (nada sai, nenhuma
  passagem real) → senão envia pelo gateway, grava a mensagem de saída e `response_sent` no
  `audit_log` (hash do snapshot, extração, busca, texto, validador) → grava estado, busca e
  intenção → abre a passagem, se não houver uma aberta pelo mesmo motivo → despacha (SP5).
- **Saídas:** mensagem de saída com `wamid`; `audit_log` encadeado; passagem criada.
- **Depois:** a Meta devolve o status (SP1); falha de entrega aparece em Saúde com o código
  traduzido (`meta_errors.py`).

### SP5 · Passagem ao corretor e escalonamento

- **Entradas:** passagem (motivo, resumo, imóvel, contato de retorno); horário dos corretores;
  escala de plantão; consentimentos.
- **Passos:**
  - dentro do horário → aviso por template ao corretor da vez no rodízio, cópia ao gestor;
  - fora do horário → o hóspede já recebeu "nossos corretores voltam {quando}"; a passagem
    entra na fila e o relógio começa na abertura do plantão;
  - relógio em tempo comercial (scheduler a cada 60 s): **10 min** sem assumir → próximo
    corretor (e a cada 10 min); **15 min** → alerta ao gestor (WhatsApp) e ao operador
    (e-mail); **60 min** → mensagem ao hóspede com previsão de retorno e telefone. No WhatsApp,
    só dentro da janela de 24 h; fora dela o aviso fica **retido** (`guest_notice_blocked_at`,
    `handoff_guest_waiting_blocked` na trilha, uma vez), o cartão da passagem no painel avisa a
    equipe, e o aviso sai numa volta seguinte se o hóspede voltar a escrever (D096);
  - assumir: "1" no WhatsApp, botão no painel, ou eco do app (só com `WHATSAPP_ECHO_MUTE`).
    A conversa fica em silêncio por 24 h e passa a "humano".
- **Saídas:** passagem `assumed` (quem, quando, por onde) ou ainda `open` (D6); alertas na
  trilha.

### SP6 · Visita (pré-agendamento)

- **Entradas:** pedido de visita com imóvel em foco; agenda interna e Google Agenda do corretor.
- **Passos:** oferece até 3 horários livres → o hóspede escolhe (lido sem IA) → pré-agendamento
  (`hold`) ligado à passagem → corretor confirma ("1" ou painel: evento no Google Agenda e aviso ao
  hóspede) ou recusa ("2": libera o horário e reoferece, até `max_reoffers`, padrão 2) → passado o
  limite, sem horário ou sem poder escrever ao hóspede, a equipe combina direto e o gestor é
  avisado. Pré-agendamento sem confirmação vence (scheduler a cada 5 min).
- **Regra do canal:** no WhatsApp, só escreve ao hóspede dentro da janela de 24 h desde a última
  mensagem dele.
- **Saídas:** visita `confirmed`, `expired` ou recusada; nova oferta; aviso ao gestor.

### SP7 · Atendimento humano, devolução e desfecho

- **Entradas:** passagem assumida; conversa em silêncio.
- **Passos:** o corretor atende pelo app WhatsApp Business (fora do sistema) → mensagens do hóspede
  continuam gravadas, sem resposta automática → a conversa volta ao assistente quando o gestor
  **ou o corretor que assumiu** clica "devolver" no painel (`takeover.resume`) ou quando vence o silêncio (24 h ao assumir; prazo da imobiliária no
  eco) → o gestor (ou quem assumiu) marca o desfecho: fechou, perdeu ou pendente.
- **Saídas:** `handoff.outcome` e `status = closed` (fechou/perdeu); trilha `handoff_outcome`.
- **Observação:** vencido o silêncio, o assistente volta a responder **mesmo que o corretor ainda
  esteja atendendo** pelo app; só a devolução pelo painel ou o eco (com a variável ligada) mudam
  isso.

### SP8 · Conversa parada (esquecida) e retenção

- **Entradas:** conversa sem mensagem nova do hóspede.
- **Passos:** nenhuma ação ativa: o assistente **não** puxa conversa (não há lembrete ao hóspede;
  mensagem ativa exige consentimento e template) → passadas 24 h, a janela do WhatsApp fecha: só
  template sai → se o hóspede voltar, cai na **mesma conversa**, com o estado antigo (datas que já
  passaram são descartadas pela decisão) → a retenção diária, depois de `RETENTION_DAYS` (180) sem
  atividade e sem passagem aberta, tira nome e telefone (D9; quem pediu PARAR guarda só o telefone).
- **Saídas:** nenhuma no curto prazo; `retention_applied` e contato anonimizado no longo prazo.
- **A pedido do titular (AC-04.2):** o gestor consulta (resumo na tela), exporta (JSON) ou apaga
  em Titulares. Apagar exige a palavra de confirmação e grava antes no **livro de eliminações**,
  um arquivo fora do banco; depois de restaurar um backup, `replay-erasures` reaplica o livro e
  apaga de novo quem voltou (`subject_erasure_replayed`).

## 7. Diferenças por canal

| Ponto | WhatsApp | Telegram / chat do site |
|---|---|---|
| Retorno do corretor | Pelo próprio número do hóspede | Pede um telefone de retorno (D083), lido sem IA |
| Escrever ao hóspede depois | Só dentro de 24 h, ou template | Sempre |
| Reiniciar conversa | Não existe | `/reset` (Telegram autorizado) |

## 8. Pontos de atenção encontrados na análise

1. **Conversa esquecida não é medida.** Sem passagem, não há desfecho: o relatório não mostra
   quantos receberam a informação e pararam. Candidato a métrica (ex.: "atendidas sem passagem,
   sem resposta há 7 dias"), a decidir pelo produto.
2. **A conversa nunca fecha no WhatsApp.** Quem volta meses depois retoma o estado antigo (bairro,
   orçamento, imóvel em foco). As datas vencidas saem, o resto fica.
3. **Fim do silêncio de 24 h.** Depois de assumir por "1" ou painel, o assistente volta sozinho em
   24 h, mesmo com o corretor ainda conversando pelo app.
4. **Pausa pelo celular depende do teste de coexistência** (`WHATSAPP_ECHO_MUTE`, D087/D090).
   Até lá, quem responde pelo app precisa assumir por "1" ou pelo painel.
5. **Mensagens ativas ao hóspede** (espera de 60 min, confirmação de visita) só saem dentro da
   janela de 24 h ou por template aprovado. A visita já conferia a janela; o aviso dos 60 min
   passou a conferir na avaliação cruzada (D096): fora da janela fica retido e a equipe vê no
   painel.
6. **Avaliação cruzada desenho × motor (D096).** Os desenhos foram conferidos contra o código:
   onde o desenho era melhor (janela de 24 h no aviso de 60 min), o código mudou; onde o código
   estava certo, os desenhos mudaram (AC-02.1, AC-02.3, DMN-02.3, AC-02.7, AC-04.2).

## 9. Modelos BPMN e DMN (arquitetura em níveis, D095)

Os subprocessos desta análise viraram desenhos de nível 2, com código hierárquico; as regras de
decisão saíram do desenho para tabelas DMN de nível 3. O mapa completo, com a matriz de interfaces
(gatilho, entradas, saídas e quem executa) e as tabelas, está em `CATALOGO.md`.

| Seção desta análise | Código | Arquivo |
|---|---|---|
| — (cadeia de valor) | AC-00 | `00-cadeia-de-valor/AC-00-cadeia-de-valor.bpmn` |
| 5 · Ponta a ponta | AC-02 | `02-atender-o-hospede/AC-02-atendimento-ponta-a-ponta.bpmn` |
| SP1 · Recepção | AC-02.1 | `02-atender-o-hospede/AC-02.1-recepcao-da-mensagem.bpmn` |
| SP2 · Portões | AC-02.2 e DMN-02.2 | `02-atender-o-hospede/AC-02.2-portoes-de-atendimento.bpmn`, `DMN-02.2-portoes-de-silencio.dmn` |
| SP3 · Motor | AC-02.3, AC-02.3.1 e DMN-02.3 | `02-atender-o-hospede/AC-02.3-motor-de-resposta.bpmn`, `AC-02.3.1-buscar-e-cotar.bpmn`, `DMN-02.3-proxima-acao.dmn` |
| SP4 · Envio e trilha | AC-02.4 | `02-atender-o-hospede/AC-02.4-envio-e-trilha.bpmn` |
| SP5 · Passagem | AC-02.5 e DMN-02.5 | `02-atender-o-hospede/AC-02.5-passagem-e-escalonamento.bpmn`, `DMN-02.5-escalonamento.dmn` |
| SP6 · Visita | AC-02.6 | `02-atender-o-hospede/AC-02.6-visita.bpmn` |
| SP7 · Atendimento humano | AC-02.7 | `02-atender-o-hospede/AC-02.7-atendimento-humano-e-desfecho.bpmn` |
| SP8 · Conversa parada | AC-02.8 | `02-atender-o-hospede/AC-02.8-conversa-parada.bpmn` |
| SP8 · Retenção e exclusão | AC-04, AC-04.1, AC-04.2 e DMN-04.1 | `04-proteger-os-dados/` |

A retenção e a exclusão a pedido do titular, que nesta análise estão no SP8, são um processo de
apoio próprio (AC-04): não dependem de uma conversa parar, rodam todo dia e a pedido.

Cada desenho tem a imagem (`.png`) com o mesmo nome, na mesma pasta. Como abrir, editar e
regenerar: `docs/processos/README.md`.
