// Tabelas de decisão (DMN 1.3, nível 3) que tiram dos desenhos as regras com muitas condições
// combinadas (D095): no BPMN fica uma tarefa de regra ligada à tabela (`decisionRef`), e a regra
// mora aqui, fácil de ler e de ajustar. Cada tabela resume o código que a executa; a fonte da
// verdade continua sendo o código (o arquivo está em `fonte`). Células em FEEL: '-' vale qualquer
// valor; texto entre aspas.
//
// Política de acerto: F (first) = vale a primeira regra que casar, de cima para baixo;
// R (rule order) = valem todas as regras que casarem, na ordem.

import { ext, feel, v } from './parametros.mjs';

const sim = 'true';
const nao = 'false';
const qq = '-';
const txt = (s) => `"${s}"`;
const um = (...valores) => valores.map(txt).join(', ');
// Tentativas *anteriores* sem entender: a passagem sai quando esta for a última permitida
// (anteriores + 1 >= MAX_CLARIFICATION_ATTEMPTS), por isso o limite menos um.
const ANTES_DO_LIMITE = feel('>=', 'MAX_CLARIFICATION_ATTEMPTS', -1);

export const DECISOES = {
  'DMN-02.2': {
    id: 'D_portoes',
    nome: 'Responder automaticamente?',
    fonte: 'app/workers/processor.py (_pending e is_silenced)',
    descricao: 'Depois de PARAR, VOLTAR, comandos da equipe e /reset, decide se o lote recebe resposta ou só fica gravado. A ordem das regras é a ordem do código.',
    hitPolicy: 'F',
    entradas: [
      ['pausada', 'Imobiliária pausada', 'boolean'],
      ['situacao', 'Situação da imobiliária', 'string'],
      ['parar', 'Contato pediu PARAR', 'boolean'],
      ['equipe', 'Conversa com alguém da equipe (silêncio em vigor)', 'boolean'],
      ['canal', 'Canal do contato ligado', 'boolean'],
      ['excesso', 'Contato silenciado por excesso de mensagens', 'boolean'],
    ],
    saidas: [
      ['responder', 'Responder', 'boolean'],
      ['motivo', 'Motivo', 'string'],
    ],
    regras: [
      [[sim, qq, qq, qq, qq, qq], [nao, txt('imobiliária pausada')]],
      [[qq, `not(${um('atendendo', 'sombra')})`, qq, qq, qq, qq], [nao, txt('imobiliária em implantação ou suspensa')]],
      [[qq, qq, sim, qq, qq, qq], [nao, txt('contato pediu PARAR')]],
      [[qq, qq, qq, sim, qq, qq], [nao, txt('alguém da equipe está na conversa')]],
      [[qq, qq, qq, qq, nao, qq], [nao, txt('canal desligado no painel')]],
      [[qq, qq, qq, qq, qq, sim], [nao, txt(`excesso de mensagens: ${ext('RATE_LIMIT_SILENCE')} de silêncio`)]],
      [[qq, qq, qq, qq, qq, qq], [sim, txt('todos os portões abertos')], 'Em modo sombra a resposta é montada mas não sai (AC-02.4).'],
    ],
  },

  'DMN-02.3': {
    id: 'D_proxima_acao',
    nome: 'Próxima ação do motor',
    fonte: 'app/domain/decision.py (decide) e app/workers/engine.py (fora da região)',
    descricao: 'A IA só entrega a extração; esta tabela, executada pelo código, escolhe a ação. Imóvel citado: "não achado" quando citou um que não está na conversa. Casos finos ficam no código: temporada presumida pelas datas (D080), busca parcial em venda e locação (D064), política de pet (D067) e agradecimento com o pedido completo. Depois da tabela, buscar, responder ou passagem comercial que citam cidade fora da região viram resposta fixa de fora da região (D079).',
    hitPolicy: 'F',
    entradas: [
      ['valida', 'Extração da IA válida', 'boolean'],
      ['tentativas', 'Tentativas anteriores sem entender', 'number'],
      ['intencao', 'Intenção', 'string'],
      ['referencia', 'Imóvel citado', 'string'],
      ['foco', 'Há imóvel em foco (citado ou o último da conversa)', 'boolean'],
      ['modalidade', 'Modalidade do pedido', 'string'],
      ['atendida', 'Modalidade atendida pela imobiliária', 'boolean'],
      ['passado', 'Data de entrada já passou', 'boolean'],
      ['falta', 'Falta dado para buscar', 'boolean'],
    ],
    saidas: [
      ['acao', 'Ação', 'string'],
      ['motivo', 'Motivo da passagem', 'string'],
    ],
    regras: [
      [[nao, ANTES_DO_LIMITE, qq, qq, qq, qq, qq, qq, qq], [txt('passagem'), txt(`${v('MAX_CLARIFICATION_ATTEMPTS')} tentativas sem entender`)]],
      [[nao, qq, qq, qq, qq, qq, qq, qq, qq], [txt('perguntar o que falta'), txt('')]],
      [[qq, qq, txt('fora do escopo'), qq, qq, qq, qq, qq, qq], [txt('resposta fixa: fora do escopo'), txt('')], 'Sem corretor (D055).'],
      [[qq, qq, txt('captação'), qq, qq, qq, qq, qq, qq], [txt('passagem'), txt('anunciar, administrar ou investir')]],
      [[qq, qq, txt('informação'), qq, qq, qq, qq, qq, qq], [txt('resposta curta: horário, endereço ou região'), txt('')], 'D056.'],
      [[qq, qq, um('escolher', 'visitar', 'proposta', 'garantia', 'pergunta sobre imóvel'), txt('não achado'), qq, qq, qq, qq, qq], [txt('dizer que não achou esse imóvel'), txt('')], 'Nada muda no pedido (D056).'],
      [[qq, qq, txt('garantia'), qq, qq, txt('locação anual'), qq, qq, qq], [txt('passagem'), txt('garantia de locação')], 'Também quando a imobiliária não atende temporada.'],
      [[qq, qq, txt('garantia'), qq, qq, qq, qq, qq, qq], [txt('responder pela regra aprovada (caução)'), txt('')], 'Aba Regras da planilha (D053).'],
      [[qq, qq, um('negociar', 'reclamação', 'pagamento', 'cancelar', 'falar com pessoa', 'escolher', 'visitar', 'proposta', 'outro idioma'), qq, qq, qq, qq, qq, qq], [txt('passagem'), 'intencao'], 'Gatilhos do SPEC, seção 7, item 6.'],
      [[qq, qq, qq, qq, qq, qq, nao, qq, qq], [txt('resposta fixa: modalidades atendidas'), txt('')]],
      [[qq, qq, qq, qq, qq, txt('temporada'), qq, sim, qq], [txt('perguntar as datas de novo'), txt('')], 'As datas vencidas são descartadas.'],
      [[qq, qq, txt('pergunta sobre imóvel'), qq, sim, qq, qq, qq, qq], [txt('responder o atributo'), txt('')], 'Atributo vazio: "vou confirmar com o corretor" (RF09).'],
      [[qq, ANTES_DO_LIMITE, txt('pergunta sobre imóvel'), qq, nao, qq, qq, qq, qq], [txt('passagem'), txt(`${v('MAX_CLARIFICATION_ATTEMPTS')} tentativas sem entender`)], 'Segunda vez sem saber de qual imóvel se fala.'],
      [[qq, qq, txt('pergunta sobre imóvel'), qq, nao, qq, qq, qq, qq], [txt('perguntar qual é o imóvel'), txt('')], 'Nada em foco nem citado: pergunta a referência (conta uma tentativa).'],
      [[qq, qq, qq, qq, qq, qq, qq, qq, nao], [txt('buscar'), txt('')], 'AC-02.3.1.'],
      [[qq, ANTES_DO_LIMITE, qq, qq, qq, qq, qq, qq, sim], [txt('passagem'), txt(`${v('MAX_CLARIFICATION_ATTEMPTS')} tentativas sem entender`)], 'Só quando a mensagem não trouxe dado novo nem foi conversa.'],
      [[qq, qq, qq, qq, qq, qq, qq, qq, sim], [txt('perguntar o que falta'), txt('')]],
    ],
  },

  'DMN-02.5': {
    id: 'D_escalonamento',
    nome: 'Escalonamento da passagem sem resposta',
    fonte: 'app/domain/escalation.py (escalation_steps), executada por app/workers/handoffs.py',
    descricao: `Roda a cada ${ext('ESCALATION_EVERY')} para cada passagem aberta. Os minutos contam só no horário da equipe (RF12). Valem todas as regras que casarem.`,
    hitPolicy: 'R',
    entradas: [
      ['avisado', 'Algum corretor já foi avisado', 'boolean'],
      ['desde_aviso', 'Minutos comerciais desde o último aviso', 'number'],
      ['desde_inicio', 'Minutos comerciais desde o início do relógio', 'number'],
      ['gestor', 'Gestor já alertado', 'boolean'],
      ['hospede', 'Hóspede já avisado da demora', 'boolean'],
    ],
    saidas: [['acao', 'Ação', 'string']],
    regras: [
      [[nao, qq, qq, qq, qq], [txt('avisar o corretor da vez no rodízio')]],
      [[sim, feel('>=', 'ROTATE_AFTER'), qq, qq, qq], [txt('passar ao próximo corretor do rodízio')], `De novo a cada ${ext('ROTATE_AFTER')}.`],
      [[qq, qq, feel('>=', 'ALERT_AFTER'), nao, qq], [txt('alertar o gestor (WhatsApp) e o operador (e-mail)')], 'Uma vez.'],
      [[qq, qq, feel('>=', 'GUEST_AFTER'), qq, nao], [txt('avisar o hóspede da demora, com previsão e telefone')], `Uma vez. No WhatsApp, só dentro da janela de ${ext('WHATSAPP_WINDOW')}; fora dela o aviso fica retido, sem marcar o hóspede como avisado, e o cartão da passagem avisa a equipe (D096).`],
    ],
  },

  'DMN-04.1': {
    id: 'D_retencao',
    nome: 'O que fazer com cada contato na limpeza',
    fonte: 'app/workers/retention.py (_expired_contacts e _anonymize) e app/domain/retention.py',
    descricao: 'RETENTION_DAYS vem da configuração (padrão 180); vence com "mais de" o prazo. Imobiliárias de demonstração ficam fora: são limpas por inteiro toda madrugada.',
    hitPolicy: 'F',
    entradas: [
      ['anonimizado', 'Contato já anonimizado', 'boolean'],
      ['vencido', 'Mais de RETENTION_DAYS sem atividade', 'boolean'],
      ['aberta', 'Passagem aberta ou assumida', 'boolean'],
      ['parar', 'Contato pediu PARAR', 'boolean'],
    ],
    saidas: [['acao', 'O que fazer', 'string']],
    regras: [
      [[sim, qq, qq, qq], [txt('nada: já foi anonimizado')]],
      [[qq, nao, qq, qq], [txt('nada: ainda no prazo')]],
      [[qq, qq, sim, qq], [txt('manter: disputa aberta')], 'D048.'],
      [[qq, qq, qq, sim], [txt('anonimizar e guardar só o telefone')], 'O PARAR continua valendo (D048).'],
      [[qq, qq, qq, qq], [txt('anonimizar nome, telefone e texto')]],
    ],
  },
};
