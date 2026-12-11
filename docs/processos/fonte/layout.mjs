// Montagem dos diagramas sobre a biblioteca danzeroum/bpmn (@buildtovalue/core).
// Layout por colunas e raias: cada nó diz a raia, a coluna e um deslocamento vertical; a
// geometria (pools, raias, bounds) sai daqui e o XML com DI sai do BpmnXmlConverter da biblioteca.

const COL = 175; // distância entre centros de coluna
const POOL_HEAD = 30; // faixa do nome do pool
const LANE_HEAD = 30; // faixa do nome da raia
const LEFT = POOL_HEAD + LANE_HEAD + 80; // centro da coluna 0

const SIZES = {
  startEvent: [36, 36], endEvent: [36, 36], intermediateCatchEvent: [36, 36],
  intermediateThrowEvent: [36, 36], boundaryEvent: [36, 36],
  exclusiveGateway: [50, 50], parallelGateway: [50, 50], eventBasedGateway: [50, 50],
  inclusiveGateway: [50, 50],
  subProcess: [150, 84], callActivity: [150, 84], dataObject: [36, 50], dataStore: [50, 50], textAnnotation: [170, 64],
};

export function diagramBuilder(core, { id, name, description }) {
  const { createDiagram, createNode, createEdge } = core;
  const pools = []; // { id, label, lanes: [{ id, label, height }], height }
  const nodes = []; // specs
  const edges = [];
  const messages = []; // { id, name }: mensagens nomeadas (bpmn:message)

  const api = {
    pool(poolId, label, lanes) {
      pools.push({ id: poolId, label, lanes });
      return api;
    },
    node(nodeId, type, label, where, properties = {}) {
      nodes.push({ id: nodeId, type, label, ...where, properties });
      return api;
    },
    // `via(caixa)` devolve a rota completa (ponto na borda da origem, dobras, ponto na borda do destino);
    // `caixa(id)` dá {cx, cy, l, r, t, b}. Sem `via`, a biblioteca roteia sozinha.
    seq(source, target, label, via) { edges.push({ type: 'sequenceFlow', source, target, label, via }); return api; },
    msg(source, target, label, via) { edges.push({ type: 'messageFlow', source, target, label, via }); return api; },
    data(source, target) { edges.push({ type: 'dataAssociation', source, target }); return api; },
    note(source, target) { edges.push({ type: 'association', source, target }); return api; },
    message(messageId, name) { messages.push({ id: messageId, name }); return api; },
    build,
  };

  function laneBox(laneId) {
    let y = 0;
    for (const pool of pools) {
      for (const lane of pool.lanes) {
        if (lane.id === laneId) return { pool, lane, top: y, height: lane.height };
        y += lane.height;
      }
      y += 30; // espaço entre pools
    }
    throw new Error(`raia desconhecida: ${laneId}`);
  }

  function build() {
    const diagram = createDiagram({ id, name, description, createdBy: 'assistente-certo' });
    diagram.version.semanticVersion = '1.0.0';
    diagram.version.changeSummary = 'Arquitetura de processos em níveis (docs/processos/CATALOGO.md, D095)';
    if (messages.length) {
      diagram.definitions = { messages: [...messages], signals: [], errors: [], escalations: [] };
    }
    const placed = {};
    let maxRight = 0;
    for (const spec of nodes) {
      const [w, h] = spec.size ?? SIZES[spec.type] ?? [130, 72];
      const box = laneBox(spec.lane);
      const cx = LEFT + spec.col * COL + (spec.dx ?? 0);
      const cy = box.top + box.height / 2 + (spec.dy ?? 0);
      const node = createNode({
        id: spec.id, type: spec.type, label: spec.label,
        x: Math.round(cx - w / 2), y: Math.round(cy - h / 2), width: w, height: h,
        properties: spec.properties, createdBy: 'assistente-certo',
      });
      placed[spec.id] = { node, lane: spec.lane };
      maxRight = Math.max(maxRight, cx + w / 2);
    }
    const width = Math.max(900, maxRight + 60);
    let y = 0;
    for (const pool of pools) {
      const height = pool.lanes.reduce((sum, lane) => sum + lane.height, 0);
      const poolNode = createNode({
        id: pool.id, type: 'pool', label: pool.label, x: 0, y, width, height,
        properties: {}, createdBy: 'assistente-certo',
      });
      diagram.nodes[poolNode.id] = poolNode;
      let laneY = y;
      for (const lane of pool.lanes) {
        if (lane.label !== null) {
          const refs = Object.values(placed)
            .filter((p) => p.lane === lane.id && !['textAnnotation', 'dataObject', 'dataStore'].includes(p.node.type))
            .map((p) => p.node.id);
          const laneNode = createNode({
            id: lane.id, type: 'lane', label: lane.label, x: POOL_HEAD, y: laneY,
            width: width - POOL_HEAD, height: lane.height,
            properties: { flowNodeRefs: refs }, createdBy: 'assistente-certo',
          });
          diagram.nodes[laneNode.id] = laneNode;
        }
        laneY += lane.height;
      }
      y += height + 30;
    }
    for (const { node } of Object.values(placed)) diagram.nodes[node.id] = node;
    const caixa = (nodeId) => {
      const n = diagram.nodes[nodeId];
      return { cx: n.x + n.width / 2, cy: n.y + n.height / 2, l: n.x, r: n.x + n.width, t: n.y, b: n.y + n.height };
    };
    edges.forEach((spec, index) => {
      for (const end of [spec.source, spec.target]) {
        if (!diagram.nodes[end]) throw new Error(`${id}: fluxo com ponta desconhecida ${end}`);
      }
      const edge = createEdge({
        id: `${id}_f${index + 1}`, type: spec.type, sourceId: spec.source, targetId: spec.target,
        ...(spec.label ? { label: spec.label } : {}), createdBy: 'assistente-certo',
        ...(spec.via ? { waypoints: spec.via(caixa) } : {}),
      });
      diagram.edges[edge.id] = edge;
    });
    return diagram;
  }

  return api;
}

/** Atalhos de posição: raia, coluna e deslocamentos. */
export const at = (lane, col, dy = 0, extra = {}) => ({ lane, col, dy, ...extra });

/** Propriedades de documentação de uma atividade (viram bpmnr:property no XML). */
export const io = (entradas, saidas, regra) => ({
  entradas, saidas, ...(regra ? { regra } : {}),
});

/** Caixa [+] que chama o processo do nível abaixo (call activity com o código no calledElement). */
export const chama = (codigo, entradas, saidas, regra) => ({
  calledElement: codigo, ...io(entradas, saidas, regra),
});

/** Tarefa de regra ligada a uma tabela de decisão DMN (decisionRef = código da tabela). */
export const regra = (dmn, entradas, saidas, nota) => ({
  decisionRef: dmn, ...io(entradas, saidas, nota),
});

/** Evento de mensagem que referencia uma mensagem nomeada. */
export const msg = (ref) => ({ eventDefinition: 'message', eventDefinitionRef: ref });

/** Evento de tempo: duração (PT10M), data ou ciclo (R/PT60S), em ISO 8601. */
export const timer = (kind, expression) => ({ eventDefinition: 'timer', timer: { kind, expression } });
// Timer sem expressão fixa (o prazo vem da configuração ou do horário da imobiliária): fica abstrato.
export const timerAbstrato = () => ({ eventDefinition: 'timer' });
