// Fotografa cada modelo com a página render.html do bpmnPlay (veja docs/processos/README.md).
// Uso: BPMN_DIR=docs/processos/bpmn OUT=docs/processos/imagens DSF=2 node fotografar.cjs
const { chromium } = require('playwright');
const fs = require('fs');
(async () => {
  const files = fs.readdirSync(process.env.BPMN_DIR).filter(f => f.endsWith('.bpmn'));
  const browser = await chromium.launch();
  for (const f of files) {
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
    const out = process.env.OUT + '/' + f.replace('.bpmn', '.png');
    await page.locator('#root').screenshot({ path: out });
    console.log(f, Math.round(size.w), 'x', Math.round(size.h), errs.length ? errs.slice(0,2) : 'ok');
    await page.close();
  }
  await browser.close();
})();
