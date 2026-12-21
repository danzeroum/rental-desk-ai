// Botões “Imprimir / Salvar em PDF” das folhas A4 (placa e ficha).
// Sem script inline: CSP estrita — o listener entra por atributo data-*.
(function () {
  "use strict";
  var botoes = document.querySelectorAll("[data-imprimir]");
  for (var i = 0; i < botoes.length; i++) {
    botoes[i].addEventListener("click", function (ev) {
      ev.preventDefault();
      window.print();
    });
  }
})();
