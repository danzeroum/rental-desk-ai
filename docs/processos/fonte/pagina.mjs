// Leva os modelos para a página pública /fluxo (D094): copia cada .bpmn e o SVG desenhado pelo
// visualizador da biblioteca para app/web/static/fluxo/ e escreve diagramas.json com o viewBox de
// cada SVG e a caixa (x, y, largura, altura) de cada elemento, lida do diagrama (BPMN DI). A página
// usa essas caixas para levar o desenho até o passo que a pessoa clicou.
// Uso: SVG_DIR=<pasta com os SVG exportados> node docs/processos/fonte/pagina.mjs
import { copyFileSync, mkdirSync, readFileSync, readdirSync, writeFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const raiz = resolve(dirname(fileURLToPath(import.meta.url)), '../../..');
const origem = join(raiz, 'docs/processos/bpmn');
const destino = join(raiz, 'app/web/static/fluxo');
const svgDir = process.env.SVG_DIR;
if (!svgDir) {
  console.error('Defina SVG_DIR (pasta com os SVG exportados pelo bpmnPlay).');
  process.exit(2);
}
mkdirSync(destino, { recursive: true });

const SHAPE = /<bpmndi:BPMNShape[^>]*bpmnElement="([^"]+)"[^>]*>\s*<dc:Bounds x="([-\d.]+)" y="([-\d.]+)" width="([\d.]+)" height="([\d.]+)"/g;
const dados = {};
for (const arquivo of readdirSync(origem).filter((nome) => nome.endsWith('.bpmn')).sort()) {
  const nome = arquivo.replace(/\.bpmn$/, '');
  const xml = readFileSync(join(origem, arquivo), 'utf8');
  const svg = readFileSync(join(svgDir, `${nome}.svg`), 'utf8');
  const viewBox = svg.match(/viewBox="([^"]+)"/)[1].split(/\s+/).map(Number);
  const nos = {};
  for (const [, id, x, y, w, h] of xml.matchAll(SHAPE)) nos[id] = [x, y, w, h].map(Number);
  dados[nome] = { viewBox, nos };
  copyFileSync(join(origem, arquivo), join(destino, arquivo));
  writeFileSync(join(destino, `${nome}.svg`), svg);
  console.log(`${nome}: ${Object.keys(nos).length} caixas`);
}
writeFileSync(join(destino, 'diagramas.json'), `${JSON.stringify(dados)}\n`);
