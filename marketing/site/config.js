/* Assistente Certo · landing comercial — configuração centralizada.
 *
 * Troque estas 4 constantes antes de publicar (checklist em marketing/README.md).
 * As meta tags og:url / og:image do index.html NÃO leem daqui: o robô do WhatsApp não executa
 * JavaScript. Ao trocar SITE_ORIGIN, troque também as URLs absolutas no <head> do index.html.
 */
const SITE_ORIGIN = "https://SEU-SUBDOMINIO.example.com";
/* Só dígitos, com DDI e DDD (ex.: 5548999990000). O DDD 00 abaixo não existe: é marcador. */
const WHATSAPP_NUMBER = "5500000000000";
const WHATSAPP_PREFILL =
  "Olá! Quero testar o Assistente Certo com o catálogo da minha imobiliária.";
/* Link do test-drive ou da demonstração ao vivo (gerado na tela do operador). */
const DEMO_URL = "https://SEU-SUBDOMINIO.example.com/#veja-na-pratica";

(function aplicarConfiguracao() {
  "use strict";
  const whatsapp =
    "https://wa.me/" + WHATSAPP_NUMBER + "?text=" + encodeURIComponent(WHATSAPP_PREFILL);
  document.querySelectorAll('[data-cta="whatsapp"]').forEach(function (link) {
    link.setAttribute("href", whatsapp);
  });
  document.querySelectorAll('[data-cta="demo"]').forEach(function (link) {
    link.setAttribute("href", DEMO_URL);
  });
  const canonical = document.querySelector('link[rel="canonical"]');
  if (canonical) {
    canonical.setAttribute("href", SITE_ORIGIN + "/");
  }
  const ano = document.querySelector("[data-ano]");
  if (ano) {
    ano.textContent = String(new Date().getFullYear());
  }
})();
