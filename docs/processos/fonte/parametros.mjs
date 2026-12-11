// Números dos desenhos (D098): vêm do código, por `docs/processos/parametros.json`, que
// `python -m app.processos` grava. Nenhum prazo, limite ou contagem é digitado nos modelos: use
// estes ajudantes. O teste `tests/unit/test_processos_coerencia.py` falha se aparecer número com
// unidade escrito à mão em modelos.mjs, arquitetura.mjs, decisoes.mjs ou catalogo.mjs. Exceção:
// o ciclo diário dos eventos de madrugada (`R/P1D`), que é o calendário, não um parâmetro.
import { readFileSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const ARQUIVO = join(dirname(fileURLToPath(import.meta.url)), '..', 'parametros.json');
const CONTEUDO = readFileSync(ARQUIVO, 'utf8');
const { parametros } = JSON.parse(CONTEUDO);

/** SHA-256 do parametros.json usado nesta geração (vai para contrato.json). */
export const ASSINATURA = createHash('sha256').update(CONTEUDO, 'utf8').digest('hex');

function par(nome) {
  const p = parametros[nome];
  if (!p) throw new Error(`parâmetro desconhecido: ${nome} (veja app/processos.py)`);
  return p;
}

const ROTULO = { s: 's', min: 'min', h: 'h', dias: 'dias' };
const EXTENSO = { s: ['segundo', 'segundos'], min: ['minuto', 'minutos'], h: ['hora', 'horas'], dias: ['dia', 'dias'] };

/** Valor numérico cru (para FEEL e contas). */
export const v = (nome) => par(nome).valor;

/** "10 min", "24 h", "3 opções". */
export const n = (nome) => {
  const p = par(nome);
  return `${p.valor} ${ROTULO[p.unidade] ?? p.unidade}`;
};

/** "10 minutos", "24 horas" (texto corrido). */
export const ext = (nome) => {
  const p = par(nome);
  const [um, varios] = EXTENSO[p.unidade] ?? [p.unidade, p.unidade];
  return `${p.valor} ${p.valor === 1 ? um : varios}`;
};

/** Duração ISO 8601 para eventos de tempo do BPMN: PT10M, PT24H, PT60S, P180D. */
export const iso = (nome) => {
  const p = par(nome);
  if (p.unidade === 'dias') return `P${p.valor}D`;
  const letra = { s: 'S', min: 'M', h: 'H' }[p.unidade];
  if (!letra) throw new Error(`${nome} não é tempo`);
  return `PT${p.valor}${letra}`;
};

/** Célula FEEL de comparação: feel('>=', 'ROTATE_AFTER') → ">= 10"; `ajuste` desloca o valor
 *  (ex.: tentativas anteriores = máximo − 1). */
export const feel = (op, nome, ajuste = 0) => `${op} ${par(nome).valor + ajuste}`;
