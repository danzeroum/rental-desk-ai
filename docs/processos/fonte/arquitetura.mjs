// Modelos que completam a arquitetura em níveis (D095): a cadeia de valor (nível 0), a proteção
// dos dados (nível 1 e os seus subprocessos de nível 2) e a instrução de trabalho da busca com
// cotação (nível 3). Os do atendimento (AC-02 e AC-02.x) estão em modelos.mjs.
import { at, chama, diagramBuilder, io, msg, regra, timer } from './layout.mjs';
import { hv, vh } from './modelos.mjs';
import { n, v } from './parametros.mjs';

// ---------------------------------------------------------------------------------------------
// AC-00 · Cadeia de valor (nível 0): só blocos, sem decisão nem tarefa
// ---------------------------------------------------------------------------------------------
function cadeiaDeValor(core) {
  const d = diagramBuilder(core, {
    id: 'AC-00',
    name: 'AC-00 · Cadeia de valor do Assistente Certo',
    description: 'Os grandes blocos do serviço, de ponta a ponta, sem decisões. Cada bloco [+] abre o nível de baixo.',
  });
  d.pool('Pool_cadeia', 'Assistente Certo e imobiliária', [
    { id: 'L_principal', label: 'Processos principais', height: 200 },
    { id: 'L_apoio', label: 'Processos de apoio', height: 230 },
  ]);
  const bloco = [180, 96];
  d.node('v_inicio', 'startEvent', 'Imobiliária contrata o Assistente Certo', at('L_principal', 0))
    .node('v_01', 'subProcess', 'AC-01 · Implantar a imobiliária', at('L_principal', 1, 0, { dx: 25, size: bloco }), io(
      'Planilha do catálogo, número de WhatsApp, horários e equipe', 'Imobiliária em modo sombra e depois atendendo',
      'Sem modelo próprio nesta versão (assistente de implantação, RF28)'))
    .node('v_02', 'callActivity', 'AC-02 · Atender o hóspede', at('L_principal', 2, 0, { dx: 70, size: bloco }), chama('AC-02',
      'Mensagem do hóspede', 'Resposta, passagem para a equipe e desfecho'))
    .node('v_03', 'subProcess', 'AC-03 · Medir os resultados', at('L_principal', 3, 0, { dx: 115, size: bloco }), io(
      'Passagens e desfechos marcados', 'Relatório semanal da imobiliária',
      'Sem modelo próprio nesta versão (relatório semanal, RF18)'))
    .node('v_fim', 'endEvent', 'Imobiliária atendendo e medindo', at('L_principal', 4, 0, { dx: 130 }))
    .node('v_apoio', 'startEvent', 'Todo dia e a pedido do titular', at('L_apoio', 0))
    .node('v_04', 'callActivity', 'AC-04 · Proteger os dados', at('L_apoio', 2, 0, { dx: 70, size: bloco }), chama('AC-04',
      'Contatos, conversas e pedidos do titular', 'Dados anonimizados ou apagados'))
    .node('v_fim_apoio', 'endEvent', 'Dados pessoais protegidos', at('L_apoio', 4, 0, { dx: 130 }))
    .node('nota', 'textAnnotation', 'AC-01 e AC-03 aparecem como blocos, sem desenho próprio nesta versão. Os blocos com [+] abrem o nível 1.', at('L_apoio', 3, 70, { dx: 115 }))
    .seq('v_inicio', 'v_01')
    .seq('v_01', 'v_02')
    .seq('v_02', 'v_03')
    .seq('v_03', 'v_fim')
    .seq('v_apoio', 'v_04')
    .seq('v_04', 'v_fim_apoio')
    .note('nota', 'v_03');
  return d;
}

// ---------------------------------------------------------------------------------------------
// AC-04 · Proteção dos dados (nível 1)
// ---------------------------------------------------------------------------------------------
function protecao(core) {
  const d = diagramBuilder(core, {
    id: 'AC-04',
    name: 'AC-04 · Proteção dos dados',
    description: 'Como os dados pessoais saem do sistema: pela limpeza diária e a pedido do titular.',
  });
  d.message('M_pedido', 'Pedido do titular');
  d.pool('Pool_hospede', 'Hóspede (titular dos dados)', [{ id: 'L_hospede', label: null, height: 140 }])
    .pool('Pool_assistente', 'Assistente Certo', [{ id: 'L_sched', label: 'Scheduler', height: 230 }])
    .pool('Pool_imobiliaria', 'Imobiliária', [{ id: 'L_gestor', label: 'Gestor (painel)', height: 170 }]);
  d.node('h_inicio', 'startEvent', 'Quer os dados apagados', at('L_hospede', 0))
    .node('h_pede', 'sendTask', 'Pede para apagar os dados', at('L_hospede', 1), io(
      'Telefone usado no atendimento', 'Pedido à imobiliária'))
    .node('h_fim', 'endEvent', 'Pedido feito', at('L_hospede', 2))
    .node('s_inicio', 'startEvent', 'Todo dia, de madrugada', at('L_sched', 0), timer('cycle', 'R/P1D'))
    .node('banco', 'dataStore', 'Contatos e conversas (AC-02)', at('L_sched', 3, -80))
    .node('s_limpa', 'callActivity', 'AC-04.1 · Limpeza de dados', at('L_sched', 2), chama('AC-04.1',
      'Última atividade de cada contato, passagens abertas, PARAR', 'Contatos vencidos anonimizados'))
    .node('s_fim', 'endEvent', 'Contatos vencidos anonimizados (D9)', at('L_sched', 4))
    .node('g_inicio', 'startEvent', 'Pedido do titular', at('L_gestor', 1), msg('M_pedido'))
    .node('g_exclui', 'callActivity', 'AC-04.2 · Exclusão a pedido do titular', at('L_gestor', 2), chama('AC-04.2',
      'Telefone do titular', 'Dados apagados e eliminação registrada'))
    .node('g_fim', 'endEvent', 'Dados apagados (D10)', at('L_gestor', 4))
    .seq('h_inicio', 'h_pede')
    .seq('h_pede', 'h_fim')
    .seq('s_inicio', 's_limpa')
    .seq('s_limpa', 's_fim')
    .seq('g_inicio', 'g_exclui')
    .seq('g_exclui', 'g_fim')
    .data('banco', 's_limpa')
    .msg('h_pede', 'g_inicio', '', (c) => {
      const s = c('h_pede'), t = c('g_inicio'), x = s.cx - 30;
      return [{ x, y: s.b }, { x, y: t.cy }, { x: t.l, y: t.cy }];
    });
  return d;
}

// ---------------------------------------------------------------------------------------------
// AC-04.1 · Limpeza de dados (nível 2)
// ---------------------------------------------------------------------------------------------
function limpeza(core) {
  const d = diagramBuilder(core, {
    id: 'AC-04.1',
    name: 'AC-04.1 · Limpeza de dados (retenção)',
    description: 'Todo dia, contatos parados há mais de RETENTION_DAYS perdem nome e telefone, salvo disputa aberta.',
  });
  d.pool('Pool_assistente', 'Assistente Certo', [{ id: 'L_retencao', label: 'Scheduler: limpeza diária', height: 330 }]);
  d.node('r_inicio', 'startEvent', 'Todo dia, de madrugada', at('L_retencao', 0), timer('cycle', 'R/P1D'))
    .node('banco', 'dataStore', 'Contatos, conversas e passagens', at('L_retencao', 1, -120))
    .node('r_busca', 'serviceTask', 'Lê os contatos de cada imobiliária', at('L_retencao', 1), {
      ...io('Imobiliárias (menos as de demonstração)', 'Contatos candidatos, até 500 por imobiliária por dia',
        'Papel da aplicação, com RLS'),
      marker: 'parallelMultiInstance',
    })
    .node('r_decide', 'businessRuleTask', 'Decide o que fazer com o contato (DMN-04.1)', at('L_retencao', 2), {
      ...regra('DMN-04.1', 'Última atividade, passagem aberta, PARAR, anonimizado', 'O que fazer'),
      marker: 'parallelMultiInstance',
    })
    .node('r_acao', 'exclusiveGateway', 'O que fazer?', at('L_retencao', 3))
    .node('r_mantem', 'endEvent', 'Nada a fazer (no prazo ou disputa aberta)', at('L_retencao', 4, -110))
    .node('r_so_tel', 'serviceTask', 'Anonimiza e guarda só o telefone', at('L_retencao', 4, -10), io(
      'Contato com PARAR', 'Telefone mantido para o PARAR continuar valendo', 'D048'))
    .node('r_tudo', 'serviceTask', 'Anonimiza nome, telefone e texto', at('L_retencao', 4, 100), io(
      'Contato e mensagens', 'Contato anonimizado (anonymized_at); texto mascarado; áudio apagado'))
    .node('r_junta', 'exclusiveGateway', '', at('L_retencao', 5, 45))
    .node('r_trilha', 'serviceTask', 'Registra na trilha', at('L_retencao', 6, 45), io(
      'Contagens por imobiliária', 'Evento retention_applied na trilha, sem telefone'))
    .node('r_fim', 'endEvent', 'Contatos anonimizados (D9)', at('L_retencao', 7, 45))
    .seq('r_inicio', 'r_busca')
    .seq('r_busca', 'r_decide')
    .seq('r_decide', 'r_acao')
    .seq('r_acao', 'r_mantem', 'nada', vh('r_acao', 'r_mantem'))
    .seq('r_acao', 'r_so_tel', 'pediu PARAR', vh('r_acao', 'r_so_tel'))
    .seq('r_acao', 'r_tudo', 'anonimizar', vh('r_acao', 'r_tudo'))
    .seq('r_so_tel', 'r_junta', '', hv('r_so_tel', 'r_junta'))
    .seq('r_tudo', 'r_junta', '', hv('r_tudo', 'r_junta'))
    .seq('r_junta', 'r_trilha')
    .seq('r_trilha', 'r_fim')
    .data('banco', 'r_busca');
  return d;
}

// ---------------------------------------------------------------------------------------------
// AC-04.2 · Exclusão a pedido do titular (nível 2)
// ---------------------------------------------------------------------------------------------
function exclusao(core) {
  const d = diagramBuilder(core, {
    id: 'AC-04.2',
    name: 'AC-04.2 · Exclusão a pedido do titular',
    description: 'Direitos do titular no painel (RF21): consultar, exportar e apagar. A exclusão vai antes para o livro de eliminações, fora do banco, que é reaplicado depois de restaurar um backup.',
  });
  d.message('M_titular', 'Pedido do titular');
  d.pool('Pool_imobiliaria', 'Imobiliária', [{ id: 'L_gestor', label: 'Gestor', height: 150 }])
    .pool('Pool_assistente', 'Assistente Certo', [
      { id: 'L_painel', label: 'Painel (Titulares)', height: 440 },
      { id: 'L_ops', label: 'Operação (restauração de backup)', height: 170 },
    ]);
  const C = -150, X = -50, A = 70; // linhas: consultar, exportar, apagar
  d.node('g_inicio', 'startEvent', 'Titular pede seus dados ou a exclusão', at('L_gestor', 0))
    .node('g_pede', 'userTask', 'Informa o contato e o pedido em Titulares', at('L_gestor', 1), io(
      'Telefone, telegram:<chat> ou site:<código>', 'Consultar, exportar ou apagar'))
    .node('g_fim', 'endEvent', 'Pedido feito', at('L_gestor', 2))
    .node('t_inicio', 'startEvent', 'Pedido do titular registrado', at('L_painel', 1, 0, { dx: 60 }), msg('M_titular'))
    .node('t_busca', 'serviceTask', 'Busca o titular', at('L_painel', 2, 0, { dx: 40 }), io(
      'Contato informado', 'Resumo: conversas, mensagens, primeira e última data', 'Só gestor; RLS da imobiliária'))
    .node('t_achou', 'exclusiveGateway', 'Achou?', at('L_painel', 3))
    .node('t_nada', 'endEvent', 'Nada consta', at('L_painel', 3, 160))
    .node('t_pedido', 'exclusiveGateway', 'Pedido', at('L_painel', 4))
    .node('t_resumo', 'serviceTask', 'Mostra o resumo na tela', at('L_painel', 5, C), io(
      'Resumo do titular', 'Quantas conversas e mensagens, e desde quando'))
    .node('t_fim_consulta', 'endEvent', 'Consulta respondida', at('L_painel', 6, C))
    .node('t_exporta', 'serviceTask', 'Exporta os dados em JSON', at('L_painel', 5, X), io(
      'Contato, conversas, mensagens, passagens', 'dados-do-titular.json baixado pelo gestor', 'Portabilidade (LGPD)'))
    .node('t_fim_exporta', 'endEvent', 'Arquivo entregue', at('L_painel', 6, X))
    .node('t_confirma', 'exclusiveGateway', 'Digitou a confirmação?', at('L_painel', 5, A))
    .node('t_fim_recusa', 'endEvent', 'Nada apagado (pede a confirmação)', at('L_painel', 5, 175))
    .node('t_livro', 'serviceTask', 'Grava no livro de eliminações', at('L_painel', 6, A), io(
      'Data, imobiliária e id do contato (sem telefone)', 'Linha no livro, fora do banco', 'Antes de apagar'))
    .node('t_apaga', 'serviceTask', 'Apaga os dados e registra na trilha', at('L_painel', 7, A), io(
      'Contato do titular', 'Contato, conversas e mensagens apagados; telefone tirado de outros textos; subject_erased',
      'RF21; a trilha fica, sem dado pessoal'))
    .node('t_fim', 'endEvent', 'Dados apagados (D10)', at('L_painel', 8, A))
    .node('livro', 'dataStore', 'Livro de eliminações (arquivo fora do banco)', at('L_ops', 6, -30))
    .node('o_inicio', 'startEvent', 'Backup restaurado', at('L_ops', 4, 30))
    .node('o_reaplica', 'serviceTask', 'Reaplica o livro: apaga de novo quem voltou', at('L_ops', 7, 30), io(
      'Livro de eliminações (e a outra cópia, se houver)', 'Titulares apagados de novo; subject_erasure_replayed',
      'replay-erasures, passo do runbook de restauração'))
    .node('o_fim', 'endEvent', 'As exclusões valem de novo', at('L_ops', 8, 30))
    .seq('g_inicio', 'g_pede')
    .seq('g_pede', 'g_fim')
    .seq('t_inicio', 't_busca')
    .seq('t_busca', 't_achou')
    .seq('t_achou', 't_nada', 'não')
    .seq('t_achou', 't_pedido', 'sim')
    .seq('t_pedido', 't_resumo', 'consultar', vh('t_pedido', 't_resumo'))
    .seq('t_pedido', 't_exporta', 'exportar', vh('t_pedido', 't_exporta'))
    .seq('t_pedido', 't_confirma', 'apagar', vh('t_pedido', 't_confirma'))
    .seq('t_resumo', 't_fim_consulta')
    .seq('t_exporta', 't_fim_exporta')
    .seq('t_confirma', 't_fim_recusa', 'não')
    .seq('t_confirma', 't_livro', 'sim')
    .seq('t_livro', 't_apaga')
    .seq('t_apaga', 't_fim')
    .seq('o_inicio', 'o_reaplica')
    .seq('o_reaplica', 'o_fim')
    .data('t_livro', 'livro')
    .data('livro', 'o_reaplica')
    .msg('g_pede', 't_inicio', 'pedido', (c) => {
      const s = c('g_pede'), t = c('t_inicio');
      return [{ x: s.cx, y: s.b }, { x: s.cx, y: t.cy }, { x: t.l, y: t.cy }];
    });
  return d;
}

// ---------------------------------------------------------------------------------------------
// AC-02.3.1 · Buscar e cotar casas de temporada (nível 3: instrução de trabalho)
// ---------------------------------------------------------------------------------------------
function buscarECotar(core) {
  const d = diagramBuilder(core, {
    id: 'AC-02.3.1',
    name: 'AC-02.3.1 · Buscar e cotar casas de temporada',
    description: 'O passo a passo exato da busca e do valor estimado (search.py e pricing.py). Tudo em centavos.',
  });
  d.pool('Pool_motor', 'Assistente Certo · motor (código)', [
    { id: 'L_busca', label: 'Busca (search.py)', height: 420 },
    { id: 'L_cota', label: 'Cada casa (search.py e pricing.py)', height: 500 },
  ]);
  // Busca: do pedido às até 3 opções
  d.node('b_inicio', 'startEvent', 'Pedido completo: datas, pessoas e filtros', at('L_busca', 0))
    .node('b_sem_dado', 'serviceTask', 'Ignora a exigência sem dado nas fichas', at('L_busca', 1), io(
      'Atributos exigidos (piscina, pet…)', 'Exigências que dá para conferir', 'D080: a resposta diz que não consta na ficha'))
    .node('b_cada', 'serviceTask', 'Cota cada casa (raia de baixo)', at('L_busca', 2), {
      ...io('Catálogo aprovado, tarifas, pacotes, bloqueios', 'Casas cotadas'),
      marker: 'parallelMultiInstance',
    })
    .node('b_orcamento', 'exclusiveGateway', 'Informou orçamento?', at('L_busca', 3))
    .node('b_cabe', 'exclusiveGateway', 'Alguma cabe no orçamento?', at('L_busca', 4, 115))
    .node('b_dentro', 'serviceTask', 'Fica só com as que cabem', at('L_busca', 5, 70), io(
      'Casas cotadas', 'Casas com total até o orçamento'))
    .node('b_acima', 'serviceTask', `Pega as ${v('MAX_OFFERS')} mais próximas acima`, at('L_busca', 5, 160), io(
      'Casas cotadas', `Até ${v('MAX_OFFERS')} casas marcadas "acima do orçamento"`))
    .node('b_junta', 'exclusiveGateway', '', at('L_busca', 6))
    .node('b_ordena', 'serviceTask', 'Ordena as casas', at('L_busca', 7), io(
      'Casas', 'Lista ordenada',
      'Sem marcas antes de com marcas; menor folga de capacidade; menor total; código. Pedido por preço: pelo total'))
    .node('b_tres', 'serviceTask', `Fica com as ${v('MAX_OFFERS')} primeiras`, at('L_busca', 8), io(
      `Lista ordenada; datas atualizadas há até ${n('FRESHNESS_LIMIT')}?`, `Até ${n('MAX_OFFERS')}; dados vencidos: "disponibilidade a confirmar"`, 'RF13'))
    .node('b_fim', 'endEvent', `Até ${n('MAX_OFFERS')} cotadas (cards em AC-02.3)`, at('L_busca', 9))
    .seq('b_inicio', 'b_sem_dado')
    .seq('b_sem_dado', 'b_cada')
    .seq('b_cada', 'b_orcamento')
    .seq('b_orcamento', 'b_cabe', 'sim', vh('b_orcamento', 'b_cabe'))
    .seq('b_orcamento', 'b_junta', 'não')
    .seq('b_cabe', 'b_dentro', 'sim', vh('b_cabe', 'b_dentro'))
    .seq('b_cabe', 'b_acima', 'não', vh('b_cabe', 'b_acima'))
    .seq('b_dentro', 'b_junta', '', hv('b_dentro', 'b_junta'))
    .seq('b_acima', 'b_junta', '', hv('b_acima', 'b_junta'))
    .seq('b_junta', 'b_ordena')
    .seq('b_ordena', 'b_tres')
    .seq('b_tres', 'b_fim');

  // Cada casa: filtros e valor estimado
  const F = -150; // linha dos descartes
  d.node('c_inicio', 'startEvent', 'Casa do catálogo aprovado', at('L_cota', 0, 60))
    .node('c_filtro', 'exclusiveGateway', 'Temporada, cabe o grupo, bairro, tipo e exigências?', at('L_cota', 1, 60))
    .node('c_bloqueio', 'exclusiveGateway', 'Datas atualizadas e bloqueadas?', at('L_cota', 2, 60))
    .node('c_tarifa', 'exclusiveGateway', 'Toda noite tem tarifa?', at('L_cota', 3, 60))
    .node('c_fora_junta', 'exclusiveGateway', '', at('L_cota', 3, F))
    .node('c_fora', 'endEvent', 'Fica fora da busca', at('L_cota', 4, F))
    .node('c_pacote', 'exclusiveGateway', 'A estadia toca um pacote?', at('L_cota', 4, 60))
    .node('c_inteiro', 'serviceTask', 'Troca as diárias pelo valor do pacote', at('L_cota', 5, -40), io(
      'Pacote coberto inteiro pela estadia', 'Valor do pacote'))
    .node('c_fechado', 'serviceTask', 'Cobra o pacote inteiro e marca', at('L_cota', 5, 60), io(
      'Pacote fechado coberto só em parte', 'Valor do pacote e a marca "pede pacote completo"', 'D021: é o que a casa aluga nessas datas'))
    .node('c_junta_pacote', 'exclusiveGateway', '', at('L_cota', 6, 60))
    .node('c_diarias', 'serviceTask', 'Soma as diárias das noites fora do pacote', at('L_cota', 7, 60), io(
      'Tarifa de cada noite (entrada conta, saída não)', 'Subtotal'))
    .node('c_minimo', 'exclusiveGateway', 'Menos noites que o maior mínimo?', at('L_cota', 8, 60))
    .node('c_marca_min', 'serviceTask', 'Marca "abaixo do mínimo de noites"', at('L_cota', 9, -40), io(
      'Maior mínimo entre as tarifas tocadas', 'Marca e o mínimo exigido'))
    .node('c_junta_min', 'exclusiveGateway', '', at('L_cota', 10, 60))
    .node('c_limpeza', 'serviceTask', 'Soma a taxa de limpeza uma vez', at('L_cota', 11, 60), io(
      'Taxa da tarifa da noite de entrada', 'Total estimado em centavos'))
    .node('c_fim', 'endEvent', 'Casa cotada, com as marcas', at('L_cota', 12, 60))
    .seq('c_inicio', 'c_filtro')
    .seq('c_filtro', 'c_bloqueio', 'sim')
    .seq('c_filtro', 'c_fora_junta', 'não', (c) => {
      const s = c('c_filtro'), t = c('c_fora_junta');
      return [{ x: s.cx, y: s.t }, { x: s.cx, y: t.cy }, { x: t.l, y: t.cy }];
    })
    .seq('c_bloqueio', 'c_fora_junta', 'bloqueada', (c) => {
      const s = c('c_bloqueio'), t = c('c_fora_junta');
      return [{ x: s.cx, y: s.t }, { x: s.cx, y: t.cy }, { x: t.l, y: t.cy }];
    })
    .seq('c_bloqueio', 'c_tarifa', 'livre ou dados vencidos')
    .seq('c_tarifa', 'c_fora_junta', 'não: não cotável')
    .seq('c_fora_junta', 'c_fora')
    .seq('c_tarifa', 'c_pacote', 'sim')
    .seq('c_pacote', 'c_inteiro', 'cobre inteiro', vh('c_pacote', 'c_inteiro'))
    .seq('c_pacote', 'c_fechado', 'fechado, em parte')
    .seq('c_pacote', 'c_junta_pacote', 'não toca ou pacote aberto', (c) => {
      const s = c('c_pacote'), t = c('c_junta_pacote'), y = s.b + 45;
      return [{ x: s.cx, y: s.b }, { x: s.cx, y }, { x: t.cx, y }, { x: t.cx, y: t.b }];
    })
    .seq('c_inteiro', 'c_junta_pacote', '', hv('c_inteiro', 'c_junta_pacote'))
    .seq('c_fechado', 'c_junta_pacote')
    .seq('c_junta_pacote', 'c_diarias')
    .seq('c_diarias', 'c_minimo')
    .seq('c_minimo', 'c_marca_min', 'sim', vh('c_minimo', 'c_marca_min'))
    .seq('c_minimo', 'c_junta_min', 'não')
    .seq('c_marca_min', 'c_junta_min', '', hv('c_marca_min', 'c_junta_min'))
    .seq('c_junta_min', 'c_limpeza')
    .seq('c_limpeza', 'c_fim');
  return d;
}

export const MODELOS_ARQUITETURA = {
  'AC-00': cadeiaDeValor,
  'AC-04': protecao,
  'AC-04.1': limpeza,
  'AC-04.2': exclusao,
  'AC-02.3.1': buscarECotar,
};
