// Gera a imagem de reserva do Open Graph da Tela-Ponte (D129), usada quando o imóvel não tem foto
// com endereço de imagem no cadastro:
//   app/web/static/divulgacao/og-imovel.png  1200×630, ≤ 150 KB
//
// Uso: node scripts/gerar_og_imovel.mjs   (ou make divulgacao-og)
//
// Neutra (serve a qualquer imobiliária): sem marca, sem foto de banco, sem imagem gerada por IA.
// Só tipografia, réguas de 1px e os "+" nos cantos (marketing/DESIGN.md). Sem rede: qualquer
// requisição que não seja file:// é abortada e faz o script falhar.
import { mkdtemp, rm, stat, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { createRequire } from "node:module";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");

const ROOT = resolve(new URL("..", import.meta.url).pathname);
const FONTS = pathToFileURL(join(ROOT, "marketing/site/assets/fonts")).href;
const OUT = join(ROOT, "app/web/static/divulgacao/og-imovel.png");
const MAX_BYTES = 150 * 1024;

const HTML = `<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8"><style>
  @font-face { font-family: "Newsreader"; src: url("${FONTS}/newsreader-latin-400-italic.woff2") format("woff2"); font-style: italic; }
  @font-face { font-family: "Newsreader"; src: url("${FONTS}/newsreader-latin-600-normal.woff2") format("woff2"); font-weight: 600; }
  @font-face { font-family: "IBM Plex Mono"; src: url("${FONTS}/ibm-plex-mono-latin-500-normal.woff2") format("woff2"); font-weight: 500; }
  * { box-sizing: border-box; margin: 0; }
  body { width: 1200px; height: 630px; padding: 44px; background: #F6F4EF; color: #161D2B; }
  .folha { position: relative; height: 100%; border: 2px solid #DEDAD1; padding: 56px 64px 44px; display: flex; flex-direction: column; background: #EEEBE4; }
  .canto { position: absolute; font: 500 28px/1 "IBM Plex Mono", monospace; color: #22304A; background: #F6F4EF; padding: 0 4px; }
  .c1 { top: -15px; left: -12px; } .c2 { top: -15px; right: -12px; } .c3 { bottom: -14px; left: -12px; } .c4 { bottom: -14px; right: -12px; }
  .topo { font: 500 22px/1 "IBM Plex Mono", monospace; letter-spacing: 0.1em; color: #545B68; }
  h1 { margin-top: 40px; font: italic 400 96px/1.02 "Newsreader", Georgia, serif; color: #22304A; }
  h2 { margin-top: 18px; font: 600 46px/1.15 "Newsreader", Georgia, serif; max-width: 900px; }
  .rodape { margin-top: auto; padding-top: 18px; border-top: 1px solid #161D2B; font: 500 22px/1.3 "IBM Plex Mono", monospace; letter-spacing: 0.04em; text-transform: uppercase; color: #B3470F; }
</style></head><body><div class="folha">
  <span class="canto c1">+</span><span class="canto c2">+</span><span class="canto c3">+</span><span class="canto c4">+</span>
  <p class="topo">FICHA DO IMÓVEL</p>
  <h1>Imóvel aprovado</h1>
  <h2>Fotos, valores e condições no atendimento pelo WhatsApp.</h2>
  <p class="rodape">Valor conferido na ficha aprovada · Atendimento 24h</p>
</div></body></html>`;

const browser = await chromium.launch();
try {
  const page = await browser.newPage({ viewport: { width: 1200, height: 630 }, deviceScaleFactor: 1 });
  let external = null;
  await page.route("**/*", (route) => {
    if (route.request().url().startsWith("file:") || route.request().url().startsWith("data:")) return route.continue();
    external = route.request().url();
    return route.abort();
  });
  const dir = await mkdtemp(join(tmpdir(), "og-imovel-"));
  try {
    const file = join(dir, "og.html");
    await writeFile(file, HTML);
    await page.goto(pathToFileURL(file).href, { waitUntil: "load" });
  } finally {
    await rm(dir, { recursive: true, force: true });
  }
  await page.evaluate(() => document.fonts.ready);
  if (external) throw new Error(`requisição externa bloqueada: ${external}`);
  await page.screenshot({ path: OUT, type: "png" });
} finally {
  await browser.close();
}
const { size } = await stat(OUT);
if (size > MAX_BYTES) throw new Error(`og-imovel.png com ${size} bytes (máx. ${MAX_BYTES})`);
console.log(`app/web/static/divulgacao/og-imovel.png: ${size} bytes`);
