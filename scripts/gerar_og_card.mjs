// Gera o cartão de prévia da vitrine a partir de HTML local, com as mesmas fontes e tokens do site:
//   marketing/site/assets/og-card-v4.jpg          1200×630 JPEG < 300 KB, sem EXIF (prévia do WhatsApp; D140)
// Com --icones, refaz também os ícones -v3 (só quando a arte do símbolo mudar; o cache de
// /assets/* é immutable, então arte nova pede nome novo):
//   marketing/site/assets/favicon-32-v3.png       32×32, a partir de assets/favicon-v3.svg
//   marketing/site/assets/apple-touch-icon-v3.png 180×180, a partir de assets/logo-simbolo-v3.svg, sobre o papel
// O og-card-v3.png fica intacto no repositório (links antigos e cache de 30 dias).
//
// Uso: node scripts/gerar_og_card.mjs [--icones]   (ou make marketing-og)
//
// Sem rede: toda requisição que não seja file:// é abortada e faz o script falhar, para que o
// cartão nunca dependa de fonte ou imagem de fora. Sem foto de banco nem imagem gerada por IA:
// só tipografia, réguas de 1px e o símbolo vetorial da marca (marketing/DESIGN.md).
import { mkdtemp, readFile, rm, stat, writeFile } from "node:fs/promises";
import { createRequire } from "node:module";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");

const SITE = resolve(new URL("..", import.meta.url).pathname, "marketing/site");
const ASSETS = join(SITE, "assets");
const FONTS = pathToFileURL(join(ASSETS, "fonts")).href;
const MAX_OG_BYTES = 300 * 1024;
const OG_NOME = "og-card-v4.jpg";

const TOKENS = `
  @font-face { font-family: "Newsreader"; src: url("${FONTS}/newsreader-latin-600-normal.woff2") format("woff2"); font-weight: 500 600; }
  @font-face { font-family: "DM Sans"; src: url("${FONTS}/dm-sans-latin-500-normal.woff2") format("woff2"); font-weight: 500; }
  @font-face { font-family: "IBM Plex Mono"; src: url("${FONTS}/ibm-plex-mono-latin-500-normal.woff2") format("woff2"); font-weight: 500 600; }
  :root { --paper: #F6F4EF; --ink: #161D2B; --muted: #545B68; --rule: #DEDAD1; --accent: #22304A; --stamp: #B3470F; }
  * { box-sizing: border-box; margin: 0; }
  html, body { background: var(--paper); }
`;

function ogHtml(simbolo) {
  return `<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8"><style>${TOKENS}
  body { width: 1200px; height: 630px; padding: 44px; font-family: "DM Sans", system-ui, sans-serif; color: var(--ink); }
  .folha { position: relative; height: 100%; border: 2px solid var(--rule); padding: 52px 64px 44px; display: flex; flex-direction: column; }
  .canto { position: absolute; font: 500 28px/1 "IBM Plex Mono", monospace; color: var(--accent); background: var(--paper); padding: 0 4px; }
  .c1 { top: -15px; left: -12px; } .c2 { top: -15px; right: -12px; } .c3 { bottom: -14px; left: -12px; } .c4 { bottom: -14px; right: -12px; }
  .topo { display: flex; align-items: center; gap: 16px; font: 500 22px/1 "IBM Plex Mono", monospace; letter-spacing: 0.08em; color: var(--accent); }
  .topo img { width: 44px; height: 44px; }
  h1 { margin-top: 46px; font: 600 70px/1.06 "Newsreader", Georgia, serif; letter-spacing: -0.015em; max-width: 960px; }
  .selo { margin-top: auto; padding-top: 18px; border-top: 1px solid var(--ink); display: flex; justify-content: space-between; align-items: baseline;
          font: 500 22px/1.3 "IBM Plex Mono", monospace; letter-spacing: 0.04em; text-transform: uppercase; }
  .selo .carimbo { color: var(--stamp); }
  .selo .sub { color: var(--muted); font-size: 18px; }
  </style></head><body><div class="folha">
    <span class="canto c1">+</span><span class="canto c2">+</span><span class="canto c3">+</span><span class="canto c4">+</span>
    <p class="topo"><img src="${simbolo}" alt="">ASSISTENTE CERTO</p>
    <h1>Atendimento oficial na placa e no quarto, com a sua marca.</h1>
    <p class="selo"><span class="carimbo">Sem inventar diária · Passagem limpa para a equipe</span><span class="sub">Bertioga · SP</span></p>
  </div></body></html>`;
}

function iconHtml(svg, size, pad, background) {
  return `<!DOCTYPE html><html><head><meta charset="utf-8"><style>${TOKENS}
  html, body { width: ${size}px; height: ${size}px; background: ${background}; }
  body { display: grid; place-items: center; padding: ${pad}px; }
  img { width: 100%; height: 100%; }
  </style></head><body><img src="${svg}" alt=""></body></html>`;
}

async function render(browser, dir, name, html, viewport, out, transparent = false, jpeg = false) {
  const file = join(dir, `${name}.html`);
  await writeFile(file, html);
  const page = await browser.newPage({ viewport, deviceScaleFactor: 1 });
  const externas = [];
  await page.route("**/*", (route) => {
    if (route.request().url().startsWith("file://")) return route.continue();
    externas.push(route.request().url());
    return route.abort();
  });
  await page.goto(pathToFileURL(file).href, { waitUntil: "load" });
  await page.evaluate(() => document.fonts.ready);
  const faltando = await page.evaluate(() => [...document.fonts].filter((f) => f.status === "error").map((f) => f.family));
  const formato = jpeg ? { type: "jpeg", quality: 86 } : { omitBackground: transparent };
  await page.screenshot({ path: out, ...formato, clip: { x: 0, y: 0, ...viewport } });
  await page.close();
  if (externas.length) throw new Error(`requisição externa bloqueada em ${name}: ${externas.join(", ")}`);
  if (faltando.length) throw new Error(`fonte local não carregou em ${name}: ${faltando.join(", ")}`);
  console.log(`${out.replace(`${SITE}/`, "marketing/site/")}: ${(await stat(out)).size} bytes`);
}

async function main() {
  await readFile(join(ASSETS, "favicon-v3.svg"));
  const dir = await mkdtemp(join(tmpdir(), "og-card-"));
  const browser = await chromium.launch();
  try {
    const simbolo = pathToFileURL(join(ASSETS, "logo-simbolo-v3.svg")).href;
    const favicon = pathToFileURL(join(ASSETS, "favicon-v3.svg")).href;
    const og = join(ASSETS, OG_NOME);
    await render(browser, dir, "og", ogHtml(simbolo), { width: 1200, height: 630 }, og, false, true);
    const bytes = (await stat(og)).size;
    if (bytes > MAX_OG_BYTES) throw new Error(`${OG_NOME} com ${bytes} bytes passa do limite de ${MAX_OG_BYTES}`);
    if (process.argv.includes("--icones")) {
      await render(browser, dir, "favicon", iconHtml(favicon, 32, 0, "transparent"), { width: 32, height: 32 }, join(ASSETS, "favicon-32-v3.png"), true);
      await render(browser, dir, "apple", iconHtml(simbolo, 180, 22, "#F6F4EF"), { width: 180, height: 180 }, join(ASSETS, "apple-touch-icon-v3.png"));
    }
  } finally {
    await browser.close();
    await rm(dir, { recursive: true, force: true });
  }
}

main().catch((err) => { console.error(err.message); process.exit(1); });
