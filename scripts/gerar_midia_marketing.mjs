// Roteiro da mídia da landing: dirige o produto real e grava prints, pôster e vídeo.
//
// Chamado por scripts/gerar_midia_marketing.sh (nunca direto): ele sobe o ambiente descartável,
// passa as variáveis MM_* e apaga tudo ao sair. Aqui:
//   1. cenas reais no Chromium em 390×844 (escala 2): o gestor aprova o catálogo fictício no
//      painel; um visitante conversa no /demo/ (motor, catálogo e validador reais, FakeLLM); a
//      ficha chega em /painel/passagens; o operador revoga o link e abre o resumo executivo;
//   2. cada quadro vira uma imagem 720×1280 no "palco" (faixa de legenda no topo e moldura
//      neutra de celular, sem marca), desenhado pelo próprio Chromium a partir de HTML local;
//   3. o ffmpeg monta o MP4 (H.264, sem áudio, faststart) e os WebP (prints e pôster).
// Determinismo: relógio do servidor congelado por cena (libfaketime, arquivo MM_CLOCK_FILE),
// quadros por captura (não por gravação de tela), durações fixas e ffmpeg com uma thread.
import { createHmac } from "node:crypto";
import { execFileSync } from "node:child_process";
import { mkdirSync, readFileSync, writeFileSync, copyFileSync, rmSync } from "node:fs";
import { createRequire } from "node:module";
import { join } from "node:path";
import { pathToFileURL } from "node:url";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");

const env = (name) => {
  const value = process.env[name];
  if (!value) throw new Error(`variável ${name} ausente: rode via scripts/gerar_midia_marketing.sh`);
  return value;
};
const BASE = env("MM_BASE_URL");
const SEED = JSON.parse(readFileSync(env("MM_SEED"), "utf8"));
const WORK = env("MM_WORK");
const OUT = env("MM_OUT");
const CLOCK_FILE = env("MM_CLOCK_FILE");
const PY = env("MM_PY");
const FAKE_ENV = env("MM_FAKE_ENV");
const MODE = process.env.MM_SCRIPT || "completo"; // "sonda": só as telas da Etapa 0

const FRAMES = join(WORK, "quadros");
const SHOTS = join(WORK, "telas");
mkdirSync(FRAMES, { recursive: true });
mkdirSync(SHOTS, { recursive: true });

const VIEWPORT = { width: 390, height: 844 };
const STAMP = "Demonstração real — catálogo fictício";
const pageErrors = [];
const sleep = (ms) => new Promise((done) => setTimeout(done, ms));

// --- Relógio congelado ---------------------------------------------------------------------
let clockOffset = Number(readFileSync(CLOCK_FILE, "utf8").trim());

async function setClock(isoWithZone) {
  const target = Date.parse(isoWithZone);
  clockOffset = Math.round((target - Date.now()) / 1000);
  writeFileSync(CLOCK_FILE, `${clockOffset >= 0 ? "+" : ""}${clockOffset}\n`);
  await sleep(1300); // FAKETIME_CACHE_DURATION=1: todos os processos releem em até 1 s
}
const fakeNow = () => Date.now() + clockOffset * 1000;

// TOTP (RFC 6238, SHA-1, 6 dígitos, 30 s) no relógio do servidor; segredo só deste banco.
function totp(secret) {
  const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
  let bits = "";
  for (const ch of secret.replace(/=+$/, "")) bits += alphabet.indexOf(ch).toString(2).padStart(5, "0");
  const key = Buffer.from(bits.match(/.{8}/g).map((b) => parseInt(b, 2)));
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(BigInt(Math.floor(fakeNow() / 1000 / 30)));
  const mac = createHmac("sha1", key).update(counter).digest();
  const at = mac[mac.length - 1] & 0xf;
  return String((mac.readUInt32BE(at) & 0x7fffffff) % 1_000_000).padStart(6, "0");
}

// --- Navegador -----------------------------------------------------------------------------
async function newPhone(browser) {
  const context = await browser.newContext({
    viewport: VIEWPORT, deviceScaleFactor: 2, isMobile: true, hasTouch: true,
    locale: "pt-BR", timezoneId: "America/Sao_Paulo", reducedMotion: "reduce",
  });
  const page = await context.newPage();
  page.on("console", (msg) => { if (msg.type() === "error") console.error(`[console] ${msg.text()}`); });
  page.on("pageerror", (err) => { pageErrors.push(String(err)); console.error(`[pageerror] ${err}`); });
  return { context, page };
}

async function login(page, email, secret) {
  await page.goto(`${BASE}/login`);
  await page.fill('input[name="email"]', email);
  await page.fill('input[name="password"]', SEED.password);
  await Promise.all([page.waitForURL(/\/login\/totp/), page.click("button.largo")]);
  await page.fill('input[name="code"]', totp(secret));
  await Promise.all([page.waitForURL((u) => !u.pathname.startsWith("/login")), page.click("button.largo")]);
}

const csrfOf = async (context) =>
  (await context.cookies()).find((c) => c.name === "rd_csrf")?.value ?? "";

// Seed com o relógio parado num instante fixo (sem "@" o libfaketime não deixa o tempo andar).
function runSeed(args, frozenAt) {
  const out = join(WORK, `seed-${args[0]}.json`);
  const clock = join(WORK, `relogio-${args[0]}`);
  writeFileSync(clock, `${frozenAt}\n`);
  execFileSync("env", [...FAKE_ENV.split(" "), `FAKETIME_TIMESTAMP_FILE=${clock}`, PY,
    "scripts/marketing_demo_seed.py", "--saida", out, ...args],
    { stdio: ["ignore", "ignore", "inherit"] });
  return JSON.parse(readFileSync(out, "utf8"));
}

// --- Quadros -------------------------------------------------------------------------------
// Cada quadro: tela capturada (ou cartão) + legenda + duração. Quadros iguais em sequência
// viram um só, com a soma das durações (o vídeo fica igual e o concat fica menor).
const timeline = [];
let shotCount = 0;

async function shot(page, name) {
  const file = join(SHOTS, `${String(++shotCount).padStart(4, "0")}-${name}.png`);
  await page.evaluate(() => document.fonts.ready);
  await page.screenshot({ path: file, animations: "disabled", caret: "hide" });
  return file;
}

function hold(kind, payload, caption, ms) {
  const last = timeline.at(-1);
  if (last && last.kind === kind && last.caption === caption && last.screen && payload.screen
      && readFileSync(last.screen).equals(readFileSync(payload.screen))) {
    last.ms += ms;
    return;
  }
  timeline.push({ kind, caption, ms, ...payload });
}
const frame = async (page, caption, ms, name = "tela") =>
  hold("tela", { screen: await shot(page, name) }, caption, ms);

async function scrollSteps(page, caption, { to, steps = 8, stepMs = 90, selector = null }) {
  const read = () => page.evaluate((sel) => {
    const el = sel ? document.querySelector(sel) : document.scrollingElement;
    return { top: el.scrollTop, max: el.scrollHeight - el.clientHeight };
  }, selector);
  const { top, max } = await read();
  const goal = Math.max(0, Math.min(max, to === "fim" ? max : to));
  for (let i = 1; i <= steps; i += 1) {
    const eased = 0.5 - Math.cos((Math.PI * i) / steps) / 2;
    const y = Math.round(top + (goal - top) * eased);
    await page.evaluate(([sel, v]) => {
      const el = sel ? document.querySelector(sel) : document.scrollingElement;
      el.scrollTop = v;
    }, [selector, y]);
    await frame(page, caption, stepMs, "rolagem");
  }
}

async function typeInto(page, selector, text, caption) {
  for (let i = 2; i <= text.length + 1; i += 2) {
    await page.fill(selector, text.slice(0, i));
    await frame(page, caption, 70, "digitando");
  }
}

// --- Cenas ---------------------------------------------------------------------------------
const CAPTIONS = {
  aprova: "1 · A imobiliária confere e aprova o próprio catálogo",
  conversa: "2 · O cliente pergunta; preço e código saem do catálogo",
  decide: "2 · Quando decide, o assistente chama o corretor",
  ficha: "3 · A ficha chega pronta no painel do corretor",
  resumo: "4 · Resumo executivo, sem dados pessoais",
};
const prints = {};

async function sceneApproval(gestor) {
  await setClock("2026-12-10T10:00:00-03:00");
  await gestor.page.goto(`${BASE}/painel/dados/${SEED.snapshot_id}`);
  await frame(gestor.page, CAPTIONS.aprova, 3600);
  await scrollSteps(gestor.page, CAPTIONS.aprova, { to: "fim", steps: 14, stepMs: 110 });
  await frame(gestor.page, CAPTIONS.aprova, 2400);
  const approve = gestor.page.locator(`form[action$="/aprovar"] button`);
  await approve.focus();
  await frame(gestor.page, CAPTIONS.aprova, 900, "foco");
  await Promise.all([gestor.page.waitForLoadState("load"), approve.click()]);
  await gestor.page.waitForLoadState("networkidle");
  await frame(gestor.page, CAPTIONS.aprova, 3600, "aprovado");
}

async function waitReply(page, before) {
  await page.waitForFunction((n) => {
    const box = document.querySelector("#conversa .mensagens");
    if (!box) return false;
    const total = box.dataset.total || "";
    return !total.endsWith("t") && Number(total) > n;
  }, before, { timeout: 30000, polling: 200 });
  await page.evaluate(() => { const c = document.getElementById("rolagem"); c.scrollTop = 0; });
}

const messageCount = (page) => page.evaluate(
  () => Number((document.querySelector("#conversa .mensagens")?.dataset.total || "0").replace("t", "")));

async function send(page, text, caption) {
  await typeInto(page, "#texto", text, caption);
  await frame(page, caption, 500);
  const before = await messageCount(page);
  await Promise.all([
    page.waitForResponse((r) => r.url().endsWith("/demo/enviar")),
    page.click('form.escrever button'),
  ]);
  await page.evaluate(() => { const c = document.getElementById("rolagem"); c.scrollTop = c.scrollHeight; });
  await frame(page, caption, 1300, "enviado");
  return before;
}

async function sceneChat(visitor, link) {
  const { page } = visitor;
  await setClock("2026-12-10T10:05:00-03:00");
  // O mesmo cookie que /demo/entrar/{token} grava (o seed criou o visitante com telefone fixo).
  const url = new URL(BASE);
  await visitor.context.addCookies([{ name: "rd_demo", value: link.cookie, domain: url.hostname,
    path: "/demo", httpOnly: true, secure: true, sameSite: "Lax" }]);
  await page.goto(`${BASE}/demo`);
  await page.waitForSelector("#conversa .mensagens");
  await frame(page, CAPTIONS.conversa, 2400);
  const first = "Oi! Procuro casa para 6 pessoas de 10/01 a 15/01, com piscina";
  const before = await send(page, first, CAPTIONS.conversa);
  await waitReply(page, before + 1);
  await scrollIntoReply(page, CAPTIONS.conversa);
  prints.conversa = await shot(page, "print-conversa");
  await setClock("2026-12-10T10:06:00-03:00");
  const again = await send(page, "Quero a primeira", CAPTIONS.decide);
  await waitReply(page, again + 1);
  await page.waitForSelector(".passagem", { timeout: 30000 });
  await page.evaluate(() => { const c = document.getElementById("rolagem"); c.scrollTop = c.scrollHeight; });
  await frame(page, CAPTIONS.decide, 4600, "passagem");
  await visitor.context.close(); // a página fica consultando /demo/conversa; o link vai ser revogado
}

async function scrollIntoReply(page, caption) {
  // Começa no balão da pergunta e desce devagar pelos cards (o leitor precisa de tempo).
  const top = await page.evaluate(() => {
    const box = document.getElementById("rolagem");
    const mine = [...document.querySelectorAll("#conversa .balao.meu")].at(-1);
    if (!mine) return 0;
    return Math.max(0, Math.round(mine.getBoundingClientRect().top - box.getBoundingClientRect().top
      + box.scrollTop - 10));
  });
  await page.evaluate((v) => { document.getElementById("rolagem").scrollTop = v; }, top);
  await frame(page, caption, 5000, "resposta");
  const max = await page.evaluate(() => {
    const c = document.getElementById("rolagem");
    return c.scrollHeight - c.clientHeight;
  });
  for (let y = top + 220; y < max; y += 220) {
    await scrollSteps(page, caption, { to: y, steps: 6, stepMs: 80, selector: "#rolagem" });
    await frame(page, caption, 2600, "cards");
  }
  await page.evaluate((v) => { document.getElementById("rolagem").scrollTop = v; }, top);
}

async function sceneHandoff(gestor) {
  // 10:09:30: a ficha mostra "Esperando há 3 min" com folga dos dois lados do minuto.
  await setClock("2026-12-10T10:09:30-03:00");
  await gestor.page.goto(`${BASE}/painel/passagens`);
  await gestor.page.waitForLoadState("networkidle");
  await frame(gestor.page, CAPTIONS.ficha, 6500);
  prints.passagem = await shot(gestor.page, "print-passagem");
}

async function sceneSummary(operator, link) {
  await setClock("2026-12-10T10:15:00-03:00");
  const csrf = await csrfOf(operator.context);
  const revoked = await operator.page.request.post(`${BASE}/operador/demo/${link.link_id}/revogar`,
    { form: { csrf }, headers: { origin: BASE }, maxRedirects: 0 });
  if (revoked.status() >= 400) throw new Error(`revogar falhou: HTTP ${revoked.status()}`);
  await operator.page.goto(`${BASE}/operador/demo/${link.link_id}/resumo`);
  await operator.page.waitForLoadState("networkidle");
  await frame(operator.page, CAPTIONS.resumo, 2600);
  const title = await operator.page.evaluate(() =>
    Math.round(document.querySelector("main h1, h1").getBoundingClientRect().top + window.scrollY - 16));
  await scrollSteps(operator.page, CAPTIONS.resumo, { to: title, steps: 8, stepMs: 100 });
  await frame(operator.page, CAPTIONS.resumo, 3400);
  prints.resumo = await shot(operator.page, "print-resumo");
  await scrollSteps(operator.page, CAPTIONS.resumo, { to: "fim", steps: 16, stepMs: 120 });
  await frame(operator.page, CAPTIONS.resumo, 4600);
}

// --- Palco: composição 720×1280 e prints -----------------------------------------------------
const STAGE_HTML = `<!doctype html><html lang="pt-BR"><head><meta charset="utf-8"><style>
  * { box-sizing: border-box; margin: 0; }
  html, body { background: #eef3f1; font-family: "Inter", "DejaVu Sans", sans-serif; }
  .palco { position: relative; overflow: hidden; background: linear-gradient(180deg, #f6faf8, #e3ece8); }
  .legenda { position: absolute; left: 0; right: 0; top: 0; display: flex; align-items: center;
    justify-content: center; text-align: center; background: #0b3d35; color: #fff; font-weight: 700; }
  .carimbo { display: inline-block; border: 2px solid currentColor; border-radius: 999px;
    font-weight: 600; letter-spacing: .01em; }
  .celular { position: absolute; left: 50%; transform: translateX(-50%); background: #1d2523;
    box-shadow: 0 18px 40px rgba(10, 40, 34, .22); }
  .celular img { display: block; width: 100%; height: 100%; object-fit: cover; object-position: top; }
  .tela { overflow: hidden; background: #fff; height: 100%; }
  .cartao { position: absolute; inset: 0; display: flex; flex-direction: column; align-items: center;
    justify-content: center; text-align: center; color: #0b3d35; padding: 0 64px; }
</style></head><body><div id="palco" class="palco"></div></body></html>`;

function stageMarkup(item, layout) {
  if (item.kind === "fim") {
    return `<div class="cartao">
      <h1 style="font-size:52px;line-height:1.15;margin-bottom:30px">Catálogo aprovado, conversa atendida, corretor avisado</h1>
      <p style="font-size:30px;line-height:1.35;margin-bottom:46px">Telas reais do produto. A imobiliária, os imóveis e o cliente desta demonstração são inventados.</p>
      <span class="carimbo" style="font-size:28px;padding:14px 28px;background:#fff;white-space:nowrap">${STAMP}</span>
    </div>`;
  }
  if (item.kind === "cartao") {
    return `<div class="cartao">
      <p style="font-size:34px;font-weight:600;opacity:.8">Veja na prática</p>
      <h1 style="font-size:60px;line-height:1.12;margin:22px 0 30px">O assistente de reservas, funcionando de verdade</h1>
      <p style="font-size:30px;line-height:1.35;margin-bottom:46px">Painel e conversa reais, com o catálogo de uma imobiliária inventada: Maré Alta · Litoral Norte</p>
      <span class="carimbo" style="font-size:28px;padding:14px 28px;background:#fff;white-space:nowrap">${STAMP}</span>
    </div>`;
  }
  const { band, phone } = layout;
  const caption = band ? `<div class="legenda" style="height:${band.h}px;font-size:${band.font}px;line-height:1.22;padding:0 ${band.pad}px">${item.caption}</div>` : "";
  const stamp = layout.stamp ? `<span class="carimbo" style="position:absolute;left:50%;transform:translateX(-50%);bottom:${layout.stamp.bottom}px;font-size:${layout.stamp.font}px;padding:${layout.stamp.pad};color:#0b3d35;background:#ffffffd9;white-space:nowrap">${STAMP}</span>` : "";
  return `${caption}<div class="celular" style="top:${phone.top}px;width:${phone.w + 2 * phone.bezel}px;height:${phone.h + 2 * phone.bezel}px;padding:${phone.bezel}px;border-radius:${phone.radius}px">
      <div class="tela" style="border-radius:${phone.radius - phone.bezel}px"><img src="${pathToFileURL(item.screen).href}" alt=""></div>
    </div>${stamp}`;
}

// Vídeo 720×1280: faixa de 200 px (legenda ≥ 44 px, ~19 px num celular de 320 px), tela do
// celular 474×1026 (proporção de 390×844), carimbo discreto embaixo.
const VIDEO = { w: 720, h: 1280, band: { h: 196, font: 44, pad: 40 },
  phone: { top: 214, w: 474, h: 1026, bezel: 11, radius: 46 }, stamp: { bottom: 8, font: 0, pad: "0" } };
VIDEO.stamp = null; // no vídeo o carimbo fica no cartão de abertura e na página
// Prints (exibidos com ~300 px de largura na landing; gravados em 2×): só o celular.
const PRINT = { w: 340, h: 700, band: null, phone: { top: 8, w: 312, h: 675, bezel: 6, radius: 28 } };
PRINT.phone.left = 0;

async function compose(browser) {
  const ctx = await browser.newContext({ viewport: { width: VIDEO.w, height: VIDEO.h }, deviceScaleFactor: 1 });
  const stage = await ctx.newPage();
  const stageFile = join(WORK, "palco.html");
  writeFileSync(stageFile, STAGE_HTML);
  await stage.goto(pathToFileURL(stageFile).href);
  const render = async (item, layout, file, dsf = 1) => {
    await stage.setViewportSize({ width: layout.w, height: layout.h });
    await stage.evaluate(([html, w, h]) => {
      const p = document.getElementById("palco");
      p.style.width = `${w}px`; p.style.height = `${h}px`; p.innerHTML = html;
      return Promise.all([...p.querySelectorAll("img")].map((i) => i.decode()));
    }, [stageMarkup(item, layout), layout.w, layout.h]);
    await stage.evaluate(() => document.fonts.ready);
    await stage.screenshot({ path: file, animations: "disabled", clip: { x: 0, y: 0, width: layout.w, height: layout.h }, scale: dsf === 1 ? "css" : "device" });
  };
  const lines = [];
  for (const [i, item] of timeline.entries()) {
    const file = join(FRAMES, `${String(i).padStart(4, "0")}.png`);
    await render(item, VIDEO, file);
    lines.push(`file '${file}'`, `duration ${(item.ms / 1000).toFixed(3)}`);
  }
  lines.push(`file '${join(FRAMES, `${String(timeline.length - 1).padStart(4, "0")}.png`)}'`);
  writeFileSync(join(WORK, "quadros.txt"), `${lines.join("\n")}\n`);
  await ctx.close();
  // Prints em 2× (retina): contexto próprio com escala 2.
  const pctx = await browser.newContext({ viewport: { width: PRINT.w, height: PRINT.h }, deviceScaleFactor: 2 });
  const pstage = await pctx.newPage();
  await pstage.goto(pathToFileURL(stageFile).href);
  const printPng = {};
  for (const [name, screen] of Object.entries(prints)) {
    await pstage.evaluate(([html, w, h]) => {
      const p = document.getElementById("palco");
      p.style.width = `${w}px`; p.style.height = `${h}px`; p.style.background = "transparent";
      document.body.style.background = "#f6f4ef"; // --fundo da landing
      p.innerHTML = html;
      return Promise.all([...p.querySelectorAll("img")].map((i) => i.decode()));
    }, [stageMarkup({ kind: "tela", screen }, PRINT), PRINT.w, PRINT.h]);
    printPng[name] = join(WORK, `print-${name}.png`);
    await pstage.screenshot({ path: printPng[name], animations: "disabled" });
  }
  await pctx.close();
  return printPng;
}

// --- ffmpeg ---------------------------------------------------------------------------------
const ffmpeg = (args) => execFileSync("ffmpeg", ["-hide_banner", "-loglevel", "error", "-y", ...args], { stdio: "inherit" });

function encodeWebp(input, output, quality) {
  ffmpeg(["-i", input, "-c:v", "libwebp", "-lossless", "0", "-quality", String(quality),
    "-compression_level", "6", "-preset", "picture", "-map_metadata", "-1", "-threads", "1", output]);
}

function encodeVideo(output) {
  ffmpeg(["-f", "concat", "-safe", "0", "-i", join(WORK, "quadros.txt"),
    "-vf", "fps=30,format=yuv420p", "-c:v", "libx264", "-preset", "slow", "-crf", "26",
    "-profile:v", "main", "-level", "3.1", "-pix_fmt", "yuv420p", "-an",
    "-movflags", "+faststart", "-map_metadata", "-1", "-map_chapters", "-1",
    "-fflags", "+bitexact", "-flags:v", "+bitexact", "-threads", "1",
    "-x264-params", "threads=1:lookahead-threads=1", output]);
}

// --- Principal ------------------------------------------------------------------------------
async function main() {
  const browser = await chromium.launch();
  try {
    const gestor = await newPhone(browser);
    const operator = await newPhone(browser);
    const visitor = await newPhone(browser);
    await setClock("2026-12-10T09:58:00-03:00");
    await login(gestor.page, SEED.gestor_email, SEED.totp.gestor);
    await login(operator.page, SEED.operator_email, SEED.totp.operator);
    hold("cartao", {}, "", 5000);
    await sceneApproval(gestor);
    await setClock("2026-12-10T10:03:00-03:00");
    const link = runSeed(["link", "--tenant-id", SEED.tenant_id, "--operator-id", SEED.operator_id],
    "2026-12-10 10:03:00");
    await sceneChat(visitor, link);
    await sceneHandoff(gestor);
    await sceneSummary(operator, link);
    hold("fim", {}, "", 4500);
    const total = timeline.reduce((s, f) => s + f.ms, 0);
    console.log(`roteiro: ${timeline.length} quadros distintos, ${(total / 1000).toFixed(1)} s`);
    if (MODE === "sonda") {
      for (const [name, file] of Object.entries(prints)) copyFileSync(file, join(OUT, `sonda-${name}.png`));
      return;
    }
    const printPng = await compose(browser);
    const posterPng = join(WORK, "poster.png");
    copyFileSync(join(FRAMES, "0000.png"), posterPng);
    encodeWebp(printPng.conversa, join(OUT, "print-1-conversa.webp"), 80);
    encodeWebp(printPng.passagem, join(OUT, "print-2-passagem.webp"), 80);
    encodeWebp(printPng.resumo, join(OUT, "print-3-resumo.webp"), 80);
    encodeWebp(posterPng, join(OUT, "demo-poster.webp"), 78);
    encodeVideo(join(OUT, "demo-pratica.mp4"));
    rmSync(FRAMES, { recursive: true, force: true });
  } finally {
    await browser.close();
  }
}

await main();
