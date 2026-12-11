// Catálogo da arquitetura de processos (D095): cada processo com código hierárquico, nível,
// pasta, arquivo, pai e a matriz de interfaces (gatilho, entradas, saídas, quem executa).
// É a fonte única: o gerador usa para gravar cada arquivo na pasta do seu bloco, escrever
// docs/processos/CATALOGO.md e o índice que a página /fluxo lê.
//
// Níveis (decomposição de cima para baixo, um nível de abstração por desenho):
//   0 · Cadeia de valor: os grandes blocos, sem decisão nem tarefa.
//   1 · Ponta a ponta: como os blocos se conectam por mensagens (pools e raias).
//   2 · Subprocesso: o fluxo detalhado, com decisões, exceções e finais.
//   3 · Instrução de trabalho ou regra: o passo a passo de uma tarefa ou a tabela de decisão (DMN).
// Código: AC-<bloco>[.<subprocesso>[.<instrução>]]; tabelas de decisão: DMN-<processo que usa>.

import { n } from './parametros.mjs';

export const NIVEIS = {
  0: { nome: 'Cadeia de valor', pergunta: 'Quais são os grandes blocos do serviço?' },
  1: { nome: 'Ponta a ponta', pergunta: 'Como os blocos e os participantes se conectam?' },
  2: { nome: 'Subprocesso', pergunta: 'Como cada etapa funciona, com decisões e exceções?' },
  3: { nome: 'Instrução ou regra', pergunta: 'Qual é o passo a passo ou a regra exata?' },
};

export const PASTAS = {
  '00': '00-cadeia-de-valor',
  '02': '02-atender-o-hospede',
  '04': '04-proteger-os-dados',
};

/**
 * tipo: 'bpmn' | 'dmn' | 'bloco' (bloco da cadeia de valor sem modelo próprio nesta versão).
 * pai: código do processo de onde se chega por uma caixa [+] (call activity) ou tarefa de regra.
 */
export const CATALOGO = [
  {
    codigo: 'AC-00', nivel: 0, tipo: 'bpmn', pasta: '00', arquivo: 'AC-00-cadeia-de-valor',
    nome: 'Cadeia de valor do Assistente Certo', pai: null,
    gatilho: 'A imobiliária contrata o Assistente Certo',
    entradas: ['Imobiliária com catálogo, equipe e número de WhatsApp'],
    saidas: ['Hóspedes atendidos', 'Passagens fechadas ou perdidas', 'Dados pessoais protegidos'],
    executor: 'Assistente Certo, equipe da imobiliária e operador',
  },
  {
    codigo: 'AC-01', nivel: 0, tipo: 'bloco', pasta: null, arquivo: null,
    nome: 'Implantar a imobiliária', pai: 'AC-00',
    gatilho: 'Imobiliária criada pelo operador',
    entradas: ['Planilha do catálogo', 'Número de WhatsApp', 'Horários e equipe'],
    saidas: ['Imobiliária em modo sombra e depois atendendo'],
    executor: 'Operador e gestor (painel)',
    lacuna: 'Bloco sem modelo próprio nesta versão; o passo a passo está no assistente de implantação do painel (RF28).',
  },
  {
    codigo: 'AC-02', nivel: 1, tipo: 'bpmn', pasta: '02', arquivo: 'AC-02-atendimento-ponta-a-ponta',
    nome: 'Atendimento de ponta a ponta', pai: 'AC-00',
    gatilho: 'Mensagem do hóspede no WhatsApp, Telegram ou chat do site',
    entradas: ['Mensagem em texto ou áudio'],
    saidas: ['Resposta ao hóspede', 'Passagem para a equipe com resumo', 'Um dos finais D1 a D8'],
    executor: 'Assistente Certo, corretor de plantão e gestor',
  },
  {
    codigo: 'AC-02.1', nivel: 2, tipo: 'bpmn', pasta: '02', arquivo: 'AC-02.1-recepcao-da-mensagem',
    nome: 'Recepção da mensagem', pai: 'AC-02',
    gatilho: 'Aviso do WhatsApp (webhook) ou mensagem do Telegram ou do site',
    entradas: ['Aviso com a mensagem e a assinatura digital'],
    saidas: ['Mensagem gravada uma vez', 'Lote na fila de resposta'],
    executor: 'App (webhook)',
  },
  {
    codigo: 'AC-02.2', nivel: 2, tipo: 'bpmn', pasta: '02', arquivo: 'AC-02.2-portoes-de-atendimento',
    nome: 'Portões de atendimento', pai: 'AC-02',
    gatilho: 'Lote vencido na fila',
    entradas: ['Lote de mensagens', 'Situação da imobiliária, do contato e da conversa'],
    saidas: ['Lote em texto para o motor', 'Ou: lote tratado sem resposta, com o motivo'],
    executor: 'Worker',
  },
  {
    codigo: 'DMN-02.2', nivel: 3, tipo: 'dmn', pasta: '02', arquivo: 'DMN-02.2-portoes-de-silencio',
    nome: 'Portões de silêncio: responder ou só gravar', pai: 'AC-02.2',
    gatilho: 'Tarefa de regra "Confere os portões" (AC-02.2)',
    entradas: ['Imobiliária pausada', 'Situação da imobiliária', 'Pedido de PARAR', 'Conversa com a equipe', 'Canal ligado', 'Excesso de mensagens'],
    saidas: ['Responder (sim ou não) e o motivo'],
    executor: 'Worker (processor.py)',
  },
  {
    codigo: 'AC-02.3', nivel: 2, tipo: 'bpmn', pasta: '02', arquivo: 'AC-02.3-motor-de-resposta',
    nome: 'Motor de resposta', pai: 'AC-02',
    gatilho: 'Lote em texto',
    entradas: ['Últimas mensagens sem nome e telefone', 'Estado da conversa', 'Catálogo aprovado', 'Horário da equipe'],
    saidas: ['Texto da resposta', 'Estado novo', 'Passagem a abrir'],
    executor: 'Worker (motor) e IA (só extração e frases)',
  },
  {
    codigo: 'DMN-02.3', nivel: 3, tipo: 'dmn', pasta: '02', arquivo: 'DMN-02.3-proxima-acao',
    nome: 'Próxima ação do motor', pai: 'AC-02.3',
    gatilho: 'Tarefa de regra "Decide a próxima ação" (AC-02.3)',
    entradas: ['Extração válida', 'Tentativas sem entender', 'Intenção', 'Imóvel citado existe', 'Modalidade', 'Modalidade atendida', 'Datas no passado', 'Falta dado para buscar'],
    saidas: ['Ação e motivo da passagem'],
    executor: 'Worker (decision.py)',
  },
  {
    codigo: 'AC-02.3.1', nivel: 3, tipo: 'bpmn', pasta: '02', arquivo: 'AC-02.3.1-buscar-e-cotar',
    nome: 'Buscar e cotar casas de temporada', pai: 'AC-02.3',
    gatilho: 'Pedido completo de temporada (datas e pessoas)',
    entradas: ['Pedido', 'Catálogo aprovado, tarifas, pacotes e bloqueios'],
    saidas: [`Até ${n('MAX_OFFERS')} com o valor estimado e as marcas`],
    executor: 'Worker (search.py e pricing.py)',
  },
  {
    codigo: 'AC-02.4', nivel: 2, tipo: 'bpmn', pasta: '02', arquivo: 'AC-02.4-envio-e-trilha',
    nome: 'Envio e trilha', pai: 'AC-02',
    gatilho: 'Resultado do motor',
    entradas: ['Texto, estado e passagem a abrir'],
    saidas: ['Mensagem entregue', 'Registro na trilha de auditoria', 'Passagem aberta'],
    executor: 'Worker',
  },
  {
    codigo: 'AC-02.5', nivel: 2, tipo: 'bpmn', pasta: '02', arquivo: 'AC-02.5-passagem-e-escalonamento',
    nome: 'Passagem e escalonamento', pai: 'AC-02',
    gatilho: 'Passagem aberta',
    entradas: ['Passagem com motivo e resumo', 'Horário e rodízio da equipe', 'Consentimentos'],
    saidas: ['Passagem assumida', 'Ou: ainda aberta, com alertas registrados'],
    executor: 'Worker, scheduler, corretor e gestor',
  },
  {
    codigo: 'DMN-02.5', nivel: 3, tipo: 'dmn', pasta: '02', arquivo: 'DMN-02.5-escalonamento',
    nome: 'Escalonamento da passagem sem resposta', pai: 'AC-02.5',
    gatilho: 'Tarefa de regra "Confere os prazos" (AC-02.5), a cada minuto',
    entradas: ['Corretor já avisado', 'Minutos desde o último aviso', 'Minutos desde o início', 'Gestor já alertado', 'Hóspede já avisado'],
    saidas: ['Ações do ciclo'],
    executor: 'Scheduler (handoffs.py)',
  },
  {
    codigo: 'AC-02.6', nivel: 2, tipo: 'bpmn', pasta: '02', arquivo: 'AC-02.6-visita',
    nome: 'Visita', pai: 'AC-02',
    gatilho: 'Pedido de visita com o imóvel em foco',
    entradas: ['Agenda interna e Google Agenda do corretor'],
    saidas: ['Visita confirmada, recusada ou vencida', 'Aviso ao gestor'],
    executor: 'Worker, scheduler e corretor',
  },
  {
    codigo: 'AC-02.7', nivel: 2, tipo: 'bpmn', pasta: '02', arquivo: 'AC-02.7-atendimento-humano-e-desfecho',
    nome: 'Atendimento humano e desfecho', pai: 'AC-02',
    gatilho: 'Passagem assumida',
    entradas: ['Conversa em silêncio'],
    saidas: ['Desfecho: fechou, perdeu ou pendente', 'Conversa de volta ao assistente'],
    executor: 'Corretor e gestor',
  },
  {
    codigo: 'AC-02.8', nivel: 2, tipo: 'bpmn', pasta: '02', arquivo: 'AC-02.8-conversa-parada',
    nome: 'Conversa parada', pai: 'AC-02',
    gatilho: 'Última resposta enviada, sem mensagem nova do hóspede',
    entradas: ['Conversa sem mensagem nova'],
    saidas: ['Mesma conversa, se o hóspede voltar', 'Conversa elegível à limpeza de dados (AC-04)'],
    executor: 'Ninguém age: o tempo passa',
  },
  {
    codigo: 'AC-03', nivel: 0, tipo: 'bloco', pasta: null, arquivo: null,
    nome: 'Medir os resultados', pai: 'AC-00',
    gatilho: 'Toda semana e a cada desfecho marcado',
    entradas: ['Passagens e desfechos', 'Conversas atendidas'],
    saidas: ['Relatório semanal da imobiliária'],
    executor: 'Scheduler e gestor (painel)',
    lacuna: 'Bloco sem modelo próprio nesta versão; o relatório semanal está em report.py (RF18).',
  },
  {
    codigo: 'AC-04', nivel: 1, tipo: 'bpmn', pasta: '04', arquivo: 'AC-04-protecao-dos-dados',
    nome: 'Proteção dos dados', pai: 'AC-00',
    gatilho: 'Todo dia e a pedido do titular',
    entradas: ['Contatos e conversas', 'Pedido do titular'],
    saidas: ['Contatos vencidos anonimizados', 'Dados apagados a pedido'],
    executor: 'Scheduler e gestor',
  },
  {
    codigo: 'AC-04.1', nivel: 2, tipo: 'bpmn', pasta: '04', arquivo: 'AC-04.1-limpeza-de-dados',
    nome: 'Limpeza de dados (retenção)', pai: 'AC-04',
    gatilho: 'Todo dia, de madrugada',
    entradas: ['Última atividade de cada contato', 'Passagens abertas', 'Pedidos de PARAR'],
    saidas: ['Contatos anonimizados (D9)', 'Registro na trilha'],
    executor: 'Scheduler',
  },
  {
    codigo: 'DMN-04.1', nivel: 3, tipo: 'dmn', pasta: '04', arquivo: 'DMN-04.1-retencao-por-contato',
    nome: 'O que fazer com cada contato na limpeza', pai: 'AC-04.1',
    gatilho: 'Tarefa de regra "Decide o que fazer com o contato" (AC-04.1)',
    entradas: ['Já anonimizado', 'Mais de RETENTION_DAYS sem atividade', 'Passagem aberta ou assumida', 'Pedido de PARAR'],
    saidas: ['O que fazer com o contato'],
    executor: 'Scheduler (retention.py)',
  },
  {
    codigo: 'AC-04.2', nivel: 2, tipo: 'bpmn', pasta: '04', arquivo: 'AC-04.2-exclusao-a-pedido-do-titular',
    nome: 'Exclusão a pedido do titular', pai: 'AC-04',
    gatilho: 'O hóspede pede para ver, levar ou apagar os dados; backup restaurado',
    entradas: ['Telefone do titular (ou telegram:/site:)', 'Livro de eliminações'],
    saidas: ['Resumo na tela', 'Arquivo JSON do titular', 'Dados apagados (D10)', 'Linha no livro de eliminações'],
    executor: 'Gestor (painel)',
  },
];

export const porCodigo = Object.fromEntries(CATALOGO.map((p) => [p.codigo, p]));

/** Caminho relativo a docs/processos de um processo modelado (sem extensão). */
export const caminho = (p) => `${PASTAS[p.pasta]}/${p.arquivo}`;
