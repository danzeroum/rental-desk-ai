# Catálogo de processos do Assistente Certo

<!-- Gerado por docs/processos/fonte/gerar.mjs a partir de fonte/catalogo.mjs e fonte/decisoes.mjs. Não edite à mão. -->

A arquitetura é organizada em quatro níveis, de cima para baixo. Cada desenho fica num nível só;
uma caixa com [+] (call activity) abre o desenho do nível de baixo, e uma tarefa de regra aponta
para a tabela de decisão (DMN) que a executa. O código diz onde o processo mora antes de abrir o
arquivo: `AC-<bloco>[.<subprocesso>[.<instrução>]]`; tabelas: `DMN-<processo que usa>`.

| Nível | Nome | Pergunta que responde |
|---|---|---|
| 0 | Cadeia de valor | Quais são os grandes blocos do serviço? |
| 1 | Ponta a ponta | Como os blocos e os participantes se conectam? |
| 2 | Subprocesso | Como cada etapa funciona, com decisões e exceções? |
| 3 | Instrução ou regra | Qual é o passo a passo ou a regra exata? |

## Árvore

- [AC-00](00-cadeia-de-valor/AC-00-cadeia-de-valor.bpmn) · Cadeia de valor do Assistente Certo · nível 0
  - AC-01 · Implantar a imobiliária · nível 0 (sem modelo nesta versão)
  - [AC-02](02-atender-o-hospede/AC-02-atendimento-ponta-a-ponta.bpmn) · Atendimento de ponta a ponta · nível 1
    - [AC-02.1](02-atender-o-hospede/AC-02.1-recepcao-da-mensagem.bpmn) · Recepção da mensagem · nível 2
    - [AC-02.2](02-atender-o-hospede/AC-02.2-portoes-de-atendimento.bpmn) · Portões de atendimento · nível 2
      - [DMN-02.2](02-atender-o-hospede/DMN-02.2-portoes-de-silencio.dmn) · Portões de silêncio: responder ou só gravar · nível 3 (DMN)
    - [AC-02.3](02-atender-o-hospede/AC-02.3-motor-de-resposta.bpmn) · Motor de resposta · nível 2
      - [DMN-02.3](02-atender-o-hospede/DMN-02.3-proxima-acao.dmn) · Próxima ação do motor · nível 3 (DMN)
      - [AC-02.3.1](02-atender-o-hospede/AC-02.3.1-buscar-e-cotar.bpmn) · Buscar e cotar casas de temporada · nível 3
    - [AC-02.4](02-atender-o-hospede/AC-02.4-envio-e-trilha.bpmn) · Envio e trilha · nível 2
    - [AC-02.5](02-atender-o-hospede/AC-02.5-passagem-e-escalonamento.bpmn) · Passagem e escalonamento · nível 2
      - [DMN-02.5](02-atender-o-hospede/DMN-02.5-escalonamento.dmn) · Escalonamento da passagem sem resposta · nível 3 (DMN)
    - [AC-02.6](02-atender-o-hospede/AC-02.6-visita.bpmn) · Visita · nível 2
    - [AC-02.7](02-atender-o-hospede/AC-02.7-atendimento-humano-e-desfecho.bpmn) · Atendimento humano e desfecho · nível 2
    - [AC-02.8](02-atender-o-hospede/AC-02.8-conversa-parada.bpmn) · Conversa parada · nível 2
  - AC-03 · Medir os resultados · nível 0 (sem modelo nesta versão)
  - [AC-04](04-proteger-os-dados/AC-04-protecao-dos-dados.bpmn) · Proteção dos dados · nível 1
    - [AC-04.1](04-proteger-os-dados/AC-04.1-limpeza-de-dados.bpmn) · Limpeza de dados (retenção) · nível 2
      - [DMN-04.1](04-proteger-os-dados/DMN-04.1-retencao-por-contato.dmn) · O que fazer com cada contato na limpeza · nível 3 (DMN)
    - [AC-04.2](04-proteger-os-dados/AC-04.2-exclusao-a-pedido-do-titular.bpmn) · Exclusão a pedido do titular · nível 2

## Matriz de interfaces

| Código | Nível | Processo | Gatilho | Entradas | Saídas | Quem executa |
|---|---|---|---|---|---|---|
| [AC-00](00-cadeia-de-valor/AC-00-cadeia-de-valor.bpmn) | 0 | Cadeia de valor do Assistente Certo | A imobiliária contrata o Assistente Certo | Imobiliária com catálogo, equipe e número de WhatsApp | Hóspedes atendidos; Passagens fechadas ou perdidas; Dados pessoais protegidos | Assistente Certo, equipe da imobiliária e operador |
| AC-01 | 0 | Implantar a imobiliária | Imobiliária criada pelo operador | Planilha do catálogo; Número de WhatsApp; Horários e equipe | Imobiliária em modo sombra e depois atendendo | Operador e gestor (painel) |
| [AC-02](02-atender-o-hospede/AC-02-atendimento-ponta-a-ponta.bpmn) | 1 | Atendimento de ponta a ponta | Mensagem do hóspede no WhatsApp, Telegram ou chat do site | Mensagem em texto ou áudio | Resposta ao hóspede; Passagem para a equipe com resumo; Um dos finais D1 a D8 | Assistente Certo, corretor de plantão e gestor |
| [AC-02.1](02-atender-o-hospede/AC-02.1-recepcao-da-mensagem.bpmn) | 2 | Recepção da mensagem | Aviso do WhatsApp (webhook) ou mensagem do Telegram ou do site | Aviso com a mensagem e a assinatura digital | Mensagem gravada uma vez; Lote na fila de resposta | App (webhook) |
| [AC-02.2](02-atender-o-hospede/AC-02.2-portoes-de-atendimento.bpmn) | 2 | Portões de atendimento | Lote vencido na fila | Lote de mensagens; Situação da imobiliária, do contato e da conversa | Lote em texto para o motor; Ou: lote tratado sem resposta, com o motivo | Worker |
| [DMN-02.2](02-atender-o-hospede/DMN-02.2-portoes-de-silencio.dmn) | 3 | Portões de silêncio: responder ou só gravar | Tarefa de regra "Confere os portões" (AC-02.2) | Imobiliária pausada; Situação da imobiliária; Pedido de PARAR; Conversa com a equipe; Canal ligado; Excesso de mensagens | Responder (sim ou não) e o motivo | Worker (processor.py) |
| [AC-02.3](02-atender-o-hospede/AC-02.3-motor-de-resposta.bpmn) | 2 | Motor de resposta | Lote em texto | Últimas mensagens sem nome e telefone; Estado da conversa; Catálogo aprovado; Horário da equipe | Texto da resposta; Estado novo; Passagem a abrir | Worker (motor) e IA (só extração e frases) |
| [DMN-02.3](02-atender-o-hospede/DMN-02.3-proxima-acao.dmn) | 3 | Próxima ação do motor | Tarefa de regra "Decide a próxima ação" (AC-02.3) | Extração válida; Tentativas sem entender; Intenção; Imóvel citado existe; Modalidade; Modalidade atendida; Datas no passado; Falta dado para buscar | Ação e motivo da passagem | Worker (decision.py) |
| [AC-02.3.1](02-atender-o-hospede/AC-02.3.1-buscar-e-cotar.bpmn) | 3 | Buscar e cotar casas de temporada | Pedido completo de temporada (datas e pessoas) | Pedido; Catálogo aprovado, tarifas, pacotes e bloqueios | Até 3 opções com o valor estimado e as marcas | Worker (search.py e pricing.py) |
| [AC-02.4](02-atender-o-hospede/AC-02.4-envio-e-trilha.bpmn) | 2 | Envio e trilha | Resultado do motor | Texto, estado e passagem a abrir | Mensagem entregue; Registro na trilha de auditoria; Passagem aberta | Worker |
| [AC-02.5](02-atender-o-hospede/AC-02.5-passagem-e-escalonamento.bpmn) | 2 | Passagem e escalonamento | Passagem aberta | Passagem com motivo e resumo; Horário e rodízio da equipe; Consentimentos | Passagem assumida; Ou: ainda aberta, com alertas registrados | Worker, scheduler, corretor e gestor |
| [DMN-02.5](02-atender-o-hospede/DMN-02.5-escalonamento.dmn) | 3 | Escalonamento da passagem sem resposta | Tarefa de regra "Confere os prazos" (AC-02.5), a cada minuto | Corretor já avisado; Minutos desde o último aviso; Minutos desde o início; Gestor já alertado; Hóspede já avisado | Ações do ciclo | Scheduler (handoffs.py) |
| [AC-02.6](02-atender-o-hospede/AC-02.6-visita.bpmn) | 2 | Visita | Pedido de visita com o imóvel em foco | Agenda interna e Google Agenda do corretor | Visita confirmada, recusada ou vencida; Aviso ao gestor | Worker, scheduler e corretor |
| [AC-02.7](02-atender-o-hospede/AC-02.7-atendimento-humano-e-desfecho.bpmn) | 2 | Atendimento humano e desfecho | Passagem assumida | Conversa em silêncio | Desfecho: fechou, perdeu ou pendente; Conversa de volta ao assistente | Corretor e gestor |
| [AC-02.8](02-atender-o-hospede/AC-02.8-conversa-parada.bpmn) | 2 | Conversa parada | Última resposta enviada, sem mensagem nova do hóspede | Conversa sem mensagem nova | Mesma conversa, se o hóspede voltar; Conversa elegível à limpeza de dados (AC-04) | Ninguém age: o tempo passa |
| AC-03 | 0 | Medir os resultados | Toda semana e a cada desfecho marcado | Passagens e desfechos; Conversas atendidas | Relatório semanal da imobiliária | Scheduler e gestor (painel) |
| [AC-04](04-proteger-os-dados/AC-04-protecao-dos-dados.bpmn) | 1 | Proteção dos dados | Todo dia e a pedido do titular | Contatos e conversas; Pedido do titular | Contatos vencidos anonimizados; Dados apagados a pedido | Scheduler e gestor |
| [AC-04.1](04-proteger-os-dados/AC-04.1-limpeza-de-dados.bpmn) | 2 | Limpeza de dados (retenção) | Todo dia, de madrugada | Última atividade de cada contato; Passagens abertas; Pedidos de PARAR | Contatos anonimizados (D9); Registro na trilha | Scheduler |
| [DMN-04.1](04-proteger-os-dados/DMN-04.1-retencao-por-contato.dmn) | 3 | O que fazer com cada contato na limpeza | Tarefa de regra "Decide o que fazer com o contato" (AC-04.1) | Já anonimizado; Mais de RETENTION_DAYS sem atividade; Passagem aberta ou assumida; Pedido de PARAR | O que fazer com o contato | Scheduler (retention.py) |
| [AC-04.2](04-proteger-os-dados/AC-04.2-exclusao-a-pedido-do-titular.bpmn) | 2 | Exclusão a pedido do titular | O hóspede pede para ver, levar ou apagar os dados; backup restaurado | Telefone do titular (ou telegram:/site:); Livro de eliminações | Resumo na tela; Arquivo JSON do titular; Dados apagados (D10); Linha no livro de eliminações | Gestor (painel) |

## Tabelas de decisão (nível 3)

Células em FEEL: `-` vale qualquer valor. Cada tabela resume o código indicado; a fonte da verdade é o código.

### DMN-02.2 · Responder automaticamente?

Depois de PARAR, VOLTAR, comandos da equipe e /reset, decide se o lote recebe resposta ou só fica gravado. A ordem das regras é a ordem do código.

Política: **F** (vale a primeira regra que casar). Usada por AC-02.2. Fonte: `app/workers/processor.py (_pending e is_silenced)`.

| # | Imobiliária pausada | Situação da imobiliária | Contato pediu PARAR | Conversa com alguém da equipe (silêncio em vigor) | Canal do contato ligado | Contato silenciado por excesso de mensagens | **Responder** | **Motivo** | Nota |
|---|---|---|---|---|---|---|---|---|---|
| 1 | `true` | `-` | `-` | `-` | `-` | `-` | `false` | `"imobiliária pausada"` |  |
| 2 | `-` | `not("atendendo", "sombra")` | `-` | `-` | `-` | `-` | `false` | `"imobiliária em implantação ou suspensa"` |  |
| 3 | `-` | `-` | `true` | `-` | `-` | `-` | `false` | `"contato pediu PARAR"` |  |
| 4 | `-` | `-` | `-` | `true` | `-` | `-` | `false` | `"alguém da equipe está na conversa"` |  |
| 5 | `-` | `-` | `-` | `-` | `false` | `-` | `false` | `"canal desligado no painel"` |  |
| 6 | `-` | `-` | `-` | `-` | `-` | `true` | `false` | `"excesso de mensagens: 10 minutos de silêncio"` |  |
| 7 | `-` | `-` | `-` | `-` | `-` | `-` | `true` | `"todos os portões abertos"` | Em modo sombra a resposta é montada mas não sai (AC-02.4). |

### DMN-02.3 · Próxima ação do motor

A IA só entrega a extração; esta tabela, executada pelo código, escolhe a ação. Imóvel citado: "não achado" quando citou um que não está na conversa. Casos finos ficam no código: temporada presumida pelas datas (D080), busca parcial em venda e locação (D064), política de pet (D067) e agradecimento com o pedido completo. Depois da tabela, buscar, responder ou passagem comercial que citam cidade fora da região viram resposta fixa de fora da região (D079).

Política: **F** (vale a primeira regra que casar). Usada por AC-02.3. Fonte: `app/domain/decision.py (decide) e app/workers/engine.py (fora da região)`.

| # | Extração da IA válida | Tentativas anteriores sem entender | Intenção | Imóvel citado | Há imóvel em foco (citado ou o último da conversa) | Modalidade do pedido | Modalidade atendida pela imobiliária | Data de entrada já passou | Falta dado para buscar | **Ação** | **Motivo da passagem** | Nota |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | `false` | `>= 1` | `-` | `-` | `-` | `-` | `-` | `-` | `-` | `"passagem"` | `"duas tentativas sem entender"` |  |
| 2 | `false` | `-` | `-` | `-` | `-` | `-` | `-` | `-` | `-` | `"perguntar o que falta"` | `""` |  |
| 3 | `-` | `-` | `"fora do escopo"` | `-` | `-` | `-` | `-` | `-` | `-` | `"resposta fixa: fora do escopo"` | `""` | Sem corretor (D055). |
| 4 | `-` | `-` | `"captação"` | `-` | `-` | `-` | `-` | `-` | `-` | `"passagem"` | `"anunciar, administrar ou investir"` |  |
| 5 | `-` | `-` | `"informação"` | `-` | `-` | `-` | `-` | `-` | `-` | `"resposta curta: horário, endereço ou região"` | `""` | D056. |
| 6 | `-` | `-` | `"escolher", "visitar", "proposta", "garantia", "pergunta sobre imóvel"` | `"não achado"` | `-` | `-` | `-` | `-` | `-` | `"dizer que não achou esse imóvel"` | `""` | Nada muda no pedido (D056). |
| 7 | `-` | `-` | `"garantia"` | `-` | `-` | `"locação anual"` | `-` | `-` | `-` | `"passagem"` | `"garantia de locação"` | Também quando a imobiliária não atende temporada. |
| 8 | `-` | `-` | `"garantia"` | `-` | `-` | `-` | `-` | `-` | `-` | `"responder pela regra aprovada (caução)"` | `""` | Aba Regras da planilha (D053). |
| 9 | `-` | `-` | `"negociar", "reclamação", "pagamento", "cancelar", "falar com pessoa", "escolher", "visitar", "proposta", "outro idioma"` | `-` | `-` | `-` | `-` | `-` | `-` | `"passagem"` | `intencao` | Gatilhos do SPEC, seção 7, item 6. |
| 10 | `-` | `-` | `-` | `-` | `-` | `-` | `false` | `-` | `-` | `"resposta fixa: modalidades atendidas"` | `""` |  |
| 11 | `-` | `-` | `-` | `-` | `-` | `"temporada"` | `-` | `true` | `-` | `"perguntar as datas de novo"` | `""` | As datas vencidas são descartadas. |
| 12 | `-` | `-` | `"pergunta sobre imóvel"` | `-` | `true` | `-` | `-` | `-` | `-` | `"responder o atributo"` | `""` | Atributo vazio: "vou confirmar com o corretor" (RF09). |
| 13 | `-` | `>= 1` | `"pergunta sobre imóvel"` | `-` | `false` | `-` | `-` | `-` | `-` | `"passagem"` | `"duas tentativas sem entender"` | Segunda vez sem saber de qual imóvel se fala. |
| 14 | `-` | `-` | `"pergunta sobre imóvel"` | `-` | `false` | `-` | `-` | `-` | `-` | `"perguntar qual é o imóvel"` | `""` | Nada em foco nem citado: pergunta a referência (conta uma tentativa). |
| 15 | `-` | `-` | `-` | `-` | `-` | `-` | `-` | `-` | `false` | `"buscar"` | `""` | AC-02.3.1. |
| 16 | `-` | `>= 1` | `-` | `-` | `-` | `-` | `-` | `-` | `true` | `"passagem"` | `"duas tentativas sem entender"` | Só quando a mensagem não trouxe dado novo nem foi conversa. |
| 17 | `-` | `-` | `-` | `-` | `-` | `-` | `-` | `-` | `true` | `"perguntar o que falta"` | `""` |  |

### DMN-02.5 · Escalonamento da passagem sem resposta

Roda a cada minuto para cada passagem aberta. Os minutos contam só no horário da equipe (RF12). Valem todas as regras que casarem.

Política: **R** (valem todas as regras que casarem, na ordem). Usada por AC-02.5. Fonte: `app/workers/handoffs.py (_escalate_one: ROTATE_AFTER, ALERT_AFTER, GUEST_AFTER)`.

| # | Algum corretor já foi avisado | Minutos comerciais desde o último aviso | Minutos comerciais desde o início do relógio | Gestor já alertado | Hóspede já avisado da demora | **Ação** | Nota |
|---|---|---|---|---|---|---|---|
| 1 | `false` | `-` | `-` | `-` | `-` | `"avisar o corretor da vez no rodízio"` |  |
| 2 | `true` | `>= 10` | `-` | `-` | `-` | `"passar ao próximo corretor do rodízio"` | De novo a cada 10 minutos. |
| 3 | `-` | `-` | `>= 15` | `false` | `-` | `"alertar o gestor (WhatsApp) e o operador (e-mail)"` | Uma vez. |
| 4 | `-` | `-` | `>= 60` | `-` | `false` | `"avisar o hóspede da demora, com previsão e telefone"` | Uma vez. No WhatsApp, só dentro da janela de 24 horas; fora dela o aviso fica retido, sem marcar o hóspede como avisado, e o cartão da passagem avisa a equipe (D096). |

### DMN-04.1 · O que fazer com cada contato na limpeza

RETENTION_DAYS vem da configuração (padrão 180); vence com "mais de" o prazo. Imobiliárias de demonstração ficam fora: são limpas por inteiro toda madrugada.

Política: **F** (vale a primeira regra que casar). Usada por AC-04.1. Fonte: `app/workers/retention.py (_expired_contacts e _anonymize) e app/domain/retention.py`.

| # | Contato já anonimizado | Mais de RETENTION_DAYS sem atividade | Passagem aberta ou assumida | Contato pediu PARAR | **O que fazer** | Nota |
|---|---|---|---|---|---|---|
| 1 | `true` | `-` | `-` | `-` | `"nada: já foi anonimizado"` |  |
| 2 | `-` | `false` | `-` | `-` | `"nada: ainda no prazo"` |  |
| 3 | `-` | `-` | `true` | `-` | `"manter: disputa aberta"` | D048. |
| 4 | `-` | `-` | `-` | `true` | `"anonimizar e guardar só o telefone"` | O PARAR continua valendo (D048). |
| 5 | `-` | `-` | `-` | `-` | `"anonimizar nome, telefone e texto"` |  |
