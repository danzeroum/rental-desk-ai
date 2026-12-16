// Test-drive (D106): limpa o campo depois de enviar, Enter envia (Shift+Enter quebra a linha),
// o campo cresce até 5 linhas e a conversa rola até o fim quando chega mensagem nova.
(function () {
  "use strict";
  var visto = null;
  function rolar() {
    var caixa = document.getElementById("rolagem");
    var lista = caixa && caixa.querySelector(".mensagens");
    if (!lista) return;
    var total = lista.getAttribute("data-total");
    if (visto !== total) {
      caixa.scrollTop = caixa.scrollHeight;
      visto = total;
    }
  }
  function crescer(campo) {
    campo.style.height = "auto";
    campo.style.height = Math.min(campo.scrollHeight, 120) + "px";
  }
  document.addEventListener("htmx:afterRequest", function (evento) {
    var form = evento.detail.elt;
    if (form && form.hasAttribute && form.hasAttribute("data-limpar") && evento.detail.successful) {
      form.reset();
      var campo = form.querySelector("textarea");
      if (campo) { crescer(campo); campo.focus(); }
    }
  });
  document.addEventListener("keydown", function (evento) {
    var campo = evento.target;
    if (campo && campo.id === "texto" && evento.key === "Enter" && !evento.shiftKey && !evento.isComposing) {
      evento.preventDefault();
      if (campo.value.trim()) campo.form.requestSubmit();
    }
  });
  document.addEventListener("input", function (evento) {
    if (evento.target && evento.target.id === "texto") crescer(evento.target);
  });
  // Painel da Apresentação: a sugestão só preenche o campo; quem envia é a pessoa.
  document.addEventListener("click", function (evento) {
    var botao = evento.target && evento.target.closest ? evento.target.closest("[data-frase]") : null;
    var campo = document.getElementById("texto");
    if (!botao || !campo) return;
    campo.value = botao.getAttribute("data-frase");
    crescer(campo);
    campo.focus();
  });
  document.addEventListener("htmx:afterSettle", rolar);
  document.addEventListener("htmx:oobAfterSwap", rolar);
  document.addEventListener("DOMContentLoaded", rolar);
})();
