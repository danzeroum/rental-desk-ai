// Imprime páginas HTML locais em PDF A4 (uma folha cada), sem rede.
//   node scripts/imprimir_a4.mjs entrada.html=saida.pdf [...]
// Usado por scripts/gerar_demo_presencial.py. Qualquer requisição que não seja file:// ou data:
// é abortada e faz o script falhar; mais de uma página no PDF também falha.
import { readFile } from "node:fs/promises";
import { createRequire } from "node:module";
import { pathToFileURL } from "node:url";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");

const pairs = process.argv.slice(2).map((arg) => arg.split("="));
if (!pairs.length || pairs.some((p) => p.length !== 2)) {
  console.error("uso: node scripts/imprimir_a4.mjs entrada.html=saida.pdf [...]");
  process.exit(2);
}

const browser = await chromium.launch();
try {
  for (const [input, output] of pairs) {
    const page = await browser.newPage();
    let external = null;
    await page.route("**/*", (route) => {
      const url = route.request().url();
      if (url.startsWith("file:") || url.startsWith("data:")) return route.continue();
      external = url;
      return route.abort();
    });
    await page.goto(pathToFileURL(input).href, { waitUntil: "load" });
    if (external) throw new Error(`requisição externa bloqueada: ${external}`);
    await page.emulateMedia({ media: "print" });
    await page.pdf({ path: output, format: "A4", printBackground: true, preferCSSPageSize: true });
    const pdf = await readFile(output, "latin1");
    const count = (pdf.match(/\/Type\s*\/Page[^s]/g) || []).length;
    if (count !== 1) throw new Error(`${output}: ${count} páginas (esperado 1)`);
    await page.close();
  }
} finally {
  await browser.close();
}
