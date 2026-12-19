// Peças comuns dos roteiros de marketing chamados por scripts/gerar_midia_marketing.sh:
// variáveis MM_*, relógio do servidor congelado (libfaketime) e login do painel com TOTP.
// Usado por scripts/gerar_midia_marketing.mjs (mídia, D125) e scripts/gerar_dossie_exemplo.mjs.
import { createHmac } from "node:crypto";
import { readFileSync, writeFileSync } from "node:fs";

export const env = (name) => {
  const value = process.env[name];
  if (!value) throw new Error(`variável ${name} ausente: rode via scripts/gerar_midia_marketing.sh`);
  return value;
};

export const sleep = (ms) => new Promise((done) => setTimeout(done, ms));

// O arquivo guarda o deslocamento (s) que app, worker e Postgres somam ao relógio real.
export function frozenClock(file) {
  let offset = Number(readFileSync(file, "utf8").trim());
  return {
    async set(isoWithZone) {
      offset = Math.round((Date.parse(isoWithZone) - Date.now()) / 1000);
      writeFileSync(file, `${offset >= 0 ? "+" : ""}${offset}\n`);
      await sleep(1300); // FAKETIME_CACHE_DURATION=1: todos os processos releem em até 1 s
    },
    now: () => Date.now() + offset * 1000,
  };
}

// TOTP (RFC 6238, SHA-1, 6 dígitos, 30 s) no relógio do servidor; segredo só deste banco.
export function totp(secret, nowMs) {
  const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
  let bits = "";
  for (const ch of secret.replace(/=+$/, "")) bits += alphabet.indexOf(ch).toString(2).padStart(5, "0");
  const key = Buffer.from(bits.match(/.{8}/g).map((b) => parseInt(b, 2)));
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(BigInt(Math.floor(nowMs / 1000 / 30)));
  const mac = createHmac("sha1", key).update(counter).digest();
  const at = mac[mac.length - 1] & 0xf;
  return String((mac.readUInt32BE(at) & 0x7fffffff) % 1_000_000).padStart(6, "0");
}

export async function login(page, { base, email, password, code }) {
  await page.goto(`${base}/login`);
  await page.fill('input[name="email"]', email);
  await page.fill('input[name="password"]', password);
  await Promise.all([page.waitForURL(/\/login\/totp/), page.click("button.largo")]);
  await page.fill('input[name="code"]', code());
  await Promise.all([page.waitForURL((u) => !u.pathname.startsWith("/login")), page.click("button.largo")]);
}
