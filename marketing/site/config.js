/* Assistente Certo · vitrine comercial — configuração e o único JavaScript do site (D140).
 *
 * As 3 primeiras constantes são trocadas por scripts/publicar_landing.sh na VPS (checklist em
 * marketing/README.md); no repositório ficam só os marcadores. As meta tags og:url / og:image NÃO
 * leem daqui: o robô do WhatsApp não executa JavaScript.
 *
 * Regras: sem biblioteca, sem rede, sem telemetria, sem montar HTML por string (só textContent e atributos).
 * Sem JavaScript, tudo continua legível: abas empilhadas, os dois estados da agenda visíveis e o
 * formulário de piloto abre o WhatsApp com uma mensagem padrão.
 */
const SITE_ORIGIN = "https://SEU-SUBDOMINIO.example.com";
/* Só dígitos, com DDI e DDD (ex.: 5548999990000). O DDD 00 abaixo não existe: é marcador. */
const WHATSAPP_NUMBER = "5500000000000";
const WHATSAPP_PREFILL =
  "Olá! Quero conversar sobre um piloto do Assistente Certo.";
/* Botões "Ver demonstração": a ficha de exemplo, sintética e sem login. Link de test-drive não
 * vai aqui: ele é privado, por empresa, e vence. */
const DEMO_URL = "exemplo.html";

(function () {
  "use strict";

  function whatsapp(texto) {
    return "https://wa.me/" + WHATSAPP_NUMBER + "?text=" + encodeURIComponent(texto);
  }

  function aplicarConfiguracao() {
    document.querySelectorAll('[data-cta="whatsapp"]').forEach(function (link) {
      link.setAttribute("href", whatsapp(WHATSAPP_PREFILL));
    });
    document.querySelectorAll('[data-cta="demo"]').forEach(function (link) {
      link.setAttribute("href", DEMO_URL);
    });
    var canonical = document.querySelector('link[rel="canonical"]');
    if (canonical) {
      // Mantém o caminho de cada página (index.html → "/", guia.html → "/guia.html").
      canonical.setAttribute("href", SITE_ORIGIN + new URL(canonical.href).pathname);
    }
    var ano = document.querySelector("[data-ano]");
    if (ano) ano.textContent = String(new Date().getFullYear());
  }

  /* Abas WAI-ARIA (Para quem é, micro-teste): role="tab", aria-selected, setas, Home/End. */
  function iniciarAbas(raiz) {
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

  /* Pedido de piloto: monta a mensagem no aparelho e abre o WhatsApp. Nada vai a este site. */
  function iniciarPiloto(form) {
    var status = form.querySelector(".piloto-status");
    form.addEventListener("submit", function (ev) {
      ev.preventDefault();
      if (!form.reportValidity()) return;
      var nome = form.querySelector("#piloto-nome").value.trim();
      var tipo = form.querySelector('input[name="tipo"]:checked');
      var cidade = form.querySelector("#piloto-cidade").value.trim();
      var texto = "Olá! Sou " + nome + ", de uma operação de " + (tipo ? tipo.value : "turismo") +
        " em " + cidade + ". Quero conversar sobre um piloto do Assistente Certo.";
      if (status) status.textContent = "Abrindo o WhatsApp com a mensagem pronta. Revise antes de enviar.";
      window.location.href = whatsapp(texto);
    });
  }

  /* Ficha de exemplo: alterna "Agenda conferida" × "Sob consulta" (sem JS, os dois aparecem). */
  function iniciarAgenda(raiz) {
    var botao = raiz.querySelector(".agenda-alternar");
    var ok = raiz.querySelector('[data-estado="conferida"]');
    var consulta = raiz.querySelector('[data-estado="consulta"]');
    var status = raiz.querySelector(".agenda-status");
    if (!botao || !ok || !consulta) return;
    raiz.classList.add("com-js");
    botao.hidden = false;
    function mostrar(vencida) {
      botao.setAttribute("aria-pressed", vencida ? "true" : "false");
      botao.textContent = vencida ? "Voltar para agenda conferida" : "Simular agenda vencida (mais de 24 h)";
      ok.hidden = vencida;
      consulta.hidden = !vencida;
      if (status) status.textContent = vencida ? "Agenda vencida: a ficha mostra Sob consulta." : "Agenda conferida nas últimas 24 h.";
    }
    botao.addEventListener("click", function () {
      mostrar(botao.getAttribute("aria-pressed") !== "true");
    });
    mostrar(false);
    if (status) status.textContent = "";
  }

  /* Guia: copiar a mensagem pronta (área de transferência; se não houver, seleciona o texto). */
  function iniciarCopiar(botao) {
    var alvo = document.getElementById(botao.getAttribute("data-copiar"));
    var status = botao.nextElementSibling;
    if (!alvo) return;
    botao.hidden = false;
    botao.addEventListener("click", function () {
      var texto = alvo.textContent.trim();
      function avisar(msg) { if (status) status.textContent = msg; }
      function selecionar() {
        var faixa = document.createRange();
        faixa.selectNodeContents(alvo);
        var sel = window.getSelection();
        sel.removeAllRanges();
        sel.addRange(faixa);
        avisar("Texto selecionado: use Copiar do seu aparelho.");
      }
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(texto).then(function () { avisar("Mensagem copiada."); }, selecionar);
      } else {
        selecionar();
      }
    });
  }

  function pronto() {
    aplicarConfiguracao();
    document.querySelectorAll("[data-abas]").forEach(iniciarAbas);
    document.querySelectorAll("[data-piloto]").forEach(iniciarPiloto);
    document.querySelectorAll("[data-agenda]").forEach(iniciarAgenda);
    document.querySelectorAll("[data-copiar]").forEach(iniciarCopiar);
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", pronto);
  else pronto();
})();
