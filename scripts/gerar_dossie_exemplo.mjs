// Roteiro do dossiê de exemplo da página seguranca.html (`make marketing-dossie`).
//
// Chamado por scripts/gerar_midia_marketing.sh com MM_DRIVER apontando para cá (nunca direto):
// ele sobe o ambiente descartável (Postgres/Redis novos, app e worker reais com FakeLLM, relógio
// congelado), roda o seed fictício e apaga tudo ao sair. Aqui:
//   1. a gestora da "Imobiliária Maré Alta · Litoral Norte" entra no painel e aprova o catálogo
//      fictício (MA-101, MA-102, MA-204, MA-305), pelo mesmo botão que um cliente usa;
//   2. abre o Dossiê LGPD real (`/painel/dossie-lgpd`, D120), acrescenta o carimbo visível
//      "Exemplo real — imobiliária fictícia (Imobiliária Maré Alta)" e imprime em A4 (Chromium);
//   3. portão: no máximo 2 páginas A4, até 400 KB, texto extraível (pdftotext) com o nome da
//      imobiliária e o carimbo, e nenhum dado pessoal real (e-mail fora de .example, sequência
//      de telefone/CPF/CNPJ). Só depois do portão o PDF é copiado para MM_OUT.
import { execFileSync } from "node:child_process";
import { copyFileSync, readFileSync, statSync } from "node:fs";
import { createRequire } from "node:module";
import { join } from "node:path";
import { env, frozenClock, login, totp } from "./marketing_comum.mjs";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");

const BASE = env("MM_BASE_URL");
const SEED = JSON.parse(readFileSync(env("MM_SEED"), "utf8"));
const WORK = env("MM_WORK");
const OUT = env("MM_OUT");
const serverClock = frozenClock(env("MM_CLOCK_FILE"));

export const FILE_NAME = "dossie-lgpd-exemplo.pdf";
const STAMP = "Exemplo real — imobiliária fictícia (Imobiliária Maré Alta)";
const MAX_PAGES = 2;
const MAX_BYTES = 400 * 1024;
// Largura útil da folha A4 com as margens do @page do painel (210 mm − 2 × 12 mm), em px CSS.
const USABLE_WIDTH = Math.floor(((210 - 24) * 96) / 25.4);

// Dado pessoal real que não pode aparecer no texto do PDF. E-mails só do domínio reservado
// .example (RFC 2606); números longos cobrem telefone, CPF, CNPJ e cartão, com ou sem máscara.
const PII_PATTERNS = {
  email_fora_de_example: /[\w.+-]+@(?![\w-]+(\.[\w-]+)*\.example\b)[\w-]+(\.[\w-]+)+/i,
  telefone: /(\+?55\s?)?\(?\d{2}\)?\s?9?\d{4}[-\s]?\d{4}\b/,
  cpf: /\b\d{3}\.\d{3}\.\d{3}-\d{2}\b/,
  cnpj: /\b\d{2}\.\d{3}\.\d{3}\/\d{4}-\d{2}\b/,
  sequencia_longa: /\d{10,}/,
};

async function approveCatalog(page) {
  await page.goto(`${BASE}/painel/dados/${SEED.snapshot_id}`);
  const approve = page.locator('form[action$="/aprovar"] button');
  await Promise.all([page.waitForLoadState("load"), approve.click()]);
  await page.waitForLoadState("networkidle");
}

async function printDossier(page, pdfPath) {
  await page.goto(`${BASE}/painel/dossie-lgpd`);
  await page.emulateMedia({ media: "print" });
  await page.evaluate((stamp) => {
    const mark = document.createElement("p");
    mark.textContent = stamp;
    mark.setAttribute("role", "note");
    mark.style.cssText = "margin:0 0 1.5mm;padding:1mm 2.5mm;border:1.2pt solid #2c6a4a;"
      + "border-radius:2mm;color:#2c6a4a;font-weight:700;font-size:9pt;display:inline-block;";
    document.querySelector(".dossie-cabecalho").prepend(mark);
  }, STAMP);
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  await page.pdf({ path: pdfPath, format: "A4", preferCSSPageSize: true, printBackground: false });
  return overflow;
}

function gate(pdfPath, overflow) {
  const info = execFileSync("pdfinfo", [pdfPath], { encoding: "utf8" });
  const pages = Number(/^Pages:\s+(\d+)/m.exec(info)?.[1] ?? NaN);
  const size = /^Page size:\s+(.+)$/m.exec(info)?.[1] ?? "";
  const bytes = statSync(pdfPath).size;
  const text = execFileSync("pdftotext", ["-layout", pdfPath, "-"], { encoding: "utf8" });
  const flat = text.replace(/\s+/g, " ");
  // O código de verificação (SHA-256 em hex) pode ter dígitos seguidos: fica fora da varredura.
  const scanned = text.replace(/\b[0-9a-f]{32,}\b/gi, "");
  const pii = Object.entries(PII_PATTERNS).filter(([, re]) => re.test(scanned)).map(([k]) => k);
  const checks = {
    paginas_a4_ate_2: pages >= 1 && pages <= MAX_PAGES && /\(A4\)/.test(size),
    ate_400_kb: bytes <= MAX_BYTES,
    texto_tem_imobiliaria: flat.includes("Imobiliária Maré Alta"),
    texto_tem_carimbo: flat.includes(STAMP),
    zero_pii: pii.length === 0,
    sem_estouro_lateral: overflow <= 0,
  };
  const report = { pages, page_size: size, bytes, overflow_px: overflow, pii_encontrado: pii, checks };
  console.log(JSON.stringify(report, null, 1));
  const failed = Object.entries(checks).filter(([, ok]) => !ok).map(([k]) => k);
  if (failed.length) throw new Error(`portão do PDF falhou: ${failed.join(", ")}`);
}

async function main() {
  const browser = await chromium.launch();
  try {
    const context = await browser.newContext({
      viewport: { width: USABLE_WIDTH, height: 1000 }, locale: "pt-BR",
      timezoneId: "America/Sao_Paulo", reducedMotion: "reduce",
    });
    const page = await context.newPage();
    const errors = [];
    page.on("pageerror", (err) => errors.push(String(err)));
    await serverClock.set("2026-12-10T10:05:00-03:00");
    await login(page, {
      base: BASE, email: SEED.gestor_email, password: SEED.password,
      code: () => totp(SEED.totp.gestor, serverClock.now()),
    });
    await approveCatalog(page);
    await serverClock.set("2026-12-10T10:30:00-03:00");
    const draft = join(WORK, FILE_NAME);
    const overflow = await printDossier(page, draft);
    if (errors.length) throw new Error(`erros na página: ${errors.join(" | ")}`);
    gate(draft, overflow);
    copyFileSync(draft, join(OUT, FILE_NAME));
    console.log(`dossiê de exemplo: ${join(OUT, FILE_NAME)}`);
  } finally {
    await browser.close();
  }
}

await main();
