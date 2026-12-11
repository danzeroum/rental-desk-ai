// Exporta o SVG desenhado pelo ViewerCanvas como arquivo autossuficiente (sem var(), sem classes).
const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');
// Lista os .bpmn de BPMN_DIR e das subpastas (uma pasta por bloco da arquitetura, D095).
const listar = (d) => fs.readdirSync(d, { withFileTypes: true }).flatMap((e) =>
  e.isDirectory() ? listar(`${d}/${e.name}`) : e.name.endsWith('.bpmn') ? [`${d}/${e.name}`] : []);
(async () => {
  const dir = process.env.BPMN_DIR, out = process.env.OUT, url = process.env.PLAY_URL || 'http://localhost:5173';
  const arquivos = listar(dir);
  const browser = await chromium.launch();
  for (const arquivo of arquivos) {
    const f = path.basename(arquivo);
    const page = await browser.newPage({ viewport: { width: 1200, height: 800 } });
    await page.goto(`${url}/render.html?f=${f}`);
    await page.waitForFunction(() => window.__size, null, { timeout: 10000 });
    const size = await page.evaluate(() => window.__size);
    await page.setViewportSize({ width: Math.ceil(size.w), height: Math.ceil(size.h) });
    await page.waitForTimeout(500);
    const svg = await page.evaluate(() => {
      const live = document.querySelector('svg.bpmnr-canvas');
      const props = ['fill', 'stroke', 'stroke-width', 'stroke-dasharray', 'opacity', 'fill-opacity', 'stroke-opacity', 'font-family', 'font-size', 'font-weight', 'color', 'stop-color'];
      const liveEls = [live, ...live.querySelectorAll('*')];
      const clone = live.cloneNode(true);
      const cloneEls = [clone, ...clone.querySelectorAll('*')];
      cloneEls.forEach((el, i) => {
        const src = liveEls[i];
        const cs = getComputedStyle(src);
        for (const p of props) {
          const attr = el.getAttribute(p);
          if ((attr && attr.includes('var(')) || (el.getAttribute('style') || '').includes(p)) {
            el.setAttribute(p, cs.getPropertyValue(p));
          }
        }
        if (el.tagName === 'text' || el.tagName === 'tspan') {
          el.setAttribute('font-family', cs.fontFamily);
        }
        if (cs.display === 'none' || cs.visibility === 'hidden') el.setAttribute('display', 'none');
        el.removeAttribute('style');
        el.removeAttribute('class');
        for (const a of [...el.attributes]) if (a.name.startsWith('data-') || a.name.startsWith('aria-') || a.name === 'role' || a.name === 'tabindex') el.removeAttribute(a.name);
      });
      clone.querySelectorAll('[display="none"]').forEach(e => e.remove());
      const vb = live.viewBox.baseVal;
      clone.setAttribute('xmlns', 'http://www.w3.org/2000/svg');
      clone.setAttribute('width', String(vb.width));
      clone.setAttribute('height', String(vb.height));
      clone.removeAttribute('ref');
      const bg = document.createElementNS('http://www.w3.org/2000/svg', 'rect');
      bg.setAttribute('x', vb.x); bg.setAttribute('y', vb.y); bg.setAttribute('width', vb.width); bg.setAttribute('height', vb.height); bg.setAttribute('fill', '#faf9f6');
      clone.insertBefore(bg, clone.firstChild);
      return new XMLSerializer().serializeToString(clone);
    });
    fs.writeFileSync(`${out}/${f.replace('.bpmn', '.svg')}`, svg);
    console.log(f, Math.round(svg.length / 1024), 'KB', (svg.match(/var\(/g) || []).length, 'var()', (svg.match(/style=/g) || []).length, 'style=');
    await page.close();
  }
  await browser.close();
})();
