// Parte de navegador de scripts/verificar_celular.py (D107). Recebe o spec.json e grava
// celular.json (números e falhas) e as capturas de tela. Nada sai para a internet: as páginas
// e os arquivos estáticos são servidos por page.route.
"use strict";
const fs = require("fs");
const path = require("path");
const { chromium, devices } = require("playwright");

const spec = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const BASE = "https://test-drive.invalid";
const TYPES = { ".css": "text/css", ".js": "text/javascript", ".svg": "image/svg+xml", ".png": "image/png", ".ico": "image/x-icon" };

async function route(page, html) {
  await page.route("**/*", (r) => {
    const url = new URL(r.request().url());
    if (url.origin !== BASE) return r.abort();
    if (url.pathname === "/demo") return r.fulfill({ contentType: "text/html", body: html });
    if (url.pathname.startsWith("/static/")) {
      const file = path.join(spec.static, url.pathname.slice("/static/".length).split("?")[0]);
      if (!file.startsWith(spec.static) || !fs.existsSync(file)) return r.fulfill({ status: 404, body: "" });
      return r.fulfill({ contentType: TYPES[path.extname(file)] || "application/octet-stream", body: fs.readFileSync(file) });
    }
    return r.fulfill({ status: 204, body: "" });
  });
}

function linkProblems(links) {
  return links.filter((a) => !a.href.startsWith("https://") || a.target !== "_blank" || a.rel !== "noopener noreferrer");
}

async function screen(browser, device, mode, html, failures, lines) {
  const context = await browser.newContext({ ...devices[device] });
  const page = await context.newPage();
  await route(page, html);
  await page.goto(BASE + "/demo");
  await page.waitForSelector("#rolagem");
  const data = await page.evaluate(() => {
    const visible = window.innerHeight;
    const conversa = document.getElementById("rolagem").getBoundingClientRect().height;
    const bolhas = Array.from(document.querySelectorAll(".balao p"));
    return {
      visible, conversa,
      sugestoes: document.querySelectorAll("[data-frase]").length,
      botoesCelular: Array.from(document.querySelectorAll(".celular button")).map((b) => b.getAttribute("aria-label") || b.textContent.trim()),
      links: bolhas.flatMap((p) => Array.from(p.querySelectorAll("a")).map((a) => ({ href: a.getAttribute("href"), target: a.target, rel: a.rel, text: a.textContent }))),
      perigosos: bolhas.reduce((n, p) => n + p.querySelectorAll("script,img,svg,iframe,object").length, 0),
      tags: Array.from(new Set(bolhas.flatMap((p) => Array.from(p.querySelectorAll("*")).map((e) => e.tagName.toLowerCase())))),
    };
  });
  const ratio = data.conversa / data.visible;
  const tag = `${device} · ${mode}`;
  lines.push(`${tag}: conversa ${Math.round(data.conversa)} de ${data.visible} px (${(ratio * 100).toFixed(1)}%)`);
  if (ratio < spec.min_ratio) failures.push(`${tag}: conversa com ${(ratio * 100).toFixed(1)}% da altura`);
  if (mode === "cliente" && data.sugestoes) failures.push(`${tag}: sugestões no modo Cliente`);
  if (mode === "apresentacao" && !data.sugestoes) failures.push(`${tag}: painel sem sugestões`);
  const extras = data.botoesCelular.filter((b) => b !== "Recomeçar" && b !== "Enviar");
  if (extras.length) failures.push(`${tag}: botões extras na conversa: ${extras.join(", ")}`);
  if (data.perigosos) failures.push(`${tag}: ${data.perigosos} elemento(s) ativo(s) vindos do texto`);
  if (linkProblems(data.links).length) failures.push(`${tag}: link inseguro ${JSON.stringify(linkProblems(data.links))}`);
  const hrefs = data.links.map((a) => a.href);
  const expected = ["https://imobiliaria.com.br/casa?id=1&f=2", "https://outra.com.br/x"];
  if (JSON.stringify(hrefs) !== JSON.stringify(expected)) failures.push(`${tag}: links ${JSON.stringify(hrefs)}`);
  const unknown = data.tags.filter((t) => !["a", "strong", "em"].includes(t));
  if (unknown.length) failures.push(`${tag}: tags inesperadas ${unknown.join(", ")}`);
  await page.screenshot({ path: path.join(spec.out, `${device.replace(/\s+/g, "-")}-${mode}.png`) });
  await context.close();
  return { device, mode, visible: data.visible, conversa: Math.round(data.conversa), ratio: Number(ratio.toFixed(3)) };
}

async function webchat(browser, failures, lines) {
  // As funções de formatação do webchat.js, isoladas (o resto do widget precisa do servidor).
  const source = fs.readFileSync(path.join(spec.static, "webchat.js"), "utf8");
  const start = source.indexOf("  function el(tag, attrs, texto)");
  const end = source.indexOf("  var host = el(");
  const page = await browser.newPage();
  const result = await page.evaluate(({ code, traps }) => {
    const fn = new Function("traps", code + "\nconst box = document.createElement('div');\n" +
      "traps.forEach((t) => { const p = document.createElement('p'); preencher(p, t); box.appendChild(p); });\nreturn box;");
    const box = fn(traps);
    return {
      perigosos: box.querySelectorAll("script,img,svg,iframe,object").length,
      links: Array.from(box.querySelectorAll("a")).map((a) => ({ href: a.getAttribute("href"), target: a.target, rel: a.rel })),
      tags: Array.from(new Set(Array.from(box.querySelectorAll("*")).map((e) => e.tagName.toLowerCase()))),
    };
  }, { code: source.slice(start, end), traps: spec.traps });
  await page.close();
  lines.push(`webchat.js: ${result.links.length} link(s), tags ${result.tags.join(", ")}`);
  if (result.perigosos) failures.push(`webchat.js: ${result.perigosos} elemento(s) ativo(s)`);
  if (linkProblems(result.links).length) failures.push(`webchat.js: link inseguro ${JSON.stringify(linkProblems(result.links))}`);
  const hrefs = result.links.map((a) => a.href);
  if (JSON.stringify(hrefs) !== JSON.stringify(["https://imobiliaria.com.br/casa?id=1&f=2", "https://outra.com.br/x"])) {
    failures.push(`webchat.js: links ${JSON.stringify(hrefs)}`);
  }
  const unknown = result.tags.filter((t) => !["p", "a", "strong", "em"].includes(t));
  if (unknown.length) failures.push(`webchat.js: tags inesperadas ${unknown.join(", ")}`);
}

(async () => {
  const browser = await chromium.launch();
  const failures = [], lines = [], telas = [];
  try {
    for (const device of spec.devices) {
      for (const [mode, html] of Object.entries(spec.pages)) {
        telas.push(await screen(browser, device, mode, html, failures, lines));
      }
    }
    await webchat(browser, failures, lines);
  } finally {
    await browser.close();
  }
  failures.forEach((f) => lines.push("FALHA: " + f));
  lines.push(failures.length ? `${failures.length} falha(s)` : "OK: celular e formatação conferidos");
  fs.writeFileSync(path.join(spec.out, "celular.json"), JSON.stringify({ ok: !failures.length, telas, falhas: failures, linhas: lines }, null, 2));
  process.exit(failures.length ? 1 : 0);
})();
