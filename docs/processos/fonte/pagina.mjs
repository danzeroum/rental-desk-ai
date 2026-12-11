// Leva a arquitetura de processos para a página pública /fluxo (D094, D095): copia cada .bpmn,
// .dmn e o SVG desenhado pelo visualizador da biblioteca para app/web/static/fluxo/ e escreve:
//  - diagramas.json: o viewBox de cada SVG e a caixa (x, y, largura, altura) de cada elemento, lida
//    do diagrama (BPMN DI). A página usa essas caixas para levar o desenho até o passo clicado.
//  - arquitetura.json: níveis, catálogo (matriz de interfaces) e tabelas de decisão, lidos pela
//    rota /fluxo para montar as seções de níveis e de regras.
// Uso: SVG_DIR=<pasta com os SVG exportados> node docs/processos/fonte/pagina.mjs
import { copyFileSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { basename, dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { CATALOGO, NIVEIS, caminho } from './catalogo.mjs';
import { DECISOES } from './decisoes.mjs';

const raiz = resolve(dirname(fileURLToPath(import.meta.url)), '../../..');
const processos = join(raiz, 'docs/processos');
const destino = join(raiz, 'app/web/static/fluxo');
const svgDir = process.env.SVG_DIR;
if (!svgDir) {
  console.error('Defina SVG_DIR (pasta com os SVG exportados pelo bpmnPlay).');
  process.exit(2);
}
mkdirSync(destino, { recursive: true });

const SHAPE = /<bpmndi:BPMNShape[^>]*bpmnElement="([^"]+)"[^>]*>\s*<dc:Bounds x="([-\d.]+)" y="([-\d.]+)" width="([\d.]+)" height="([\d.]+)"/g;
const dados = {};
const catalogo = [];
for (const p of CATALOGO) {
  const arquivo = p.arquivo ? basename(caminho(p)) : null;
  catalogo.push({ ...p, arquivo, ext: { dmn: 'dmn', bpmn: 'bpmn' }[p.tipo] ?? null });
  if (p.tipo === 'dmn') {
    copyFileSync(join(processos, `${caminho(p)}.dmn`), join(destino, `${arquivo}.dmn`));
    continue;
  }
  if (p.tipo !== 'bpmn') continue;
  const xml = readFileSync(join(processos, `${caminho(p)}.bpmn`), 'utf8');
  const svg = readFileSync(join(svgDir, `${arquivo}.svg`), 'utf8');
  const viewBox = svg.match(/viewBox="([^"]+)"/)[1].split(/\s+/).map(Number);
  const nos = {};
  for (const [, id, x, y, w, h] of xml.matchAll(SHAPE)) nos[id] = [x, y, w, h].map(Number);
  dados[arquivo] = { viewBox, nos };
  copyFileSync(join(processos, `${caminho(p)}.bpmn`), join(destino, `${arquivo}.bpmn`));
  writeFileSync(join(destino, `${arquivo}.svg`), svg);
  console.log(`${arquivo}: ${Object.keys(nos).length} caixas`);
}
writeFileSync(join(destino, 'diagramas.json'), `${JSON.stringify(dados)}\n`);

const decisoes = Object.fromEntries(Object.entries(DECISOES).map(([codigo, t]) => [codigo, {
  nome: t.nome, descricao: t.descricao, fonte: t.fonte, politica: t.hitPolicy,
  entradas: t.entradas.map((e) => e[1]), saidas: t.saidas.map((s) => s[1]),
  regras: t.regras.map(([e, s, nota]) => ({ entradas: e, saidas: s, nota: nota ?? '' })),
}]));
const niveis = Object.entries(NIVEIS).map(([n, v]) => ({ nivel: Number(n), ...v }));
writeFileSync(join(destino, 'arquitetura.json'), `${JSON.stringify({ niveis, catalogo, decisoes }, null, 1)}\n`);
console.log(`arquitetura.json: ${catalogo.length} processos, ${Object.keys(decisoes).length} tabelas`);
