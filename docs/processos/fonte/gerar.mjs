// Gera os modelos BPMN de docs/processos/bpmn a partir de modelos.mjs, com a biblioteca
// danzeroum/bpmn (@buildtovalue/core, lint e soundness). Uso (ver docs/processos/README.md):
//   BPMN_LIB=/caminho/para/danzeroum-bpmn node docs/processos/fonte/gerar.mjs
// Sai com código 1 se algum modelo tiver erro de estrutura, lint ou soundness.
import { mkdirSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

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
const { MODELOS } = await import('./modelos.mjs');

const here = dirname(fileURLToPath(import.meta.url));
const out = join(here, '..', 'bpmn');
mkdirSync(out, { recursive: true });
const converter = new core.BpmnXmlConverter();
const engine = new core.ValidationEngine();
let failed = false;

for (const [file, define] of Object.entries(MODELOS)) {
  const diagram = define(core).build();
  const xml = converter.toXml(diagram);
  const { diagram: back, warnings } = converter.fromXml(xml); // ida e volta: o XML relê igual
  const issues = [
    ...engine.validate(back).issues,
    ...lint.lintDiagram(back, RULES).issues,
    ...analyzeSoundness(back, { locale: 'pt' }),
  ];
  // Falso positivo conhecido da biblioteca: START_EVENT_INCOMING conta fluxo de mensagem, mas no
  // BPMN 2.0 o evento de início de mensagem é justamente o destino de um messageFlow vindo de
  // outro pool. Só nesse caso (todas as entradas são messageFlow) o erro vira nota explicada.
  for (const issue of issues) {
    if (issue.code !== 'START_EVENT_INCOMING') continue;
    const incoming = Object.values(back.edges).filter((e) => e.targetId === issue.nodeId);
    if (incoming.length && incoming.every((e) => e.type === 'messageFlow')) {
      issue.severity = 'info';
      issue.message += ' (só messageFlow de outro pool: válido em BPMN 2.0)';
    }
  }
  const errors = issues.filter((i) => i.severity === 'error');
  writeFileSync(join(out, file), xml, 'utf8');
  const nodes = Object.keys(back.nodes).length;
  const edges = Object.keys(back.edges).length;
  console.log(`${file}: ${nodes} elementos, ${edges} fluxos, ${errors.length} erros, ` +
    `${issues.length - errors.length} avisos, ${warnings.length} avisos de importação`);
  for (const issue of issues) {
    console.log(`  ${issue.severity.padEnd(7)} ${issue.code ?? ''} ${issue.message}`);
  }
  for (const warning of warnings) console.log(`  import  ${warning}`);
  if (errors.length || Object.keys(diagram.nodes).length !== nodes) failed = true;
}
process.exit(failed ? 1 : 0);
