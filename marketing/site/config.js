/* Assistente Certo · landing comercial — configuração centralizada.
 *
 * Troque as 3 primeiras constantes antes de publicar (checklist em marketing/README.md).
 * As meta tags og:url / og:image das páginas NÃO leem daqui: o robô do WhatsApp não executa
 * JavaScript. O scripts/publicar_landing.sh troca o marcador em todos os .html da raiz.
 */
const SITE_ORIGIN = "https://SEU-SUBDOMINIO.example.com";
/* Só dígitos, com DDI e DDD (ex.: 5548999990000). O DDD 00 abaixo não existe: é marcador. */
const WHATSAPP_NUMBER = "5500000000000";
const WHATSAPP_PREFILL =
  "Olá! Quero testar o Assistente Certo com o catálogo da minha imobiliária.";
/* Botões "Ver a demonstração": levam ao vídeo e aos prints da própria página (seção
 * #veja-na-pratica). Link de test-drive não vai aqui: ele é privado, por imobiliária, e vence. */
const DEMO_URL = "#veja-na-pratica";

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
    // Mantém o caminho de cada página (index.html → "/", seguranca.html → "/seguranca.html").
    canonical.setAttribute("href", SITE_ORIGIN + new URL(canonical.href).pathname);
  }
  const ano = document.querySelector("[data-ano]");
  if (ano) {
    ano.textContent = String(new Date().getFullYear());
  }
})();
