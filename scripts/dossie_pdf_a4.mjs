// Portão A4 do Dossiê LGPD (D120): imprime o HTML em PDF A4 no Chromium (Playwright) e mede.
// Uso: node scripts/dossie_pdf_a4.mjs <arquivo.html> <saida.pdf>
// Saída (stdout, JSON): páginas do PDF, estouro lateral em px na largura útil da folha e quantas
// linhas da trilha de governança ocupam mais de uma linha de texto.
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { pathToFileURL } from "node:url";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const [htmlPath, pdfPath] = process.argv.slice(2);
// Largura útil da folha A4 com as margens do @page (210 mm − 2 × 12 mm), em px CSS (96 dpi).
const usableWidth = Math.floor(((210 - 24) * 96) / 25.4);

const browser = await chromium.launch();
try {
  const page = await browser.newPage({ viewport: { width: usableWidth, height: 1000 } });
  await page.goto(pathToFileURL(htmlPath).href);
  await page.emulateMedia({ media: "print" });
  const measures = await page.evaluate(() => {
    const rows = [...document.querySelectorAll(".dossie-trilha tbody tr")];
    const multiline = rows.filter((row) =>
      [...row.cells].some((cell) => {
        const style = getComputedStyle(cell);
        const line = parseFloat(style.lineHeight) || parseFloat(style.fontSize) * 1.3;
        const inner = cell.clientHeight - parseFloat(style.paddingTop) - parseFloat(style.paddingBottom);
        return inner > line * 1.5;
      }),
    );
    const root = document.documentElement;
    return { overflow: root.scrollWidth - root.clientWidth, rows: rows.length, multiline: multiline.length };
  });
  await page.pdf({ path: pdfPath, format: "A4", preferCSSPageSize: true, printBackground: false });
  const pages = (readFileSync(pdfPath, "latin1").match(/\/Type\s*\/Page(?![s\w])/g) || []).length;
  console.log(JSON.stringify({
    pages, overflow_px: measures.overflow, trail_rows: measures.rows,
    multiline_rows: measures.multiline, pdf: pdfPath,
  }));
} finally {
  await browser.close();
}
