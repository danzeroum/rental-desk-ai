// Modelos BPMN do atendimento (docs/processos/ANALISE.md). Um arquivo por processo: o nível 0
// (ponta a ponta) chama os subprocessos recolhidos, e cada subprocesso tem o seu arquivo.
// Convenções: `io(entradas, saídas, regra)` documenta cada atividade (vira bpmnr:property);
// objetos e depósitos de dados ligados por associação de dados mostram o que entra e o que sai.
import { at, diagramBuilder, io, msg, timer, timerAbstrato } from './layout.mjs';

// Rotas fixas para os fluxos que o roteamento automático embaralha.
// vh: sai por cima ou por baixo da origem, sobe ou desce até a altura do destino e entra pela esquerda.
const vh = (a, b) => (c) => {
  const s = c(a), t = c(b);
  return [{ x: s.cx, y: t.cy < s.cy ? s.t : s.b }, { x: s.cx, y: t.cy }, { x: t.l, y: t.cy }];
};
// hv: sai pela direita da origem, segue até a coluna do destino e entra por cima ou por baixo.
const hv = (a, b) => (c) => {
  const s = c(a), t = c(b);
  return [{ x: s.r, y: s.cy }, { x: t.cx, y: s.cy }, { x: t.cx, y: t.cy > s.cy ? t.t : t.b }];
};
// laco: volta para trás passando na altura `dy` (relativa à origem); sai e entra pelo mesmo lado.
const laco = (a, b, dy) => (c) => {
  const s = c(a), t = c(b), y = s.cy + dy;
  const sy = dy < 0 ? s.t : s.b, ty = dy < 0 ? t.t : t.b;
  return [{ x: s.cx, y: sy }, { x: s.cx, y }, { x: t.cx, y }, { x: t.cx, y: ty }];
};

// ---------------------------------------------------------------------------------------------
// 00 · Atendimento de ponta a ponta
// ---------------------------------------------------------------------------------------------
function pontaAPonta(core) {
  const d = diagramBuilder(core, {
    id: 'P00_atendimento',
    name: '00 · Atendimento de ponta a ponta',
    description: 'Da primeira mensagem do hóspede ao desfecho da conversa, inclusive a esquecida.',
  });
  d.message('M_hospede', 'Mensagem do hóspede')
    .message('M_resposta', 'Resposta ao hóspede')
    .message('M_aviso', 'Aviso de passagem')
    .message('M_copia', 'Cópia e alertas da passagem');
  d.pool('Pool_hospede', 'Hóspede', [{ id: 'L_hospede', label: null, height: 250 }])
    .pool('Pool_assistente', 'Assistente Certo', [
      { id: 'L_resposta', label: 'Recepção e resposta (app e worker)', height: 250 },
      { id: 'L_passagem', label: 'Passagem e tarefas agendadas (worker e scheduler)', height: 220 },
    ])
    .pool('Pool_imobiliaria', 'Imobiliária', [
      { id: 'L_corretor', label: 'Corretor de plantão', height: 170 },
      { id: 'L_gestor', label: 'Gestor', height: 150 },
    ]);

  // Hóspede
  d.node('h_inicio', 'startEvent', 'Precisa de um imóvel', at('L_hospede', 0))
    .node('h_junta', 'exclusiveGateway', '', at('L_hospede', 1))
    .node('h_escreve', 'sendTask', 'Escreve ou manda áudio no WhatsApp', at('L_hospede', 2), io(
      'Dúvida ou pedido (datas, pessoas, bairro, valor, imóvel)', 'Mensagem de texto ou áudio'))
    .node('h_recebe', 'intermediateCatchEvent', 'Recebe a resposta', at('L_hospede', 7), msg('M_resposta'))
    .node('h_decide', 'exclusiveGateway', 'E agora?', at('L_hospede', 8))
    .node('h_parar', 'sendTask', 'Escreve PARAR', at('L_hospede', 9, 60), io('Não quer mais mensagens', 'PARAR'))
    .node('h_fim_parar', 'endEvent', 'Saiu do atendimento (D7)', at('L_hospede', 10, 60))
    .node('h_fim_para', 'endEvent', 'Para de escrever: informado, esquecida ou já tratou com a equipe (D1–D6)', at('L_hospede', 10, -80))
    .seq('h_inicio', 'h_junta')
    .seq('h_junta', 'h_escreve')
    .seq('h_escreve', 'h_recebe')
    .seq('h_recebe', 'h_decide')
    .seq('h_decide', 'h_junta', 'pergunta mais ou quer fechar', laco('h_decide', 'h_junta', -70))
    .seq('h_decide', 'h_parar', 'não quer mais')
    .seq('h_decide', 'h_fim_para', 'não escreve mais')
    .seq('h_parar', 'h_fim_parar');

  // Assistente Certo · recepção e resposta
  d.node('a_inicio', 'startEvent', 'Mensagem recebida', at('L_resposta', 1), msg('M_hospede'))
    .node('a_junta', 'exclusiveGateway', '', at('L_resposta', 2))
    .node('a_sp1', 'subProcess', '1 · Recepção da mensagem', at('L_resposta', 3), io(
      'Evento do webhook da Meta', 'Mensagem gravada e lote na fila'))
    .node('a_sp2', 'subProcess', '2 · Portões de atendimento', at('L_resposta', 4), io(
      'Lote de mensagens da conversa', 'Lote em texto para o motor, ou tratado sem resposta'))
    .node('a_responde', 'exclusiveGateway', 'Responder?', at('L_resposta', 5))
    .node('a_fim_sem', 'endEvent', 'Gravada sem resposta (D7, D8)', at('L_resposta', 5, 85))
    .node('a_sp3', 'subProcess', '3 · Motor de resposta', at('L_resposta', 6), io(
      'Mensagens sem dado pessoal, estado, catálogo aprovado', 'Texto, estado novo, passagem a abrir'))
    .node('a_sp4', 'subProcess', '4 · Envio e trilha', at('L_resposta', 7), io(
      'Resultado do motor', 'Mensagem enviada, audit_log, passagem criada'))
    .node('a_passou', 'exclusiveGateway', 'Abriu passagem?', at('L_resposta', 8))
    .node('a_espera', 'eventBasedGateway', 'Espera o hóspede', at('L_resposta', 9))
    .node('a_nova', 'intermediateCatchEvent', 'Nova mensagem do hóspede', at('L_resposta', 10, -60), msg('M_hospede'))
    .node('a_silencio', 'intermediateCatchEvent', 'Hóspede não escreve mais', at('L_resposta', 10, 40), timer('duration', 'PT24H'))
    .node('a_sp8', 'subProcess', '8 · Conversa parada e retenção', at('L_resposta', 11, 40), io(
      'Conversa sem mensagem nova', 'Nada no curto prazo; anonimização depois do prazo'))
    .node('a_fim_parada', 'endEvent', 'Conversa parada (D1, D2, D9)', at('L_resposta', 12, 40))
    .seq('a_inicio', 'a_junta')
    .seq('a_junta', 'a_sp1')
    .seq('a_sp1', 'a_sp2')
    .seq('a_sp2', 'a_responde')
    .seq('a_responde', 'a_sp3', 'sim')
    .seq('a_responde', 'a_fim_sem', 'não')
    .seq('a_sp3', 'a_sp4')
    .seq('a_sp4', 'a_passou')
    .seq('a_passou', 'a_espera', 'não')
    .seq('a_espera', 'a_nova')
    .seq('a_espera', 'a_silencio')
    .seq('a_nova', 'a_junta', 'mesma conversa', (c) => {
      const s = c('a_nova'), t = c('a_junta'), y = t.cy - 100, x = s.r + 22;
      return [{ x: s.r, y: s.cy }, { x, y: s.cy }, { x, y }, { x: t.cx, y }, { x: t.cx, y: t.t }];
    })
    .seq('a_silencio', 'a_sp8')
    .seq('a_sp8', 'a_fim_parada');

  // Assistente Certo · passagem
  d.node('p_sp5', 'subProcess', '5 · Passagem e escalonamento', at('L_passagem', 9), io(
      'Passagem (motivo, resumo, imóvel)', 'Passagem assumida ou ainda aberta'))
    .node('p_visita', 'exclusiveGateway', 'Pedido de visita?', at('L_passagem', 10))
    .node('p_sp6', 'subProcess', '6 · Visita', at('L_passagem', 11, -55), io(
      'Horário escolhido pelo hóspede', 'Visita confirmada, recusada ou vencida'))
    .node('p_junta', 'exclusiveGateway', '', at('L_passagem', 12))
    .node('p_sp7', 'subProcess', '7 · Atendimento humano e desfecho', at('L_passagem', 13), io(
      'Passagem assumida', 'Desfecho: fechou, perdeu ou pendente'))
    .node('p_fim', 'endEvent', 'Passagem tratada (D3–D6)', at('L_passagem', 14))
    .seq('a_passou', 'p_sp5', 'sim')
    .seq('p_sp5', 'p_visita')
    .seq('p_visita', 'p_sp6', 'sim')
    .seq('p_visita', 'p_junta', 'não')
    .seq('p_sp6', 'p_junta')
    .seq('p_junta', 'p_sp7')
    .seq('p_sp7', 'p_fim');

  // Imobiliária
  d.node('c_inicio', 'startEvent', 'Aviso de passagem no WhatsApp', at('L_corretor', 9), msg('M_aviso'))
    .node('c_assume', 'userTask', 'Assume: responde 1 ou clica no painel', at('L_corretor', 10), io(
      'Aviso com resumo do pedido', '"1" ou clique em Assumir'))
    .node('c_atende', 'manualTask', 'Atende pelo app WhatsApp Business', at('L_corretor', 11), io(
      'Conversa com o resumo', 'Reserva, visita, proposta ou recusa'))
    .node('c_desfecho', 'userTask', 'Marca o desfecho: fechou, perdeu, pendente', at('L_corretor', 12), io(
      'Resultado do atendimento', 'Desfecho no painel'))
    .node('c_fim', 'endEvent', 'Atendimento registrado', at('L_corretor', 13))
    .seq('c_inicio', 'c_assume')
    .seq('c_assume', 'c_atende')
    .seq('c_atende', 'c_desfecho')
    .seq('c_desfecho', 'c_fim')
    .node('g_inicio', 'startEvent', 'Cópia do aviso e alertas', at('L_gestor', 9), msg('M_copia'))
    .node('g_acompanha', 'userTask', 'Acompanha pelo painel', at('L_gestor', 10), io(
      'Cópia do aviso, alerta de 15 min', 'Passagem assumida ou conversa devolvida'))
    .node('g_fim', 'endEvent', 'Acompanhou', at('L_gestor', 11))
    .seq('g_inicio', 'g_acompanha')
    .seq('g_acompanha', 'g_fim');

  // Mensagens entre os participantes (todas pelo WhatsApp da Meta)
  d.msg('h_escreve', 'a_inicio', 'mensagem')
    .msg('h_escreve', 'a_nova', 'próximas mensagens', (c) => {
      const s = c('h_escreve'), t = c('a_nova'), x = s.cx + 35, y = t.t - 38;
      return [{ x, y: s.b }, { x, y }, { x: t.cx - 8, y }, { x: t.cx - 8, y: t.t + 1 }];
    })
    .msg('h_parar', 'a_nova', 'PARAR', (c) => {
      const s = c('h_parar'), t = c('a_nova'), y = t.t - 20;
      return [{ x: s.cx, y: s.b }, { x: s.cx, y }, { x: t.cx + 8, y }, { x: t.cx + 8, y: t.t + 1 }];
    })
    .msg('a_sp4', 'h_recebe', 'resposta')
    .msg('p_sp5', 'c_inicio', 'aviso ao corretor da vez')
    .msg('p_sp5', 'g_inicio', 'cópia e alerta')
    .msg('c_assume', 'p_sp5', 'assumiu')
    .msg('c_atende', 'Pool_hospede', 'conversa pelo app', (c) => {
      const s = c('c_atende'), t = c('Pool_hospede'), x = s.r + 20, y = s.cy - 20;
      return [{ x: s.r, y }, { x, y }, { x, y: t.b }];
    })
    .msg('c_desfecho', 'p_sp7', 'desfecho', (c) => {
      const s = c('c_desfecho'), t = c('p_sp7'), x = s.cx + 40, y = t.b + 18;
      return [{ x, y: s.t }, { x, y }, { x: t.cx - 20, y }, { x: t.cx - 20, y: t.b }];
    })
    .msg('g_acompanha', 'p_sp7', 'devolve ao assistente', (c) => {
      const s = c('g_acompanha'), t = c('p_sp7'), x = s.r + 22, y = t.b + 36;
      return [{ x: s.r, y: s.cy }, { x, y: s.cy }, { x, y }, { x: t.cx + 20, y }, { x: t.cx + 20, y: t.b }];
    });
  return d;
}

// ---------------------------------------------------------------------------------------------
// 01 · Recepção da mensagem
// ---------------------------------------------------------------------------------------------
function recepcao(core) {
  const d = diagramBuilder(core, {
    id: 'P01_recepcao',
    name: '01 · Recepção da mensagem',
    description: 'Webhook oficial: assinatura, tipo de evento, gravação idempotente, anti-abuso e debounce.',
  });
  d.message('M_webhook', 'Evento do webhook da Meta');
  d.pool('Pool_assistente', 'Assistente Certo', [
    { id: 'L_webhook', label: 'Webhook (app)', height: 380 },
    { id: 'L_fila', label: 'Fila (Redis) e banco', height: 230 },
  ]);
  const S = -130, E = -30, M = 100; // linhas: status, eco, mensagem
  d.node('in_corpo', 'dataObject', 'Corpo bruto e assinatura', at('L_webhook', 1, S))
    .node('inicio', 'startEvent', 'Evento do webhook (POST)', at('L_webhook', 0, M), msg('M_webhook'))
    .node('assinatura', 'serviceTask', 'Confere a assinatura', at('L_webhook', 1, M), io(
      'Corpo bruto, cabeçalho X-Hub-Signature-256, segredo do app', 'Evento autenticado',
      'RF01: sem assinatura válida nada é gravado'))
    .node('valida', 'exclusiveGateway', 'Assinatura válida?', at('L_webhook', 2, M))
    .node('fim_401', 'endEvent', 'Recusado (401)', at('L_webhook', 2, 10))
    .node('tipo', 'exclusiveGateway', 'Tipo de evento', at('L_webhook', 3, M))
    .node('status', 'serviceTask', 'Atualiza o status da mensagem enviada', at('L_webhook', 4, S), io(
      'Status da Meta (enviada, entregue, lida, falhou) e wamid', 'Status na mensagem e na trilha'))
    .node('fim_status', 'endEvent', 'Status registrado', at('L_webhook', 5, S))
    .node('eco', 'serviceTask', 'Grava o eco do app WhatsApp Business', at('L_webhook', 4, E), io(
      'Mensagem enviada pela equipe pelo app (coexistência)', 'Mensagem da equipe na conversa'))
    .node('eco_mudo', 'exclusiveGateway', 'WHATSAPP_ECHO_MUTE ligado?', at('L_webhook', 5, E))
    .node('silencia', 'serviceTask', 'Silencia a conversa (passagem assumida)', at('L_webhook', 6, E), io(
      'Prazo de silêncio da imobiliária (30 min a 24 h)', 'muted_until; passagem assumida por eco',
      'D087: só depois do teste de coexistência'))
    .node('eco_junta', 'exclusiveGateway', '', at('L_webhook', 7, E))
    .node('fim_eco', 'endEvent', 'Eco registrado', at('L_webhook', 8, E))
    .node('identifica', 'serviceTask', 'Identifica contato e conversa aberta', at('L_webhook', 4, M), io(
      'Número da imobiliária, telefone e nome do perfil', 'Contato e conversa (abre uma se não houver)'))
    .node('grava', 'serviceTask', 'Grava a mensagem (idempotente)', at('L_webhook', 5, M), io(
      'Texto ou referência do áudio, ID externo', 'Mensagem de entrada gravada'))
    .node('repetida', 'exclusiveGateway', 'Já recebida?', at('L_webhook', 6, M))
    .node('fim_repetida', 'endEvent', 'Ignorada (repetida)', at('L_webhook', 7, M))
    .node('banco', 'dataStore', 'Postgres: contato, conversa, mensagem', at('L_fila', 5, 60))
    .node('abuso', 'serviceTask', 'Confere anti-abuso e cota da imobiliária', at('L_fila', 6, -40), io(
      'Mensagens do contato no último minuto', 'Dentro ou acima do limite',
      'RF20: mais de 15 por minuto; D066: cota por imobiliária'))
    .node('limite', 'exclusiveGateway', 'Acima do limite?', at('L_fila', 7, -40))
    .node('aviso', 'sendTask', 'Avisa e silencia por 10 min', at('L_fila', 8, -40), io(
      'Contato acima do limite', 'Aviso único; contato em silêncio'))
    .node('fim_silencio', 'endEvent', 'Contato em silêncio', at('L_fila', 9, -40))
    .node('agenda', 'serviceTask', 'Agenda o lote (6 s; máx. 20 s)', at('L_fila', 8, 60), io(
      'Conversa e horário da mensagem', 'Lote agendado; contato novo vai à fila prioritária',
      'RF05 (debounce), RF20 (prioridade do contato novo)'))
    .node('redis', 'dataStore', 'Redis: debounce e filas', at('L_fila', 9, 60, { dx: 20 }))
    .node('fim_fila', 'endEvent', 'Lote na fila; 200 à Meta', at('L_fila', 10, 60))
    .node('nota_200', 'textAnnotation', 'Responde 200 logo depois de gravar. Erro interno: 500, a Meta reenvia e a idempotência evita duplicar.', at('L_webhook', 0, -60))
    .seq('inicio', 'assinatura')
    .seq('assinatura', 'valida')
    .seq('valida', 'fim_401', 'não')
    .seq('valida', 'tipo', 'sim')
    .seq('tipo', 'status', 'status de entrega', vh('tipo', 'status'))
    .seq('tipo', 'eco', 'eco do app', vh('tipo', 'eco'))
    .seq('tipo', 'identifica', 'mensagem do contato')
    .seq('status', 'fim_status')
    .seq('eco', 'eco_mudo')
    .seq('eco_mudo', 'silencia', 'sim')
    .seq('eco_mudo', 'eco_junta', 'não', laco('eco_mudo', 'eco_junta', 55))
    .seq('silencia', 'eco_junta')
    .seq('eco_junta', 'fim_eco')
    .seq('identifica', 'grava')
    .seq('grava', 'repetida')
    .seq('repetida', 'fim_repetida', 'sim')
    .seq('repetida', 'abuso', 'não')
    .seq('abuso', 'limite')
    .seq('limite', 'aviso', 'sim')
    .seq('limite', 'agenda', 'não', vh('limite', 'agenda'))
    .seq('aviso', 'fim_silencio')
    .seq('agenda', 'fim_fila')
    .data('in_corpo', 'assinatura')
    .data('grava', 'banco')
    .data('agenda', 'redis')
    .note('inicio', 'nota_200');
  return d;
}

// ---------------------------------------------------------------------------------------------
// 02 · Portões de atendimento
// ---------------------------------------------------------------------------------------------
function portoes(core) {
  const d = diagramBuilder(core, {
    id: 'P02_portoes',
    name: '02 · Portões de atendimento',
    description: 'O worker reserva o lote e decide se a conversa recebe resposta; áudio vira texto.',
  });
  d.pool('Pool_assistente', 'Assistente Certo', [
    { id: 'L_proc', label: 'Processador (worker)', height: 460 },
    { id: 'L_ia', label: 'Transcrição (API)', height: 140 },
  ]);
  d.node('inicio', 'startEvent', 'Lote vencido na fila', at('L_proc', 0))
    .node('banco', 'dataStore', 'Postgres: mensagens, contato, conversa, imobiliária', at('L_proc', 1, -150))
    .node('reserva', 'serviceTask', 'Reserva o lote (um worker só)', at('L_proc', 1), io(
      'Mensagens não tratadas da conversa', 'Lote reservado', 'D057: reentrega da fila não responde de novo'))
    .node('quem', 'exclusiveGateway', 'Quem escreveu e o quê?', at('L_proc', 2))
    .node('parar', 'sendTask', 'Confirma uma vez e liga o opt-out', at('L_proc', 3, -170), io(
      'PARAR (parar, pare, stop, sair, descadastrar)', 'contact.opted_out_at; confirmação ao hóspede', 'RF21'))
    .node('fim_parar', 'endEvent', 'Saiu (D7)', at('L_proc', 4, -170))
    .node('voltar', 'serviceTask', 'Religa o atendimento', at('L_proc', 3, -85), io(
      'VOLTAR de quem tinha saído', 'Opt-out desfeito; a mensagem segue para resposta'))
    .node('comando', 'serviceTask', 'Trata o comando da equipe (1, 2 ou ajuda)', at('L_proc', 3, 95), io(
      'Mensagem de corretor ou gestor ao número da imobiliária', 'Passagem assumida, visita confirmada ou recusada (SP5, SP6)'))
    .node('fim_comando', 'endEvent', 'Comando tratado', at('L_proc', 4, 95))
    .node('reset', 'serviceTask', 'Fecha a conversa e confirma', at('L_proc', 3, 185), io(
      '/reset de chat do Telegram autorizado', 'Conversa fechada; a próxima abre outra', 'D065: só testes e demonstração'))
    .node('fim_reset', 'endEvent', 'Conversa reiniciada', at('L_proc', 4, 185))
    .node('junta', 'exclusiveGateway', '', at('L_proc', 4))
    .node('portao', 'exclusiveGateway', 'Algum portão fechado?', at('L_proc', 5))
    .node('nota_portoes', 'textAnnotation', 'Ordem: imobiliária pausada; fora de "atendendo" ou "sombra"; opt-out; conversa com humano (muted_until); anti-abuso; canal desligado.', at('L_proc', 5, -175))
    .node('sem_resposta', 'serviceTask', 'Marca o lote como tratado, sem responder', at('L_proc', 6, -95), io(
      'Lote e motivo do portão', 'Mensagens gravadas e tratadas; motivo no log'))
    .node('fim_sem', 'endEvent', 'Sem resposta (D8)', at('L_proc', 7, -95))
    .node('audio', 'exclusiveGateway', 'Tem áudio?', at('L_proc', 6))
    .node('midia', 'dataObject', 'Áudio (mídia da Meta)', at('L_ia', 6))
    .node('transcreve', 'serviceTask', 'Transcreve; o áudio é apagado depois', at('L_ia', 7), io(
      'Áudio baixado da Meta', 'Texto; falha marcada para pedir que escreva', 'API sem uso para treino'))
    .node('junta_audio', 'exclusiveGateway', '', at('L_proc', 8))
    .node('fim_ok', 'endEvent', 'Lote em texto para o motor (SP3)', at('L_proc', 9))
    .seq('inicio', 'reserva')
    .seq('reserva', 'quem')
    .seq('quem', 'parar', 'PARAR', vh('quem', 'parar'))
    .seq('quem', 'voltar', 'VOLTAR', vh('quem', 'voltar'))
    .seq('quem', 'junta', 'hóspede')
    .seq('quem', 'comando', 'equipe', vh('quem', 'comando'))
    .seq('quem', 'reset', '/reset', vh('quem', 'reset'))
    .seq('parar', 'fim_parar')
    .seq('voltar', 'junta', '', hv('voltar', 'junta'))
    .seq('comando', 'fim_comando')
    .seq('reset', 'fim_reset')
    .seq('junta', 'portao')
    .seq('portao', 'sem_resposta', 'sim', vh('portao', 'sem_resposta'))
    .seq('portao', 'audio', 'não')
    .seq('sem_resposta', 'fim_sem')
    .seq('audio', 'transcreve', 'sim', vh('audio', 'transcreve'))
    .seq('audio', 'junta_audio', 'não')
    .seq('transcreve', 'junta_audio', '', hv('transcreve', 'junta_audio'))
    .seq('junta_audio', 'fim_ok')
    .data('banco', 'reserva')
    .data('midia', 'transcreve')
    .note('portao', 'nota_portoes');
  return d;
}

// ---------------------------------------------------------------------------------------------
// 03 · Motor de resposta
// ---------------------------------------------------------------------------------------------
function motor(core) {
  const d = diagramBuilder(core, {
    id: 'P03_motor',
    name: '03 · Motor de resposta',
    description: 'Uma volta da conversa: atalhos, extração pela IA, decisão e busca pelo código, texto por template e validador.',
  });
  d.pool('Pool_assistente', 'Assistente Certo', [
    { id: 'L_motor', label: 'Motor (código)', height: 500 },
    { id: 'L_ia', label: 'IA (extração e frases)', height: 150 },
  ]);
  const R1 = -180, R2 = -90, R3 = 0, R4 = 90, R5 = 180;
  d.node('inicio', 'startEvent', 'Lote em texto', at('L_motor', 0))
    .node('atalho', 'exclusiveGateway', 'Atalho sem IA?', at('L_motor', 1))
    .node('nota_atalho', 'textAnnotation', 'Atalhos: menu numérico, /start, horário de visita, telefone de retorno, pedido de fotos.', at('L_motor', 0, R2 - 10))
    .node('responde_atalho', 'serviceTask', 'Responde pelo atalho (texto fixo)', at('L_motor', 2, R1), io(
      'Dígito, comando, horário ou telefone', 'Texto fixo; estado atualizado', 'Sem IA: nunca escolhe horário nem lê telefone'))
    .node('entrada_ia', 'dataObject', 'Mensagens mascaradas e estado', at('L_ia', 1))
    .node('extrai', 'serviceTask', 'Extrai intenção e dados (JSON com esquema)', at('L_ia', 2), io(
      'Últimas mensagens sem nome e telefone, estado atual', 'Intenção, datas, pessoas, filtros, referência',
      'RF03: JSON fora do esquema nunca chega à decisão'))
    .node('ia_ok', 'exclusiveGateway', 'IA respondeu?', at('L_motor', 3))
    .node('contingencia', 'serviceTask', 'Frase fixa e passagem (IA fora)', at('L_motor', 4, R5), io(
      'Falha do provedor de IA', '"Recebemos sua mensagem; um corretor responde em breve" + passagem llm_unavailable',
      'SPEC seção 7, item 10'))
    .node('estado', 'dataObject', 'Estado da conversa', at('L_motor', 4, R2))
    .node('mescla', 'serviceTask', 'Mescla no estado da conversa', at('L_motor', 4), io(
      'Extração e state_json', 'Estado novo (datas, pessoas, filtros, imóvel em foco)', 'Código, nunca a IA'))
    .node('decide', 'businessRuleTask', 'Decide a próxima ação', at('L_motor', 5), io(
      'Extração, estado, data de hoje, modalidades, região atendida', 'Ação e estado',
      'decision.py; gatilhos de passagem do SPEC seção 7, item 6'))
    .node('acao', 'exclusiveGateway', 'Ação', at('L_motor', 6))
    .node('catalogo', 'dataStore', 'Catálogo aprovado', at('L_motor', 6, R1))
    .node('busca', 'serviceTask', 'Busca, ranking e cálculo (até 3 opções)', at('L_motor', 7, R2), io(
      'Pedido, catálogo aprovado, tarifas, pacotes, bloqueios', 'Opções com estimativa e marcas',
      'RF06, RF07; dados com mais de 24 h: disponibilidade a confirmar'))
    .node('cards', 'serviceTask', 'Monta os cards por template', at('L_motor', 8, R2), io(
      'Opções', 'Cards com valores, datas, códigos e o aviso legal', 'RF08: só o template escreve números'))
    .node('texto', 'serviceTask', 'Monta a resposta por template', at('L_motor', 7), io(
      'Ação (perguntar o que falta, atributo, regra, informação, referência, agradecimento)', 'Texto base',
      'RF09: atributo vazio → vou confirmar com o corretor'))
    .node('fixa', 'serviceTask', 'Resposta fixa (fora do atendimento)', at('L_motor', 7, R4), io(
      'Fora de escopo, fora da região ou modalidade não atendida', 'Texto fixo, sem passagem', 'D055, D079'))
    .node('passagem', 'serviceTask', 'Prepara a passagem e o aviso ao hóspede', at('L_motor', 7, R5), io(
      'Motivo da passagem, estado, horário dos corretores', 'Plano de passagem: motivo, resumo; aviso (fora do horário: quando voltam)',
      'RF10; telefone de retorno no Telegram e no site (D083)'))
    .node('junta_fixa', 'exclusiveGateway', '', at('L_motor', 9, R5))
    .node('junta_texto', 'exclusiveGateway', '', at('L_motor', 9))
    .node('frases', 'serviceTask', 'Escreve frase de abertura e de fechamento', at('L_ia', 10), io(
      'Intenção, quantidade de opções e marcas (sem preço, data nem código)', 'Duas frases curtas'))
    .node('valida', 'serviceTask', 'Valida as frases', at('L_motor', 11), io(
      'Frases da IA', 'Aprovadas ou reprovadas',
      'Sem dígitos, valores por extenso, datas, códigos, confirmado, reservado, desconto, garantido, prometo'))
    .node('nota_valida', 'textAnnotation', 'Reprova dígitos, valores por extenso, datas, códigos e promessas (confirmado, reservado, desconto, garantido).', at('L_motor', 11, R2 - 10))
    .node('passou', 'exclusiveGateway', 'Passou?', at('L_motor', 12))
    .node('frase_fixa', 'serviceTask', 'Usa a frase fixa', at('L_motor', 13, R2), io('Segunda reprovação', 'Frase fixa'))
    .node('junta_fim', 'exclusiveGateway', '', at('L_motor', 14))
    .node('apresenta', 'serviceTask', 'Apresentação e aviso de privacidade', at('L_motor', 15), io(
      'Texto final; é a primeira resposta da conversa?', 'Texto com "assistente virtual" e link do aviso', 'RF02'))
    .node('fim', 'endEvent', 'Resultado: texto, estado e passagem (SP4)', at('L_motor', 16))
    .seq('inicio', 'atalho')
    .seq('atalho', 'responde_atalho', 'sim', vh('atalho', 'responde_atalho'))
    .seq('atalho', 'extrai', 'não', vh('atalho', 'extrai'))
    .seq('responde_atalho', 'junta_fim', '', hv('responde_atalho', 'junta_fim'))
    .seq('extrai', 'ia_ok', '', hv('extrai', 'ia_ok'))
    .seq('ia_ok', 'mescla', 'sim')
    .seq('ia_ok', 'contingencia', 'fora do ar', vh('ia_ok', 'contingencia'))
    .seq('contingencia', 'junta_fixa', '', (c) => {
      const s = c('contingencia'), t = c('junta_fixa'), y = s.b + 22;
      return [{ x: s.cx, y: s.b }, { x: s.cx, y }, { x: t.cx, y }, { x: t.cx, y: t.b }];
    })
    .seq('mescla', 'decide')
    .seq('decide', 'acao')
    .seq('acao', 'busca', 'buscar', vh('acao', 'busca'))
    .seq('acao', 'texto', 'responder')
    .seq('acao', 'fixa', 'fora do atendimento', vh('acao', 'fixa'))
    .seq('acao', 'passagem', 'passagem', vh('acao', 'passagem'))
    .seq('busca', 'cards')
    .seq('cards', 'junta_texto')
    .seq('texto', 'junta_texto')
    .seq('fixa', 'junta_fixa')
    .seq('passagem', 'junta_fixa')
    .seq('junta_fixa', 'junta_fim', '', hv('junta_fixa', 'junta_fim'))
    .seq('junta_texto', 'frases', '', hv('junta_texto', 'frases'))
    .seq('frases', 'valida', '', hv('frases', 'valida'))
    .seq('valida', 'passou')
    .seq('passou', 'junta_texto', 'não (1ª vez)', laco('passou', 'junta_texto', 62))
    .seq('passou', 'frase_fixa', 'não (2ª vez)', vh('passou', 'frase_fixa'))
    .seq('passou', 'junta_fim', 'sim')
    .seq('frase_fixa', 'junta_fim', '', hv('frase_fixa', 'junta_fim'))
    .seq('junta_fim', 'apresenta')
    .seq('apresenta', 'fim')
    .data('entrada_ia', 'extrai')
    .data('mescla', 'estado')
    .data('catalogo', 'busca')
    .note('atalho', 'nota_atalho')
    .note('valida', 'nota_valida');
  return d;
}

// ---------------------------------------------------------------------------------------------
// 04 · Envio e trilha
// ---------------------------------------------------------------------------------------------
function envio(core) {
  const d = diagramBuilder(core, {
    id: 'P04_envio',
    name: '04 · Envio e trilha',
    description: 'Envia a resposta (ou só registra, no modo sombra), grava a trilha encadeada e abre a passagem.',
  });
  d.pool('Pool_assistente', 'Assistente Certo', [{ id: 'L_envio', label: 'Envio (worker)', height: 440 }]);
  d.node('inicio', 'startEvent', 'Resultado do motor', at('L_envio', 0))
    .node('nova', 'exclusiveGateway', 'Chegou mensagem nova enquanto pensava?', at('L_envio', 1))
    .node('descarta', 'serviceTask', 'Descarta esta resposta; o lote é refeito', at('L_envio', 2, -140), io(
      'Mensagem do hóspede mais nova que o lote', 'Nada enviado; nova volta com tudo junto', 'D062'))
    .node('fim_descarta', 'endEvent', 'Resposta substituída', at('L_envio', 3, -140))
    .node('sombra', 'exclusiveGateway', 'Imobiliária em modo sombra?', at('L_envio', 2))
    .node('registra', 'serviceTask', 'Registra a resposta que daria (shadow_response)', at('L_envio', 3, -60), io(
      'Texto e decisão', 'Registro para comparar; nada sai; nenhuma passagem real', 'SPEC seção 11'))
    .node('envia', 'sendTask', 'Envia a resposta pelo canal', at('L_envio', 3, 60), io(
      'Texto, canal e credencial cifrada do número', 'wamid da mensagem enviada'))
    .node('aceito', 'exclusiveGateway', 'Envio aceito?', at('L_envio', 4, 60))
    .node('fim_falha', 'endEvent', 'Erro: lote liberado e retomado pela fila', at('L_envio', 4, 150))
    .node('grava_saida', 'serviceTask', 'Grava a mensagem de saída e o audit_log', at('L_envio', 5, 60), io(
      'Texto, wamid, extração, busca, validador, hash do snapshot', 'Mensagem de saída e evento response_sent',
      'Regra 8 do CLAUDE.md: toda resposta enviada grava audit_log'))
    .node('trilha', 'dataStore', 'audit_log (append-only, hash encadeado)', at('L_envio', 5, 140))
    .node('junta', 'exclusiveGateway', '', at('L_envio', 6))
    .node('persiste', 'serviceTask', 'Grava estado, extração, busca e intenção', at('L_envio', 7), io(
      'Resultado do motor', 'state_json, search_result, intenção'))
    .node('banco', 'dataStore', 'Postgres: conversa, buscas, passagens', at('L_envio', 7, -140))
    .node('tem_passagem', 'exclusiveGateway', 'Passagem nova? (nunca em sombra)', at('L_envio', 8))
    .node('abre', 'serviceTask', 'Abre a passagem e liga o pré-agendamento', at('L_envio', 9, 90), io(
      'Plano de passagem, pré-agendamento de visita', 'Passagem aberta (se não há outra aberta pelo mesmo motivo)', 'D078'))
    .node('fim_passagem', 'endEvent', 'Passagem despachada (SP5)', at('L_envio', 10, 90))
    .node('fim', 'endEvent', 'Volta concluída', at('L_envio', 9, -40))
    .node('nota_status', 'textAnnotation', 'Depois a Meta devolve o status (enviada, entregue, lida, falhou) pelo webhook (SP1).', at('L_envio', 2, 150))
    .seq('inicio', 'nova')
    .seq('nova', 'descarta', 'sim', vh('nova', 'descarta'))
    .seq('nova', 'sombra', 'não')
    .seq('descarta', 'fim_descarta')
    .seq('sombra', 'registra', 'sim', vh('sombra', 'registra'))
    .seq('sombra', 'envia', 'não', vh('sombra', 'envia'))
    .seq('envia', 'aceito')
    .seq('aceito', 'grava_saida', 'sim')
    .seq('aceito', 'fim_falha', 'não')
    .seq('registra', 'junta', '', hv('registra', 'junta'))
    .seq('grava_saida', 'junta', '', hv('grava_saida', 'junta'))
    .seq('junta', 'persiste')
    .seq('persiste', 'tem_passagem')
    .seq('tem_passagem', 'abre', 'sim', vh('tem_passagem', 'abre'))
    .seq('tem_passagem', 'fim', 'não', vh('tem_passagem', 'fim'))
    .seq('abre', 'fim_passagem')
    .data('grava_saida', 'trilha')
    .data('persiste', 'banco')
    .note('envia', 'nota_status');
  return d;
}

// ---------------------------------------------------------------------------------------------
// 05 · Passagem ao corretor e escalonamento
// ---------------------------------------------------------------------------------------------
function passagem(core) {
  const d = diagramBuilder(core, {
    id: 'P05_passagem',
    name: '05 · Passagem ao corretor e escalonamento',
    description: 'Aviso ao corretor da vez, rodízio a cada 10 min, alerta aos 15 min, aviso ao hóspede aos 60 min.',
  });
  d.message('M_aviso', 'Aviso de passagem')
    .message('M_alerta', 'Cópia e alertas ao gestor')
    .message('M_assumiu', 'Passagem assumida');
  d.pool('Pool_assistente', 'Assistente Certo', [
    { id: 'L_worker', label: 'Worker', height: 230 },
    { id: 'L_sched', label: 'Scheduler (a cada 60 s)', height: 380 },
  ]).pool('Pool_imobiliaria', 'Imobiliária', [
    { id: 'L_corretor', label: 'Corretor de plantão', height: 150 },
    { id: 'L_gestor', label: 'Gestor (e operador)', height: 150 },
  ]);
  d.node('inicio', 'startEvent', 'Passagem aberta', at('L_worker', 0))
    .node('horario', 'exclusiveGateway', 'Dentro do horário dos corretores?', at('L_worker', 1))
    .node('fila', 'serviceTask', 'Põe na fila até a abertura do plantão', at('L_worker', 2, -70), io(
      'Horário dos corretores', 'clock_started_at na próxima abertura', 'O hóspede já soube quando voltam (SP3)'))
    .node('abertura', 'intermediateCatchEvent', 'Abertura do plantão', at('L_worker', 3, -70), timerAbstrato())
    .node('junta', 'exclusiveGateway', '', at('L_worker', 4))
    .node('avisa', 'sendTask', 'Avisa o corretor da vez e copia o gestor', at('L_worker', 5), io(
      'Resumo, motivo, imóvel, rodízio do plantão, consentimentos', 'Template de aviso; "responda 1 para assumir"',
      'RF29: sem consentimento registrado, ninguém recebe'))
    .node('assumiu', 'intermediateCatchEvent', 'Assumida: 1, painel ou eco', at('L_worker', 6), msg('M_assumiu'))
    .node('silencia', 'serviceTask', 'Silencia a conversa por 24 h', at('L_worker', 7), io(
      'Quem assumiu, por onde', 'Passagem assumida; muted_until = agora + 24 h; status humano', 'RF11'))
    .node('fim', 'endEvent', 'Passagem assumida (SP7)', at('L_worker', 8))
    .seq('inicio', 'horario')
    .seq('horario', 'fila', 'não', vh('horario', 'fila'))
    .seq('horario', 'junta', 'sim')
    .seq('fila', 'abertura')
    .seq('abertura', 'junta', '', hv('abertura', 'junta'))
    .seq('junta', 'avisa')
    .seq('avisa', 'assumiu')
    .seq('assumiu', 'silencia')
    .seq('silencia', 'fim');

  d.node('ciclo', 'startEvent', 'Ciclo do escalonamento', at('L_sched', 0, -60), timer('cycle', 'R/PT60S'))
    .node('mede', 'serviceTask', 'Mede o tempo sem assumir (cada passagem aberta)', at('L_sched', 1, -60), {
      ...io('Passagens abertas, horário dos corretores', 'Minutos comerciais desde o aviso', 'RF12: fora do horário o relógio para'),
      marker: 'parallelMultiInstance',
    })
    .node('tempo', 'inclusiveGateway', 'Que prazo venceu?', at('L_sched', 2, -60))
    .node('proximo', 'sendTask', 'Passa ao próximo corretor do rodízio', at('L_sched', 3, -150), io(
      'A cada 10 min sem assumir', 'Aviso ao próximo de plantão'))
    .node('alerta', 'sendTask', 'Alerta o gestor e o operador', at('L_sched', 3, -60), io(
      'Aos 15 min, uma vez', 'Alerta com o resumo (WhatsApp ao gestor, e-mail ao operador)'))
    .node('espera', 'sendTask', 'Avisa o hóspede da demora', at('L_sched', 3, 30), io(
      'Aos 60 min, uma vez', '"Nossos corretores estão com muitos atendimentos…" com previsão e telefone',
      'WhatsApp: só dentro da janela de 24 h'))
    .node('nada', 'endEvent', 'Nenhum prazo vencido', at('L_sched', 3, 120))
    .node('junta_ciclo', 'inclusiveGateway', '', at('L_sched', 4, -60))
    .node('fim_ciclo', 'endEvent', 'Ciclo concluído', at('L_sched', 4, -60, { dx: 75 }))
    .seq('ciclo', 'mede')
    .seq('mede', 'tempo')
    .seq('tempo', 'proximo', '10, 20, 30… min', vh('tempo', 'proximo'))
    .seq('tempo', 'alerta', '15 min')
    .seq('tempo', 'espera', '60 min', vh('tempo', 'espera'))
    .seq('tempo', 'nada', 'nenhum', vh('tempo', 'nada'))
    .seq('proximo', 'junta_ciclo', '', hv('proximo', 'junta_ciclo'))
    .seq('alerta', 'junta_ciclo')
    .seq('espera', 'junta_ciclo', '', hv('espera', 'junta_ciclo'))
    .seq('junta_ciclo', 'fim_ciclo');

  d.node('c_aviso', 'startEvent', 'Aviso de passagem', at('L_corretor', 5), msg('M_aviso'))
    .node('c_assume', 'userTask', 'Responde 1 ou clica Assumir no painel', at('L_corretor', 6), io(
      'Aviso com o resumo', '"1" ou clique; se já assumida por outro, recebe o aviso'))
    .node('c_fim', 'endEvent', 'Assumiu', at('L_corretor', 7))
    .node('g_aviso', 'startEvent', 'Cópia ou alerta', at('L_gestor', 5, 0, { dx: -60 }), msg('M_alerta'))
    .node('g_painel', 'userTask', 'Assume pelo painel ou cobra a equipe', at('L_gestor', 6), io(
      'Cópia do aviso, alerta de 15 min', 'Passagem assumida pelo painel'))
    .node('g_fim', 'endEvent', 'Acompanhou', at('L_gestor', 7))
    .seq('c_aviso', 'c_assume')
    .seq('c_assume', 'c_fim')
    .seq('g_aviso', 'g_painel')
    .seq('g_painel', 'g_fim')
    .msg('avisa', 'c_aviso', 'aviso')
    .msg('avisa', 'g_aviso', 'cópia', (c) => {
      const s = c('avisa'), t = c('g_aviso');
      return [{ x: t.cx, y: s.b }, { x: t.cx, y: t.t }];
    })
    .msg('proximo', 'c_aviso', 'próximo da vez', (c) => {
      const s = c('proximo'), t = c('c_aviso'), x = t.l - 20;
      return [{ x: s.r, y: s.cy - 22 }, { x, y: s.cy - 22 }, { x, y: t.cy }, { x: t.l, y: t.cy }];
    })
    .msg('alerta', 'g_aviso', 'alerta 15 min', (c) => {
      const s = c('alerta'), t = c('g_aviso'), x = t.l - 45;
      return [{ x: s.r, y: s.cy + 30 }, { x, y: s.cy + 30 }, { x, y: t.cy }, { x: t.l, y: t.cy }];
    })
    .msg('c_assume', 'assumiu', '1 / painel')
    .msg('g_painel', 'assumiu', 'painel', (c) => {
      const s = c('g_painel'), t = c('assumiu'), a = c('c_assume'), x = a.r + 45, y = a.t - 30;
      return [{ x: s.r, y: s.cy }, { x, y: s.cy }, { x, y }, { x: t.cx + 12, y }, { x: t.cx + 12, y: t.b - 2 }];
    });
  return d;
}

// ---------------------------------------------------------------------------------------------
// 06 · Visita
// ---------------------------------------------------------------------------------------------
function visita(core) {
  const d = diagramBuilder(core, {
    id: 'P06_visita',
    name: '06 · Visita (pré-agendamento)',
    description: 'Oferta de horários livres, escolha do hóspede, confirmação ou recusa do corretor, nova oferta e vencimento.',
  });
  d.message('M_escolha', 'Horário escolhido pelo hóspede')
    .message('M_hold', 'Aviso do pré-agendamento')
    .message('M_confirma', 'Corretor confirma a visita')
    .message('M_recusa', 'Corretor recusa o horário')
    .message('M_combinar', 'Combinar a visita com o hóspede');
  d.pool('Pool_assistente', 'Assistente Certo', [
    { id: 'L_agenda', label: 'Conversa e agenda (worker)', height: 380 },
    { id: 'L_sched', label: 'Scheduler (a cada 5 min)', height: 120 },
  ]).pool('Pool_imobiliaria', 'Imobiliária', [
    { id: 'L_corretor', label: 'Corretor', height: 230 },
    { id: 'L_gestor', label: 'Gestor', height: 130 },
  ]);
  d.node('inicio', 'startEvent', 'Pedido de visita com imóvel em foco', at('L_agenda', 0))
    .node('junta', 'exclusiveGateway', '', at('L_agenda', 1))
    .node('agendas', 'dataStore', 'Agenda interna e Google Agenda', at('L_agenda', 2, -140))
    .node('livres', 'serviceTask', 'Busca horários livres de verdade', at('L_agenda', 2), io(
      'Agenda interna, free/busy do Google, horários recusados', 'Até 3 horários livres',
      'Google fora do ar: cai na agenda interna'))
    .node('ha', 'exclusiveGateway', 'Há horário livre?', at('L_agenda', 3))
    .node('oferece', 'sendTask', 'Oferece até 3 horários', at('L_agenda', 4), io('Horários livres', '"1) qui 17/12 às 10h, 2) …"'))
    .node('escolhe', 'intermediateCatchEvent', 'Hóspede escolhe (lido sem IA)', at('L_agenda', 5), msg('M_escolha'))
    .node('hold', 'serviceTask', 'Pré-agenda e liga à passagem', at('L_agenda', 6), io(
      'Horário escolhido', 'Pré-agendamento (hold) ligado à passagem de visita', 'D085: o assistente nunca confirma sozinho'))
    .node('aguarda', 'eventBasedGateway', 'Aguarda o corretor', at('L_agenda', 7))
    .node('confirmou', 'intermediateCatchEvent', 'Corretor confirma', at('L_agenda', 8, -120, { dx: -45 }), msg('M_confirma'))
    .node('confirma', 'serviceTask', 'Confirma e cria o evento no Google Agenda', at('L_agenda', 9, -120), io(
      'Pré-agendamento, corretor', 'Visita confirmada; evento externo, se conectado'))
    .node('avisa_hospede', 'sendTask', 'Avisa o hóspede da visita confirmada', at('L_agenda', 10, -120), io(
      'Visita confirmada', 'Mensagem ao hóspede', 'WhatsApp: só dentro da janela de 24 h, senão o painel avisa o corretor'))
    .node('fim_confirmada', 'endEvent', 'Visita confirmada', at('L_agenda', 11, -120))
    .node('recusou', 'intermediateCatchEvent', 'Corretor recusa o horário', at('L_agenda', 8, 0, { dx: 45 }), msg('M_recusa'))
    .node('libera', 'serviceTask', 'Libera o horário (e o evento externo)', at('L_agenda', 9, 0, { dx: 20 }), io(
      'Pré-agendamento recusado', 'Horário livre de novo'))
    .node('reoferta', 'exclusiveGateway', 'Ainda pode reoferecer?', at('L_agenda', 10))
    .node('nota_reoferta', 'textAnnotation', 'Até max_reoffers (padrão 2) por passagem, com horário livre e janela para escrever ao hóspede.', at('L_agenda', 12, 0))
    .node('junta_combina', 'exclusiveGateway', '', at('L_agenda', 11, 100))
    .node('combina', 'sendTask', 'A equipe combina direto; avisa o gestor', at('L_agenda', 12, 100), io(
      'Sem horário, limite de reofertas ou sem janela', 'Aviso ao gestor'))
    .node('fim_combinar', 'endEvent', 'Combinar com a equipe', at('L_agenda', 13, 100))
    .node('vence', 'intermediateCatchEvent', 'Pré-agendamento vence sem resposta', at('L_sched', 8, 0, { dx: -110 }), timerAbstrato())
    .node('expira', 'serviceTask', 'Marca como vencido', at('L_sched', 9, 0, { dx: 20 }), io('Hold vencido', 'Pré-agendamento expirado'))
    .node('fim_vencido', 'endEvent', 'Visita vencida', at('L_sched', 10, 0, { dx: 20 }))
    .seq('inicio', 'junta')
    .seq('junta', 'livres')
    .seq('livres', 'ha')
    .seq('ha', 'oferece', 'sim')
    .seq('ha', 'junta_combina', 'não', (c) => {
      const s = c('ha'), t = c('junta_combina'), y = t.cy + 50;
      return [{ x: s.cx, y: s.b }, { x: s.cx, y }, { x: t.cx, y }, { x: t.cx, y: t.b }];
    })
    .seq('junta_combina', 'combina')
    .seq('oferece', 'escolhe')
    .seq('escolhe', 'hold')
    .seq('hold', 'aguarda')
    .seq('aguarda', 'confirmou', '', vh('aguarda', 'confirmou'))
    .seq('aguarda', 'recusou')
    .seq('aguarda', 'vence', '', vh('aguarda', 'vence'))
    .seq('confirmou', 'confirma')
    .seq('confirma', 'avisa_hospede')
    .seq('avisa_hospede', 'fim_confirmada')
    .seq('recusou', 'libera')
    .seq('libera', 'reoferta')
    .seq('reoferta', 'junta', 'sim', laco('reoferta', 'junta', -58))
    .seq('reoferta', 'junta_combina', 'não', vh('reoferta', 'junta_combina'))
    .seq('combina', 'fim_combinar')
    .seq('vence', 'expira')
    .seq('expira', 'fim_vencido')
    .data('agendas', 'livres')
    .note('reoferta', 'nota_reoferta');

  d.node('c_aviso', 'startEvent', 'Aviso com o horário pré-agendado', at('L_corretor', 6), msg('M_hold'))
    .node('c_pode', 'exclusiveGateway', 'Pode no horário?', at('L_corretor', 7))
    .node('c_confirma', 'userTask', 'Responde 1 ou confirma no painel', at('L_corretor', 8, -55, { dx: -45 }), io('Horário', '"1" ou Confirmar'))
    .node('c_recusa', 'userTask', 'Responde 2 ou pede outro horário', at('L_corretor', 8, 55, { dx: 45 }), io('Horário', '"2" ou Outro horário no painel'))
    .node('c_junta', 'exclusiveGateway', '', at('L_corretor', 9, 0, { dx: 40 }))
    .node('c_fim', 'endEvent', 'Respondeu', at('L_corretor', 10))
    .node('g_aviso', 'startEvent', 'Aviso: combinar com o hóspede', at('L_gestor', 12), msg('M_combinar'))
    .node('g_combina', 'manualTask', 'Combina a visita com o hóspede', at('L_gestor', 13), io('Aviso ao gestor', 'Visita combinada fora do sistema'))
    .node('g_fim', 'endEvent', 'Combinado', at('L_gestor', 14))
    .seq('c_aviso', 'c_pode')
    .seq('c_pode', 'c_confirma', 'sim', vh('c_pode', 'c_confirma'))
    .seq('c_pode', 'c_recusa', 'não', vh('c_pode', 'c_recusa'))
    .seq('c_confirma', 'c_junta', '', hv('c_confirma', 'c_junta'))
    .seq('c_recusa', 'c_junta', '', hv('c_recusa', 'c_junta'))
    .seq('c_junta', 'c_fim')
    .seq('g_aviso', 'g_combina')
    .seq('g_combina', 'g_fim')
    .msg('hold', 'c_aviso', 'aviso com o horário')
    .msg('c_confirma', 'confirmou', '1')
    .msg('c_recusa', 'recusou', '2')
    .msg('combina', 'g_aviso', 'combinar');
  return d;
}

// ---------------------------------------------------------------------------------------------
// 07 · Atendimento humano, devolução e desfecho
// ---------------------------------------------------------------------------------------------
function atendimentoHumano(core) {
  const d = diagramBuilder(core, {
    id: 'P07_atendimento_humano',
    name: '07 · Atendimento humano, devolução e desfecho',
    description: 'A equipe atende pelo app; o assistente fica em silêncio até a devolução ou o fim do prazo; o desfecho é marcado no painel.',
  });
  d.message('M_hospede', 'Mensagem do hóspede')
    .message('M_devolve', 'Conversa devolvida ao assistente');
  d.pool('Pool_assistente', 'Assistente Certo', [{ id: 'L_conversa', label: 'Conversa (worker)', height: 340 }])
    .pool('Pool_imobiliaria', 'Imobiliária', [
      { id: 'L_corretor', label: 'Corretor que assumiu', height: 260 },
      { id: 'L_gestor', label: 'Gestor', height: 240 },
    ]);
  d.node('inicio', 'startEvent', 'Passagem assumida', at('L_conversa', 0))
    .node('silencio', 'serviceTask', 'Conversa em silêncio (muted_until)', at('L_conversa', 1), io(
      'Passagem assumida', 'Assistente não responde esta conversa', 'Só esta conversa; a imobiliária segue atendida'))
    .node('junta', 'exclusiveGateway', '', at('L_conversa', 2))
    .node('enquanto', 'eventBasedGateway', 'Enquanto em silêncio', at('L_conversa', 3))
    .node('msg_hospede', 'intermediateCatchEvent', 'Mensagem do hóspede', at('L_conversa', 4, -100), msg('M_hospede'))
    .node('guarda', 'serviceTask', 'Grava sem responder', at('L_conversa', 5, -100), io(
      'Mensagem do hóspede', 'Mensagem tratada sem resposta (portão "conversa com humano")'))
    .node('devolvida', 'intermediateCatchEvent', 'Gestor devolve pelo painel', at('L_conversa', 5, 100), msg('M_devolve'))
    .node('prazo', 'intermediateCatchEvent', 'Vence o silêncio', at('L_conversa', 4, 0), timer('duration', 'PT24H'))
    .node('nota_prazo', 'textAnnotation', '24 h ao assumir por 1 ou painel; prazo da imobiliária (30 min a 24 h) no eco. Vale mesmo com o corretor ainda conversando pelo app.', at('L_conversa', 2, 100))
    .node('junta_volta', 'exclusiveGateway', '', at('L_conversa', 6))
    .node('volta', 'serviceTask', 'O assistente volta a responder', at('L_conversa', 7), io(
      'Fim do silêncio', 'Próxima mensagem do hóspede vai ao motor (SP2, SP3)'))
    .node('fim', 'endEvent', 'Conversa com o assistente', at('L_conversa', 8))
    .seq('inicio', 'silencio')
    .seq('silencio', 'junta')
    .seq('junta', 'enquanto')
    .seq('enquanto', 'msg_hospede', '', vh('enquanto', 'msg_hospede'))
    .seq('enquanto', 'devolvida', '', vh('enquanto', 'devolvida'))
    .seq('enquanto', 'prazo')
    .seq('msg_hospede', 'guarda')
    .seq('guarda', 'junta', '', laco('guarda', 'junta', -50))
    .seq('devolvida', 'junta_volta', '', hv('devolvida', 'junta_volta'))
    .seq('prazo', 'junta_volta')
    .seq('junta_volta', 'volta')
    .seq('volta', 'fim')
    .note('prazo', 'nota_prazo');

  d.node('c_inicio', 'startEvent', 'Assumiu a passagem', at('L_corretor', 0))
    .node('c_atende', 'manualTask', 'Atende pelo app WhatsApp Business', at('L_corretor', 1), io(
      'Resumo da passagem, conversa', 'Reserva, visita, proposta ou recusa (fora do sistema)'))
    .node('c_marca', 'userTask', 'Marca o desfecho no painel', at('L_corretor', 2), io(
      'Resultado do atendimento', 'outcome: won, lost ou pending', 'RF17: quem assumiu ou o gestor'))
    .node('desfechos', 'dataStore', 'Passagens: desfecho e status', at('L_corretor', 2, -100, { dx: 90 }))
    .node('c_qual', 'exclusiveGateway', 'Desfecho', at('L_corretor', 3))
    .node('c_fechou', 'endEvent', 'Fechou (D3)', at('L_corretor', 4, -80))
    .node('c_perdeu', 'endEvent', 'Perdeu (D4)', at('L_corretor', 4, 0))
    .node('c_pendente', 'endEvent', 'Pendente (D5)', at('L_corretor', 4, 80))
    .seq('c_inicio', 'c_atende')
    .seq('c_atende', 'c_marca')
    .seq('c_marca', 'c_qual')
    .seq('c_qual', 'c_fechou', 'fechou')
    .seq('c_qual', 'c_perdeu', 'perdeu')
    .seq('c_qual', 'c_pendente', 'pendente')
    .data('c_marca', 'desfechos');

  d.node('g_inicio', 'startEvent', 'Acompanha as passagens', at('L_gestor', 0))
    .node('g_precisa', 'exclusiveGateway', 'O que precisa?', at('L_gestor', 1))
    .node('g_devolve', 'userTask', 'Devolve a conversa ao assistente', at('L_gestor', 2, -55), io(
      'Conversa em silêncio', 'Silêncio encerrado antes do prazo', 'D087'))
    .node('g_marca', 'userTask', 'Marca o desfecho que faltou', at('L_gestor', 2, 55), io(
      'Passagens sem desfecho', 'Desfecho registrado', 'RF17, RF18'))
    .node('g_junta', 'exclusiveGateway', '', at('L_gestor', 3))
    .node('g_fim', 'endEvent', 'Acompanhou', at('L_gestor', 4))
    .seq('g_inicio', 'g_precisa')
    .seq('g_precisa', 'g_devolve', 'devolver')
    .seq('g_precisa', 'g_marca', 'desfecho')
    .seq('g_devolve', 'g_junta')
    .seq('g_marca', 'g_junta')
    .seq('g_junta', 'g_fim')
    .msg('g_devolve', 'devolvida', 'devolve', (c) => {
      const s = c('g_devolve'), t = c('devolvida'), x = s.cx + 30, y = s.t - 17;
      return [{ x, y: s.t }, { x, y }, { x: t.cx, y }, { x: t.cx, y: t.b }];
    })
    .data('g_marca', 'desfechos');
  return d;
}

// ---------------------------------------------------------------------------------------------
// 08 · Conversa parada (esquecida) e retenção
// ---------------------------------------------------------------------------------------------
function conversaParada(core) {
  const d = diagramBuilder(core, {
    id: 'P08_conversa_parada',
    name: '08 · Conversa parada (esquecida) e retenção',
    description: 'O hóspede teve a resposta e não escreveu mais: o que acontece com a conversa e com os dados.',
  });
  d.message('M_volta', 'Hóspede volta a escrever')
    .message('M_titular', 'Pedido do titular');
  d.pool('Pool_assistente', 'Assistente Certo', [
    { id: 'L_conversa', label: 'Conversa', height: 270 },
    { id: 'L_retencao', label: 'Scheduler: retenção diária', height: 260 },
    { id: 'L_painel', label: 'Painel (app)', height: 130 },
  ]).pool('Pool_imobiliaria', 'Imobiliária', [{ id: 'L_gestor', label: 'Gestor', height: 130 }]);

  d.node('inicio', 'startEvent', 'Última resposta enviada', at('L_conversa', 0))
    .node('espera', 'eventBasedGateway', 'Hóspede escreve de novo?', at('L_conversa', 1))
    .node('volta_cedo', 'intermediateCatchEvent', 'Volta a escrever em até 24 h', at('L_conversa', 2, -80), msg('M_volta'))
    .node('fim_cedo', 'endEvent', 'Mesma conversa, com o estado salvo (SP1)', at('L_conversa', 3, -80))
    .node('janela', 'intermediateCatchEvent', '24 h sem mensagem do hóspede', at('L_conversa', 2, 40), timer('duration', 'PT24H'))
    .node('fecha_janela', 'serviceTask', 'Janela de 24 h fecha (só template)', at('L_conversa', 3, 40), io(
      'Hora da última mensagem do hóspede', 'Nenhuma mensagem ativa; o assistente não puxa conversa',
      'Mensagem ativa exige consentimento e template aprovado'))
    .node('espera_longa', 'eventBasedGateway', 'Ainda pode voltar', at('L_conversa', 4, 40))
    .node('volta_tarde', 'intermediateCatchEvent', 'Volta a escrever depois', at('L_conversa', 5, -40), msg('M_volta'))
    .node('fim_tarde', 'endEvent', 'Mesma conversa; datas vencidas descartadas (SP1)', at('L_conversa', 6, -40))
    .node('prazo', 'intermediateCatchEvent', 'RETENTION_DAYS sem atividade (padrão 180)', at('L_conversa', 5, 80), timer('duration', 'P180D'))
    .node('fim_parada', 'endEvent', 'Conversa parada: entra na retenção (D1, D2)', at('L_conversa', 6, 80))
    .node('nota_medida', 'textAnnotation', 'Nenhum registro de "fim": sem passagem, o produto não mede quem parou de responder (ANALISE.md, item 8).', at('L_conversa', 7, 80))
    .seq('inicio', 'espera')
    .seq('espera', 'volta_cedo')
    .seq('espera', 'janela')
    .seq('volta_cedo', 'fim_cedo')
    .seq('janela', 'fecha_janela')
    .seq('fecha_janela', 'espera_longa')
    .seq('espera_longa', 'volta_tarde')
    .seq('espera_longa', 'prazo')
    .seq('volta_tarde', 'fim_tarde')
    .seq('prazo', 'fim_parada')
    .note('nota_medida', 'fim_parada');

  d.node('r_inicio', 'startEvent', 'Todo dia, de madrugada', at('L_retencao', 0), timer('cycle', 'R/P1D'))
    .node('r_busca', 'serviceTask', 'Acha contatos vencidos (por imobiliária)', at('L_retencao', 1), {
      ...io('Última atividade das conversas', 'Contatos vencidos', 'Papel da aplicação, com RLS'),
      marker: 'parallelMultiInstance',
    })
    .node('r_aberta', 'exclusiveGateway', 'Passagem aberta ou assumida?', at('L_retencao', 2))
    .node('r_mantem', 'endEvent', 'Mantém o contato (disputa aberta)', at('L_retencao', 3, -90))
    .node('r_parar', 'exclusiveGateway', 'Pediu PARAR?', at('L_retencao', 3, 20))
    .node('r_so_tel', 'serviceTask', 'Anonimiza e guarda só o telefone', at('L_retencao', 4, -55), io(
      'Contato com opt-out', 'Telefone mantido para o PARAR continuar valendo', 'D048'))
    .node('r_tudo', 'serviceTask', 'Anonimiza nome, telefone e texto', at('L_retencao', 4, 85), io(
      'Contato e mensagens', 'Contato anonimizado (anonymized_at); texto mascarado'))
    .node('r_junta', 'exclusiveGateway', '', at('L_retencao', 5, 20))
    .node('r_trilha', 'serviceTask', 'Registra na trilha', at('L_retencao', 6, 20), io(
      'Contagens por imobiliária', 'Evento na trilha, sem telefone'))
    .node('r_fim', 'endEvent', 'Contato anonimizado (D9)', at('L_retencao', 7, 20))
    .seq('r_inicio', 'r_busca')
    .seq('r_busca', 'r_aberta')
    .seq('r_aberta', 'r_mantem', 'sim')
    .seq('r_aberta', 'r_parar', 'não')
    .seq('r_parar', 'r_so_tel', 'sim')
    .seq('r_parar', 'r_tudo', 'não')
    .seq('r_so_tel', 'r_junta')
    .seq('r_tudo', 'r_junta')
    .seq('r_junta', 'r_trilha')
    .seq('r_trilha', 'r_fim');

  d.node('t_inicio', 'startEvent', 'Pedido do titular registrado', at('L_painel', 1), msg('M_titular'))
    .node('t_apaga', 'serviceTask', 'Apaga os dados e registra a eliminação', at('L_painel', 2), io(
      'Telefone do titular', 'Dados apagados; audit_log fica sem dado pessoal', 'RF21; replay_erasures depois de restaurar backup'))
    .node('t_fim', 'endEvent', 'Dados apagados (D10)', at('L_painel', 3))
    .node('g_inicio', 'startEvent', 'Titular pede exclusão', at('L_gestor', 0))
    .node('g_pede', 'userTask', 'Executa a exclusão em Titulares', at('L_gestor', 1), io(
      'Telefone do titular', 'Pedido de exclusão'))
    .node('g_fim', 'endEvent', 'Pedido feito', at('L_gestor', 2))
    .seq('t_inicio', 't_apaga')
    .seq('t_apaga', 't_fim')
    .seq('g_inicio', 'g_pede')
    .seq('g_pede', 'g_fim')
    .msg('g_pede', 't_inicio', 'exclusão');
  return d;
}

export const MODELOS = {
  '00-atendimento-ponta-a-ponta.bpmn': pontaAPonta,
  '01-recepcao-da-mensagem.bpmn': recepcao,
  '02-portoes-de-atendimento.bpmn': portoes,
  '03-motor-de-resposta.bpmn': motor,
  '04-envio-e-trilha.bpmn': envio,
  '05-passagem-e-escalonamento.bpmn': passagem,
  '06-visita.bpmn': visita,
  '07-atendimento-humano-e-desfecho.bpmn': atendimentoHumano,
  '08-conversa-parada-e-retencao.bpmn': conversaParada,
};
