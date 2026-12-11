// Fotografa cada modelo com a página render.html do bpmnPlay (veja docs/processos/README.md).
// Uso: BPMN_DIR=docs/processos DSF=2 node fotografar.cjs
// O PNG sai ao lado de cada .bpmn (ou em OUT, se definido). render.html lê o arquivo pelo nome em
// public/processos do bpmnPlay: copie os .bpmn para lá antes (README.md).
const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');
// Lista os .bpmn de BPMN_DIR e das subpastas (uma pasta por bloco da arquitetura, D095).
const listar = (d) => fs.readdirSync(d, { withFileTypes: true }).flatMap((e) =>
  e.isDirectory() ? listar(`${d}/${e.name}`) : e.name.endsWith('.bpmn') ? [`${d}/${e.name}`] : []);
(async () => {
  const arquivos = listar(process.env.BPMN_DIR);
  const browser = await chromium.launch();
  for (const arquivo of arquivos) {
    const f = path.basename(arquivo);
    const page = await browser.newPage({ viewport: { width: 1200, height: 800 }, deviceScaleFactor: Number(process.env.DSF || 1) });
    const errs = [];
    page.on('console', m => { if (m.type() === 'error') errs.push(m.text()); });
    page.on('pageerror', e => errs.push(String(e)));
    await page.goto(`${process.env.PLAY_URL || "http://localhost:5173"}/render.html?f=${f}`);
    await page.waitForFunction(() => window.__size, null, { timeout: 8000 }).catch(() => {});
    await page.waitForTimeout(800);
    const size = await page.evaluate(() => window.__size);
    if (!size) { console.log(f, 'FAIL', errs.slice(0,3)); continue; }
    await page.setViewportSize({ width: Math.ceil(size.w), height: Math.ceil(size.h) });
    await page.waitForTimeout(500);
    const out = (process.env.OUT ? `${process.env.OUT}/${f}` : arquivo).replace(/\.bpmn$/, '.png');
    await page.locator('#root').screenshot({ path: out });
    console.log(f, Math.round(size.w), 'x', Math.round(size.h), errs.length ? errs.slice(0,2) : 'ok');
    await page.close();
  }
  await browser.close();
})();
