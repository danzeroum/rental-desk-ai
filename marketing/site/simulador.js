/* Abas do micro-teste (marketing/DESIGN.md). Sem JS, os três cenários
   aparecem empilhados com título próprio; com JS, viram abas acessíveis
   (role="tab", aria-selected, setas, Home/End). Nada é buscado da rede:
   o conteúdo já está no HTML, gerado por scripts/gerar_simulacao_vitrine.py. */
(function () {
  "use strict";

  function iniciar(raiz) {
    var abas = Array.prototype.slice.call(raiz.querySelectorAll('[role="tab"]'));
    if (!abas.length) return;
    raiz.classList.add("com-js");

    function selecionar(alvo, focar) {
      abas.forEach(function (aba) {
        var ativa = aba === alvo;
        var painel = document.getElementById(aba.getAttribute("aria-controls"));
        aba.setAttribute("aria-selected", ativa ? "true" : "false");
        aba.setAttribute("tabindex", ativa ? "0" : "-1");
        if (painel) painel.hidden = !ativa;
      });
      if (focar) alvo.focus();
    }

    abas.forEach(function (aba, i) {
      aba.addEventListener("click", function () { selecionar(aba, false); });
      aba.addEventListener("keydown", function (ev) {
        var destino = null;
        if (ev.key === "ArrowRight" || ev.key === "ArrowDown") destino = abas[(i + 1) % abas.length];
        else if (ev.key === "ArrowLeft" || ev.key === "ArrowUp") destino = abas[(i - 1 + abas.length) % abas.length];
        else if (ev.key === "Home") destino = abas[0];
        else if (ev.key === "End") destino = abas[abas.length - 1];
        if (destino) {
          ev.preventDefault();
          selecionar(destino, true);
        }
      });
    });

    var inicial = abas.filter(function (a) { return a.getAttribute("aria-selected") === "true"; })[0] || abas[0];
    selecionar(inicial, false);
  }

  function pronto() {
    Array.prototype.forEach.call(document.querySelectorAll("[data-simulacao]"), iniciar);
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", pronto);
  else pronto();
})();
