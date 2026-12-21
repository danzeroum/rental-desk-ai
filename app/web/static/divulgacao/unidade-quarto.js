/* Tela-Ponte unidade_quarto (D135): copiar a senha do Wi-Fi e beacons anônimos.
   Arquivo estático (CSP script-src 'self'): nada inline, só addEventListener com delegação.
   O beacon não leva corpo: o servidor só aceita o nome do evento da lista fechada. */
(function () {
  "use strict";

  function enviar(raiz, evento, vinculo) {
    var base = raiz.getAttribute("data-beacon");
    if (!base || !navigator.sendBeacon) return;
    try { navigator.sendBeacon(base + evento + (vinculo ? "/" + vinculo : "")); } catch (e) { /* fail-open */ }
  }

  function avisar(botao, texto) {
    var status = botao.parentNode.querySelector(".uq-status");
    if (status) status.textContent = texto;
  }

  function copiar(raiz, botao) {
    var senha = botao.getAttribute("data-copiar") || "";
    var falhou = function () { avisar(botao, "Não deu para copiar aqui: a senha está escrita acima."); };
    if (!navigator.clipboard || !window.isSecureContext) { falhou(); return; }
    navigator.clipboard.writeText(senha).then(function () {
      avisar(botao, "Senha copiada. Cole na tela do Wi-Fi do seu aparelho.");
      enviar(raiz, "wifi_copied");
    }, falhou);
  }

  function iniciar() {
    var raiz = document.querySelector("main.uq");
    if (!raiz) return;
    raiz.addEventListener("click", function (ev) {
      var botao = ev.target.closest ? ev.target.closest("[data-copiar]") : null;
      if (botao) { ev.preventDefault(); copiar(raiz, botao); }
    });
    raiz.addEventListener("toggle", function (ev) {
      var alvo = ev.target;
      if (!alvo || !alvo.open || alvo.getAttribute("data-enviado")) return;
      var evento = alvo.getAttribute("data-evento");
      if (!evento) return;
      alvo.setAttribute("data-enviado", "1");
      enviar(raiz, evento, alvo.getAttribute("data-vinculo"));
    }, true);
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", iniciar);
  else iniciar();
})();
