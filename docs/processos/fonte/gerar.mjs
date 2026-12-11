// Gera a arquitetura de processos em docs/processos (D093, D095) a partir do catálogo, com a
// biblioteca danzeroum/bpmn (@buildtovalue/core, lint, soundness e dmn). Uso (README.md):
//   BPMN_LIB=/caminho/para/danzeroum-bpmn node docs/processos/fonte/gerar.mjs
// Para cada processo do catálogo grava o .bpmn (ou o .dmn) na pasta do seu bloco, confere ida e
// volta do XML, validação, lint e soundness, e confere a navegação entre níveis: toda caixa [+]
// chama um processo do catálogo, toda tarefa de regra aponta para uma tabela, e todo filho do
// catálogo é alcançado pelo pai. Escreve também docs/processos/CATALOGO.md.
// Grava docs/processos/contrato.json com a assinatura do parametros.json usado (D098): o teste de
// coerência confere que os desenhos foram gerados com os números atuais do código.
// Sai com código 1 se houver erro.
import { mkdirSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

import { MODELOS_ARQUITETURA } from './arquitetura.mjs';
import { CATALOGO, NIVEIS, caminho, porCodigo } from './catalogo.mjs';
import { DECISOES } from './decisoes.mjs';
import { MODELOS } from './modelos.mjs';
import { ASSINATURA } from './parametros.mjs';

const lib = process.env.BPMN_LIB;
if (!lib) {
  console.error('Defina BPMN_LIB com o caminho do repositório danzeroum/bpmn já compilado.');
  process.exit(2);
}
const load = (pkg) => import(pathToFileURL(join(lib, 'packages', pkg, 'dist/esm/index.js')).href);
const core = await load('core');
// Modelos descritivos (documentação, não execução): perfil de etiqueta do lint mais as regras de
// mensagem nomeada e de timer; as regras de executabilidade (implementação de serviceTask,
// condição em gateway) não se aplicam.
const lint = await load('lint');
const RULES = [...lint.ETIQUETTE_RULES, lint.evtRefMissingRule, lint.timerMalformedRule];
const { analyzeSoundness } = await load('soundness');
const dmn = await load('dmn');

const raiz = join(dirname(fileURLToPath(import.meta.url)), '..');
const DEFINE = { ...MODELOS, ...MODELOS_ARQUITETURA };
const bpmnConverter = new core.BpmnXmlConverter();
const dmnConverter = new dmn.DmnXmlConverter();
const engine = new core.ValidationEngine();
const erros = [];
const ligacoes = {}; // código → códigos alcançados por [+] ou tarefa de regra

function gravar(p, ext, conteudo) {
  const arquivo = join(raiz, `${caminho(p)}.${ext}`);
  mkdirSync(dirname(arquivo), { recursive: true });
  writeFileSync(arquivo, conteudo, 'utf8');
}

// Falso positivo conhecido da biblioteca: START_EVENT_INCOMING conta fluxo de mensagem, mas no
// BPMN 2.0 o evento de início de mensagem é justamente o destino de um messageFlow vindo de outro
// pool. Só nesse caso (todas as entradas são messageFlow) o erro vira nota explicada.
function rebaixarFalsoPositivo(issues, diagram) {
  for (const issue of issues) {
    if (issue.code !== 'START_EVENT_INCOMING') continue;
    const incoming = Object.values(diagram.edges).filter((e) => e.targetId === issue.nodeId);
    if (incoming.length && incoming.every((e) => e.type === 'messageFlow')) {
      issue.severity = 'info';
      issue.message += ' (só messageFlow de outro pool: válido em BPMN 2.0)';
    }
  }
}

function gerarBpmn(p) {
  const define = DEFINE[p.codigo];
  if (!define) return erros.push(`${p.codigo}: sem modelo em modelos.mjs ou arquitetura.mjs`);
  const diagram = define(core).build();
  if (diagram.id !== p.codigo) erros.push(`${p.codigo}: o processo se chama ${diagram.id}`);
  const xml = bpmnConverter.toXml(diagram);
  const { diagram: back, warnings } = bpmnConverter.fromXml(xml); // ida e volta: o XML relê igual
  const issues = [
    ...engine.validate(back).issues,
    ...lint.lintDiagram(back, RULES).issues,
    ...analyzeSoundness(back, { locale: 'pt' }),
  ];
  rebaixarFalsoPositivo(issues, back);
  const graves = issues.filter((i) => i.severity === 'error');
  gravar(p, 'bpmn', xml);
  const nodes = Object.keys(back.nodes).length;
  console.log(`${p.codigo} (nível ${p.nivel}): ${nodes} elementos, ` +
    `${Object.keys(back.edges).length} fluxos, ${graves.length} erros, ` +
    `${issues.length - graves.length} avisos, ${warnings.length} avisos de importação`);
  for (const issue of issues) console.log(`  ${issue.severity.padEnd(7)} ${issue.code ?? ''} ${issue.message}`);
  for (const warning of warnings) console.log(`  import  ${warning}`);
  if (graves.length) erros.push(`${p.codigo}: ${graves.length} erros de modelo`);
  if (Object.keys(diagram.nodes).length !== nodes) erros.push(`${p.codigo}: a releitura perdeu elementos`);
  ligacoes[p.codigo] = [];
  for (const node of Object.values(back.nodes)) {
    // Bloco sem modelo próprio (AC-01, AC-03): subprocesso recolhido cujo rótulo começa pelo código.
    const bloco = node.type === 'subProcess' ? /^(AC-[\d.]+) ·/.exec(node.label ?? '')?.[1] : undefined;
    const alvo = node.type === 'callActivity' ? node.properties.calledElement : (node.properties.decisionRef ?? bloco);
    if (alvo === undefined) continue;
    if (!porCodigo[alvo]) erros.push(`${p.codigo}: ${node.id} aponta para ${alvo}, fora do catálogo`);
    ligacoes[p.codigo].push(alvo);
  }
}

function gerarDmn(p) {
  const tabela = DECISOES[p.codigo];
  if (!tabela) return erros.push(`${p.codigo}: sem tabela em decisoes.mjs`);
  const registry = core.createDefaultRegistry();
  for (const def of dmn.DMN_NODE_TYPES) registry.register(def);
  const diagram = core.createDiagram({ id: p.codigo, name: `${p.codigo} · ${tabela.nome}`,
    description: tabela.descricao, createdBy: 'assistente-certo' });
  diagram.version.semanticVersion = '1.0.0';
  diagram.version.changeSummary = `Regra de ${p.pai}; fonte: ${tabela.fonte}`;
  const coluna = (prefixo, [chave, rotulo, tipo]) => ({ id: `${prefixo}_${chave}`, label: rotulo, expression: chave, typeRef: tipo });
  const decisionTable = {
    hitPolicy: tabela.hitPolicy,
    inputs: tabela.entradas.map((e) => coluna('in', e)),
    outputs: tabela.saidas.map((s) => coluna('out', s)),
    rules: tabela.regras.map(([entradas, saidas, nota], i) => ({
      id: `r${i + 1}`, inputEntries: entradas, outputEntries: saidas, ...(nota ? { annotation: nota } : {}),
    })),
  };
  const largura = Math.max(200, tabela.entradas.length * 160);
  const decisao = core.createNode({ id: tabela.id, type: 'dmn:decision', label: tabela.nome,
    x: largura / 2 - 90, y: 40, width: 180, height: 70, properties: { decisionTable, fonte: tabela.fonte },
    createdBy: 'assistente-certo' }, registry);
  diagram.nodes[decisao.id] = decisao;
  tabela.entradas.forEach(([chave, rotulo], i) => {
    const dado = core.createNode({ id: `dado_${chave}`, type: 'dmn:inputData', label: rotulo,
      x: i * 160 + 10, y: 220, width: 140, height: 56, createdBy: 'assistente-certo' }, registry);
    diagram.nodes[dado.id] = dado;
    const edge = core.createEdge({ id: `req_${chave}`, type: 'dmn:informationRequirement',
      sourceId: dado.id, targetId: decisao.id, createdBy: 'assistente-certo' });
    diagram.edges[edge.id] = edge;
  });
  const largas = decisionTable.rules.filter((r) => r.inputEntries.length !== decisionTable.inputs.length
    || r.outputEntries.length !== decisionTable.outputs.length);
  if (largas.length) erros.push(`${p.codigo}: regras com colunas a mais ou a menos: ${largas.map((r) => r.id)}`);
  for (const cel of dmn.validateDecisionTable(decisionTable)) erros.push(`${p.codigo}: ${cel.ruleId} ${cel.message}`);
  const xml = dmnConverter.toXml(diagram);
  const { diagram: back, warnings } = dmnConverter.fromXml(xml);
  const relida = dmn.decisionTableOf(back.nodes[tabela.id]);
  if (!relida || relida.rules.length !== decisionTable.rules.length) erros.push(`${p.codigo}: a releitura perdeu regras`);
  gravar(p, 'dmn', xml);
  console.log(`${p.codigo} (nível 3, DMN): ${decisionTable.rules.length} regras, política ${tabela.hitPolicy}, ` +
    `${tabela.entradas.length} entradas, ${warnings.length} avisos de importação`);
  for (const warning of warnings) console.log(`  import  ${warning}`);
}

for (const p of CATALOGO) {
  if (p.tipo === 'bpmn') gerarBpmn(p);
  else if (p.tipo === 'dmn') gerarDmn(p);
}
// Navegação: todo processo com pai é alcançado pelo desenho do pai.
for (const p of CATALOGO) {
  if (!p.pai) continue;
  if (!(ligacoes[p.pai] ?? []).includes(p.codigo)) erros.push(`${p.codigo}: o desenho de ${p.pai} não leva a ele`);
}

writeFileSync(join(raiz, 'CATALOGO.md'), catalogoMarkdown(), 'utf8');
writeFileSync(join(raiz, 'contrato.json'), `${JSON.stringify({
  gerado_por: 'docs/processos/fonte/gerar.mjs',
  parametros_sha256: ASSINATURA,
  processos: CATALOGO.filter((p) => p.arquivo).map((p) => `${caminho(p)}.${p.tipo === 'dmn' ? 'dmn' : 'bpmn'}`),
}, null, 2)}\n`, 'utf8');
for (const erro of erros) console.error(`ERRO ${erro}`);
console.log(erros.length ? `${erros.length} erros` : 'Arquitetura gerada sem erros.');
process.exit(erros.length ? 1 : 0);

// ---------------------------------------------------------------------------------------------
function catalogoMarkdown() {
  const celula = (v) => String(v).replaceAll('|', '\\|');
  const link = (p) => (p.arquivo ? `[${p.codigo}](${caminho(p)}.${p.tipo === 'dmn' ? 'dmn' : 'bpmn'})` : p.codigo);
  const filhos = (codigo) => CATALOGO.filter((p) => p.pai === codigo);
  const arvore = [];
  const andar = (p, nivel) => {
    const extra = p.lacuna ? ' (sem modelo nesta versão)' : '';
    arvore.push(`${'  '.repeat(nivel)}- ${link(p)} · ${p.nome} · nível ${p.nivel}${p.tipo === 'dmn' ? ' (DMN)' : ''}${extra}`);
    for (const f of filhos(p.codigo)) andar(f, nivel + 1);
  };
  andar(CATALOGO[0], 0);
  const linhas = CATALOGO.map((p) => `| ${link(p)} | ${p.nivel} | ${celula(p.nome)} | ${celula(p.gatilho)} | ` +
    `${celula(p.entradas.join('; '))} | ${celula(p.saidas.join('; '))} | ${celula(p.executor)} |`);
  const tabelas = Object.entries(DECISOES).map(([codigo, t]) => {
    const cab = ['#', ...t.entradas.map((e) => e[1]), ...t.saidas.map((s) => `**${s[1]}**`), 'Nota'];
    const regras = t.regras.map(([e, s, nota], i) =>
      `| ${i + 1} | ${[...e, ...s].map((v) => celula(`\`${v}\``)).join(' | ')} | ${celula(nota ?? '')} |`);
    return [`### ${codigo} · ${t.nome}`, '', `${t.descricao}`, '',
      `Política: **${t.hitPolicy}** (${t.hitPolicy === 'F' ? 'vale a primeira regra que casar' : 'valem todas as regras que casarem, na ordem'}). ` +
      `Usada por ${porCodigo[codigo].pai}. Fonte: \`${t.fonte}\`.`, '',
      `| ${cab.join(' | ')} |`, `|${cab.map(() => '---').join('|')}|`, ...regras, ''].join('\n');
  });
  return [
    '# Catálogo de processos do Assistente Certo',
    '',
    '<!-- Gerado por docs/processos/fonte/gerar.mjs a partir de fonte/catalogo.mjs e fonte/decisoes.mjs. Não edite à mão. -->',
    '',
    'A arquitetura é organizada em quatro níveis, de cima para baixo. Cada desenho fica num nível só;',
    'uma caixa com [+] (call activity) abre o desenho do nível de baixo, e uma tarefa de regra aponta',
    'para a tabela de decisão (DMN) que a executa. O código diz onde o processo mora antes de abrir o',
    'arquivo: `AC-<bloco>[.<subprocesso>[.<instrução>]]`; tabelas: `DMN-<processo que usa>`.',
    '',
    '| Nível | Nome | Pergunta que responde |',
    '|---|---|---|',
    ...Object.entries(NIVEIS).map(([n, v]) => `| ${n} | ${v.nome} | ${v.pergunta} |`),
    '',
    '## Árvore',
    '',
    ...arvore,
    '',
    '## Matriz de interfaces',
    '',
    '| Código | Nível | Processo | Gatilho | Entradas | Saídas | Quem executa |',
    '|---|---|---|---|---|---|---|',
    ...linhas,
    '',
    '## Tabelas de decisão (nível 3)',
    '',
    'Células em FEEL: `-` vale qualquer valor. Cada tabela resume o código indicado; a fonte da verdade é o código.',
    '',
    ...tabelas,
  ].join('\n');
}
