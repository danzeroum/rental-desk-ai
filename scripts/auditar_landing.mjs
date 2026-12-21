// Auditoria de acessibilidade da vitrine (marketing/site/): higiene interna, sem selo público.
//
// Uso: node scripts/auditar_landing.mjs [--saida relatorio.json]
// Serve marketing/site/ num servidor HTTP local (node:http, porta livre) com a MESMA
// Content-Security-Policy do caddy-snippet.Caddyfile (sem upgrade-insecure-requests, que só faz
// sentido em HTTPS), abre index, seguranca, exemplo, guia e dados-do-site no Chromium do
// Playwright já instalado em 1280×800, 320×568 e 390×844 e confere, com asserts explícitos:
//   - CSP: nenhuma violação (console de erro conta como falha);
//   - headings: exatamente um <h1> e nenhum salto de nível;
//   - exemplo.html: os 3 prints com alt significativo; o <video> com controls, poster, rótulo
//     acessível e fallback textual com link; os 3 cenários do micro-teste; alternância da agenda;
//   - index.html: abas "Para quem é" (um painel por vez, setas do teclado);
//   - área de toque ≥ 44 px e 0 requisição externa em todas as páginas;
//   - seguranca.html: carimbo "Exemplo ilustrativo · Imobiliária Maré Alta", a frase literal
//     "Exemplo ilustrativo — imobiliária fictícia (Imobiliária Maré Alta)" e link para o PDF;
//   - 0 erro de console e 0 resposta 404 (página e todos os recursos que ela pede);
//   - 0 estouro lateral (scrollWidth ≤ largura da janela), conferido em todas as larguras;
//   - Tab alcança todos os links, CTAs, perguntas e o vídeo, sempre com foco visível
//     (outline ou box-shadow efetivo no elemento focado);
//   - contraste WCAG 2.1 por luminância relativa: texto normal ≥ 4,5:1, texto grande ≥ 3:1
//     (≥ 24 px, ou ≥ 18,66 px em negrito), incluindo botões e o carimbo de simulação.
// Saída: JSON `[{pagina, viewport, achados: [{achado, status, correcao}]}]` no stdout (e em --saida).
// Sai com código 1 se houver achado com status "falha".
import { createServer } from "node:http";
import { readFile, writeFile } from "node:fs/promises";
import { createRequire } from "node:module";
import { dirname, extname, join, normalize, resolve } from "node:path";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");

const ROOT = resolve(new URL("..", import.meta.url).pathname, "marketing/site");
const TYPES = { ".html": "text/html; charset=utf-8", ".css": "text/css", ".js": "text/javascript",
  ".svg": "image/svg+xml", ".png": "image/png", ".webp": "image/webp", ".mp4": "video/mp4",
  ".xml": "application/xml", ".txt": "text/plain", ".ico": "image/x-icon", ".woff2": "font/woff2",
  ".json": "application/json", ".pdf": "application/pdf" };
const PAGES = ["index.html", "seguranca.html", "exemplo.html", "guia.html", "dados-do-site.html"];
const SNIPPET = join(dirname(ROOT), "caddy-snippet.Caddyfile");

async function csp() {
  const texto = await readFile(SNIPPET, "utf8");
  const m = texto.match(/Content-Security-Policy "([^"]+)"/);
  if (!m) throw new Error("Content-Security-Policy não encontrada no caddy-snippet.Caddyfile");
  return m[1].split(";").map((d) => d.trim()).filter((d) => d && d !== "upgrade-insecure-requests").join("; ");
}
const VIEWPORTS = [{ width: 1280, height: 800 }, { width: 320, height: 568 }, { width: 390, height: 844 }];
const MIN_NORMAL = 4.5;
const MIN_LARGE = 3.0;

function serve(politica) {
  const server = createServer(async (req, res) => {
    const path = normalize(decodeURIComponent(new URL(req.url, "http://x").pathname));
    const file = join(ROOT, path.endsWith("/") ? `${path}index.html` : path);
    if (!file.startsWith(ROOT)) { res.writeHead(403).end(); return; }
    try {
      const body = await readFile(file);
      res.writeHead(200, { "content-type": TYPES[extname(file)] ?? "application/octet-stream", "content-security-policy": politica }).end(body);
    } catch { res.writeHead(404).end(); }
  });
  return new Promise((done) => server.listen(0, "127.0.0.1", () => done(server)));
}

// Roda dentro da página: headings, mídia e contraste.
function inspectPage({ minNormal, minLarge }) {
  const visible = (el) => {
    const s = getComputedStyle(el);
    return s.display !== "none" && s.visibility !== "hidden" && el.getClientRects().length > 0;
  };
  const headings = [...document.querySelectorAll("h1,h2,h3,h4,h5,h6")].filter(visible)
    .map((h) => ({ level: Number(h.tagName[1]), text: h.textContent.trim().slice(0, 60) }));
  const jumps = [];
  headings.forEach((h, i) => {
    if (i > 0 && h.level > headings[i - 1].level + 1) jumps.push(`${headings[i - 1].level}→${h.level} em "${h.text}"`);
  });

  const prints = [...document.querySelectorAll("#veja-na-pratica img")].map((img) => ({
    src: img.getAttribute("src"), alt: (img.getAttribute("alt") || "").trim(),
  }));
  const v = document.querySelector("#veja-na-pratica video");
  const video = v && {
    controls: v.hasAttribute("controls"), poster: v.getAttribute("poster") || "",
    label: (v.getAttribute("aria-label") || v.getAttribute("title") || "").trim(),
    fallback: (v.querySelector("p")?.textContent || "").trim(),
    fallbackLink: Boolean(v.querySelector("p a[href]")),
    playsinline: v.hasAttribute("playsinline"), preload: v.getAttribute("preload"),
  };

  // --- contraste (WCAG 2.1, luminância relativa) ---
  const parse = (c) => {
    const m = c.match(/rgba?\(([^)]+)\)/);
    if (!m) return null;
    const p = m[1].split(/[ ,/]+/).filter(Boolean).map(Number);
    return { r: p[0], g: p[1], b: p[2], a: p.length > 3 ? p[3] : 1 };
  };
  const lum = ({ r, g, b }) => {
    const ch = (x) => { x /= 255; return x <= 0.03928 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4; };
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b);
  };
  const ratio = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };
  const blend = (top, under) => ({
    r: top.r * top.a + under.r * (1 - top.a), g: top.g * top.a + under.g * (1 - top.a),
    b: top.b * top.a + under.b * (1 - top.a), a: 1,
  });
  // Fundo efetivo: sobe pelos ancestrais compondo cores semitransparentes; gradiente = manual.
  const background = (el) => {
    const layers = [];
    for (let n = el; n; n = n.parentElement) {
      const s = getComputedStyle(n);
      if (s.backgroundImage && s.backgroundImage !== "none") return { manual: s.backgroundImage.slice(0, 40) };
      const c = parse(s.backgroundColor);
      if (c && c.a > 0) { layers.push(c); if (c.a >= 1) break; }
    }
    let color = { r: 255, g: 255, b: 255, a: 1 };
    for (const layer of layers.reverse()) color = blend(layer, color);
    return { color };
  };
  const checked = [];
  const seen = new Set();
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let t = walker.nextNode(); t; t = walker.nextNode()) {
    const el = t.parentElement;
    if (!t.textContent.trim() || !el || seen.has(el) || !visible(el)) continue;
    if (el.closest("video, script, style, details:not([open]) > :not(summary)")) continue;
    seen.add(el);
    const s = getComputedStyle(el);
    const fg = parse(s.color);
    const bg = background(el);
    const size = parseFloat(s.fontSize);
    const bold = Number(s.fontWeight) >= 700;
    const large = size >= 24 || (bold && size >= 18.66);
    const min = large ? minLarge : minNormal;
    const role = el.closest(".botao") ? "botão" : el.closest(".carimbo") ? "carimbo" : el.closest("h1,h2,h3") ? "título" : "texto";
    const text = t.textContent.trim().replace(/\s+/g, " ").slice(0, 50);
    if (bg.manual) { checked.push({ text, role, status: "manual", fundo: bg.manual }); continue; }
    const value = ratio(blend(fg, bg.color), bg.color);
    checked.push({ text, role, size, large, ratio: Math.round(value * 100) / 100, min, ok: value >= min });
  }
  const carimbo = [...document.querySelectorAll(".carimbo")].map((c) => c.textContent.trim());
  const pdfLinks = [...document.querySelectorAll('a[href$=".pdf"]')].map((a) => a.getAttribute("href"));
  const overflow = document.documentElement.scrollWidth - document.documentElement.clientWidth;
  const ficticia = document.body.innerText.replace(/\s+/g, " ").includes("Exemplo ilustrativo — imobiliária fictícia (Imobiliária Maré Alta)");
  return { headings, jumps, prints, video, contrast: checked, carimbo, ficticia, pdfLinks, overflow };
}

async function tabWalk(page) {
  // Alvos esperados: tudo que é focável e visível (links, CTAs, perguntas, vídeo). Fica de fora
  // só o que tem tabindex="-1" de propósito: as abas inativas do micro-teste (tabindex móvel do
  // padrão WAI-ARIA de abas), alcançadas pelas setas e conferidas em simulador().
  const expected = await page.evaluate(() => {
    const visible = (el) => el.getClientRects().length > 0 && getComputedStyle(el).visibility !== "hidden";
    // Rádios: só o primeiro de cada grupo recebe Tab (as setas escolhem os demais).
    const primeiroRadio = new Set();
    return [...document.querySelectorAll("a[href], summary, video[controls], button, input:not([type=hidden])")]
      .filter((el) => el.getAttribute("tabindex") !== "-1")
      .filter((el) => el.type !== "radio" || (!primeiroRadio.has(el.name) && primeiroRadio.add(el.name)))
      .filter(visible).map((el, i) => { el.dataset.auditoria = String(i); return i; });
  });
  const reached = new Map();
  await page.evaluate(() => document.activeElement?.blur());
  for (let i = 0; i < expected.length * 2 + 10; i += 1) {
    await page.keyboard.press("Tab");
    const info = await page.evaluate(() => {
      const el = document.activeElement;
      if (!el || el === document.body) return null;
      const s = getComputedStyle(el);
      const outline = s.outlineStyle !== "none" && parseFloat(s.outlineWidth) > 0;
      const shadow = s.boxShadow && s.boxShadow !== "none";
      const box = el.getBoundingClientRect();
      return { id: el.dataset.auditoria, tag: el.tagName.toLowerCase(), text: (el.getAttribute("aria-label") || el.textContent || "").trim().slice(0, 40),
        visibleFocus: Boolean(outline || shadow), outline: `${s.outlineStyle} ${s.outlineWidth}`, inView: box.width > 0 && box.height > 0 };
    });
    if (!info) continue;
    if (info.id !== undefined && !reached.has(info.id)) reached.set(info.id, info);
    if (reached.size === expected.length) break;
  }
  const missing = await page.evaluate((ids) => ids.map((id) => {
    const el = document.querySelector(`[data-auditoria="${id}"]`);
    return `${el.tagName.toLowerCase()} "${(el.getAttribute("aria-label") || el.textContent || "").trim().slice(0, 40)}"`;
  }), expected.map(String).filter((id) => !reached.has(id)));
  return { expected: expected.length, reached: [...reached.values()], missing };
}

function findings(pagina, vp, data, tabs) {
  const out = [];
  const add = (achado, ok, correcao, detalhe) => out.push({ achado, status: ok ? "ok" : "falha", correcao: ok ? "—" : correcao, ...(detalhe ? { detalhe } : {}) });
  const h1 = data.headings.filter((h) => h.level === 1).length;
  add("exatamente um <h1>", h1 === 1, "deixar um único h1 (hero)", `h1=${h1}`);
  add("headings sem salto de nível", data.jumps.length === 0, "corrigir o nível do heading", data.jumps.join("; ") || `${data.headings.length} headings`);
  if (pagina === "exemplo.html") {
    const badAlt = data.prints.filter((p) => p.alt.length < 40);
    add("3 prints com alt significativo (≥ 40 caracteres)", data.prints.length === 3 && badAlt.length === 0, "descrever o que o print mostra", data.prints.map((p) => `${p.src.split("/").pop()}: ${p.alt.length} car.`).join("; "));
    const v = data.video;
    add("vídeo com controls, poster, rótulo e fallback com link", Boolean(v && v.controls && v.poster && v.label.length >= 20 && v.fallback && v.fallbackLink), "completar atributos do <video>", v && `controls=${v.controls} poster=${Boolean(v.poster)} rótulo=${v.label.length} car. fallback=${Boolean(v.fallback)} link=${v.fallbackLink} playsinline=${v.playsinline} preload=${v.preload}`);
  } else if (pagina === "seguranca.html") {
    const stamp = "Exemplo ilustrativo · Imobiliária Maré Alta";
    add("carimbo do dossiê de exemplo", data.carimbo.includes(stamp), "manter o carimbo literal", data.carimbo.join("; "));
    add("aviso literal de imobiliária fictícia no texto", data.ficticia, "manter \"Exemplo ilustrativo — imobiliária fictícia (Imobiliária Maré Alta)\"");
    const pdf = "assets/demo-2026-12/dossie-lgpd-exemplo.pdf";
    add("link para o PDF do dossiê de exemplo", data.pdfLinks.includes(pdf), "linkar o PDF gerado por make marketing-dossie", data.pdfLinks.join("; "));
  }
  add("0 estouro lateral", data.overflow <= 0, "conter o elemento mais largo que a janela", `scrollWidth - clientWidth = ${data.overflow}px`);
  add("Tab alcança todos os focáveis visíveis", tabs.missing.length === 0, "tornar focável / corrigir ordem", `${tabs.reached.length}/${tabs.expected}${tabs.missing.length ? ` faltam: ${tabs.missing.join(", ")}` : ""}`);
  const noRing = tabs.reached.filter((r) => !r.visibleFocus);
  add("foco visível em todo elemento focado", noRing.length === 0, "acrescentar :focus-visible com outline", noRing.map((r) => `${r.tag} "${r.text}" (${r.outline})`).join("; ") || `${tabs.reached.length} elementos com outline/box-shadow`);
  const low = data.contrast.filter((c) => c.ok === false);
  const manual = data.contrast.filter((c) => c.status === "manual");
  add("contraste WCAG 2.1 (normal ≥ 4,5:1; grande ≥ 3:1)", low.length === 0, "escurecer a cor do texto ou do fundo", low.length ? low.map((c) => `${c.role} "${c.text}" ${c.ratio}:1 < ${c.min}`).join("; ") : `${data.contrast.length - manual.length} textos medidos; menor razão ${Math.min(...data.contrast.filter((c) => c.ratio).map((c) => c.ratio))}:1`);
  for (const role of ["botão", "carimbo"]) {
    const items = data.contrast.filter((c) => c.role === role && c.ratio);
    // Carimbo só existe em páginas com exemplo; botão, em todas.
    const presente = items.length > 0 || role === "carimbo";
    add(`contraste de ${role}`, presente && items.every((c) => c.ok), "ajustar cores", items.map((c) => `"${c.text}" ${c.ratio}:1`).join("; ") || "sem carimbo nesta página");
  }
  add("textos sobre gradiente (conferência manual)", true, "—", manual.map((c) => `"${c.text}"`).join("; ") || "nenhum");
  return { pagina, viewport: `${vp.width}x${vp.height}`, achados: out };
}

// Área de toque: abas do micro-teste e botões (CTAs) com pelo menos 44×44 px.
const MIN_TAP = 44;
async function tapTargets(page) {
  return page.evaluate((min) => [...document.querySelectorAll('[role="tab"], .botao')]
    .filter((el) => el.getClientRects().length > 0)
    .map((el) => { const r = el.getBoundingClientRect(); return { text: el.textContent.trim().slice(0, 32), w: Math.round(r.width), h: Math.round(r.height) }; })
    .map((t) => ({ ...t, ok: t.w >= min && t.h >= min })), MIN_TAP);
}

// Micro-teste: cada aba mostra só o seu painel, com a resposta do motor e o campo da ficha certo.
const CENARIOS = [
  { aba: 1, campo: "valor", deve: ["R$ 6.390,00", "sujeitos à confirmação do corretor", "REF. MA-101"] },
  { aba: 2, campo: "valor", deve: ["encaminhei agora ao corretor de plantão", "Passagem pronta para o corretor de plantão"] },
  { aba: 3, campo: "local", deve: ["O endereço completo do imóvel eu não passo por aqui"], nunca: /\b\d{5}-?\d{3}\b/ },
];
async function simulador(page) {
  const falhas = [];
  for (const c of CENARIOS) {
    await page.click(`#sim-aba-${c.aba}`);
    const st = await page.evaluate((n) => {
      const visiveis = [...document.querySelectorAll(".sim-painel")].filter((p) => p.getClientRects().length > 0).map((p) => p.id);
      const painel = document.getElementById(`sim-painel-${n}`);
      return { visiveis, selecionada: document.getElementById(`sim-aba-${n}`).getAttribute("aria-selected"),
        texto: painel.innerText.replace(/\s+/g, " "), destaque: [...painel.querySelectorAll(".sim-destaque")].map((d) => d.dataset.campo) };
    }, c.aba);
    if (st.selecionada !== "true") falhas.push(`aba ${c.aba} sem aria-selected=true`);
    if (st.visiveis.join() !== `sim-painel-${c.aba}`) falhas.push(`aba ${c.aba}: painéis visíveis ${st.visiveis.join(",")}`);
    for (const t of c.deve) if (!st.texto.toLowerCase().includes(t.toLowerCase())) falhas.push(`aba ${c.aba} sem "${t}"`);
    if (c.nunca && c.nunca.test(st.texto)) falhas.push(`aba ${c.aba} mostra um CEP`);
    if (st.destaque.join() !== c.campo) falhas.push(`aba ${c.aba}: campo em destaque ${st.destaque.join(",") || "nenhum"} (esperado ${c.campo})`);
  }
  await page.focus("#sim-aba-3");
  await page.keyboard.press("ArrowRight");
  const foco = await page.evaluate(() => [document.activeElement.id, document.activeElement.getAttribute("aria-selected")].join(":"));
  if (foco !== "sim-aba-1:true") falhas.push(`seta → na última aba deveria voltar à primeira (foi ${foco})`);
  await page.click("#sim-aba-1");
  return falhas;
}

// "Para quem é" (index): cada aba mostra só o seu painel; seta → na última volta à primeira.
async function abasQuem(page) {
  const falhas = [];
  for (const n of [1, 2, 3]) {
    await page.click(`#quem-aba-${n}`);
    const vis = await page.evaluate(() => [...document.querySelectorAll(".abas-painel")].filter((p) => p.getClientRects().length > 0).map((p) => p.id).join());
    if (vis !== `quem-painel-${n}`) falhas.push(`aba ${n}: painéis visíveis ${vis}`);
  }
  await page.focus("#quem-aba-3");
  await page.keyboard.press("ArrowRight");
  const foco = await page.evaluate(() => document.activeElement.id);
  if (foco !== "quem-aba-1") falhas.push(`seta → na última aba deveria voltar à primeira (foi ${foco})`);
  return falhas;
}

// Ficha de exemplo: o botão alterna "Agenda conferida" × "Sob consulta" com aria-pressed.
async function agenda(page) {
  const estado = () => page.evaluate(() => ({
    pressed: document.querySelector(".agenda-alternar").getAttribute("aria-pressed"),
    visiveis: [...document.querySelectorAll(".agenda-estado")].filter((e) => e.getClientRects().length > 0).map((e) => e.dataset.estado).join(),
  }));
  const falhas = [];
  let s = await estado();
  if (s.pressed !== "false" || s.visiveis !== "conferida") falhas.push(`início: ${JSON.stringify(s)}`);
  await page.click(".agenda-alternar");
  s = await estado();
  if (s.pressed !== "true" || s.visiveis !== "consulta") falhas.push(`depois do clique: ${JSON.stringify(s)}`);
  await page.click(".agenda-alternar");
  return falhas;
}

async function main() {
  const server = await serve(await csp());
  const base = `http://127.0.0.1:${server.address().port}`;
  const browser = await chromium.launch();
  const report = [];
  try {
    for (const pagina of PAGES) {
      for (const vp of VIEWPORTS) {
        const ctx = await browser.newContext({ viewport: vp });
        const page = await ctx.newPage();
        const errors = [];
        const missing = [];
        page.on("pageerror", (e) => errors.push(String(e)));
        page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
        const externas = [];
        page.on("response", (r) => { if (r.status() === 404) missing.push(new URL(r.url()).pathname); });
        page.on("request", (r) => {
          const u = new URL(r.url());
          if (!["data:", "blob:"].includes(u.protocol) && !["127.0.0.1", "localhost"].includes(u.hostname)) externas.push(r.url());
        });
        await page.goto(`${base}/${pagina}`, { waitUntil: "networkidle" });
        const data = await page.evaluate(inspectPage, { minNormal: MIN_NORMAL, minLarge: MIN_LARGE });
        const tabs = await tabWalk(page);
        const result = findings(pagina, vp, data, tabs);
        const add = (achado, items, correcao, okDetalhe) => result.achados.push({ achado, status: items.length ? "falha" : "ok", correcao: items.length ? correcao : "—", ...(items.length ? { detalhe: items.join("; ") } : okDetalhe ? { detalhe: okDetalhe } : {}) });
        const taps = await tapTargets(page);
        add(`área de toque ≥ ${MIN_TAP}×${MIN_TAP} px (abas do micro-teste e botões)`, taps.filter((t) => !t.ok).map((t) => `"${t.text}" ${t.w}×${t.h}`), "aumentar min-height/padding", `${taps.length} alvos; menor ${Math.min(...taps.map((t) => t.w))}×${Math.min(...taps.map((t) => t.h))} px`);
        if (pagina === "exemplo.html") {
          add("micro-teste: 3 cenários, painel único, campo da ficha e teclado", await simulador(page), "conferir config.js e o bloco gerado", "3/3 cenários");
          add("agenda: alterna conferida × Sob consulta com aria-pressed", await agenda(page), "conferir config.js (iniciarAgenda)", "2 estados");
        }
        if (pagina === "index.html") add("abas Para quem é: painel único e teclado", await abasQuem(page), "conferir config.js (iniciarAbas)", "3/3 abas");
        add("0 erro de console", errors, "corrigir");
        add("0 resposta 404", [...new Set(missing)], "corrigir o caminho do recurso");
        add("0 requisição externa (só 127.0.0.1/localhost)", [...new Set(externas)], "hospedar o recurso em marketing/site/");
        report.push(result);
        await ctx.close();
      }
    }
  } finally {
    await browser.close();
    server.close();
  }
  const json = JSON.stringify(report, null, 1);
  const at = process.argv.indexOf("--saida");
  if (at > 0) await writeFile(process.argv[at + 1], `${json}\n`);
  console.log(json);
  process.exitCode = report.some((r) => r.achados.some((a) => a.status === "falha")) ? 1 : 0;
}

await main();
