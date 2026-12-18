// Painel · confirmação antes de ação perigosa (Fase 0 do redesenho, WCAG 2.1 AA).
//
// Arquivo estático, sem dependências, carregado com defer. CSP (script-src 'self'): nada inline;
// o comportamento vem de data-atributos no <form>:
//   data-confirmar="Remover Ana da equipe?"          título do diálogo (nomeia o alvo)
//   data-confirmar-detalhe="A pessoa perde o acesso…" frase de consequência (opcional)
//   data-confirmar-botao="Remover"                   rótulo do botão de confirmar (opcional)
//   data-confirmar-digitar="APAGAR"                  exige digitar a palavra (opcional)
// Sem JS (ou navegador sem <dialog>) o formulário envia direto: o servidor continua sendo a
// última barreira. Cancelar (ou Esc) fecha o diálogo sem enviar nada.
(function () {
  "use strict";

  var dialogo = null;

  function montarDialogo() {
    var d = document.createElement("dialog");
    d.className = "confirmar";
    d.setAttribute("aria-labelledby", "confirmar-titulo");
    d.setAttribute("aria-describedby", "confirmar-detalhe");
    d.innerHTML =
      '<h2 id="confirmar-titulo"></h2>' +
      '<p class="dica" id="confirmar-detalhe"></p>' +
      '<label data-digitar hidden><span></span><input autocomplete="off"></label>' +
      '<div class="acoes">' +
      '<button type="button" class="secundario" data-cancelar>Cancelar</button>' +
      '<button type="button" class="perigo" data-ok></button>' +
      "</div>";
    document.body.appendChild(d);
    return d;
  }

  function enviar(form, submitter) {
    form.dataset.confirmado = "1";
    if (submitter && submitter.name) {
      // O botão que disparou o envio (ex.: action=pausar) precisa ir junto.
      var extra = document.createElement("input");
      extra.type = "hidden";
      extra.name = submitter.name;
      extra.value = submitter.value;
      form.appendChild(extra);
    }
    if (form.requestSubmit) form.requestSubmit();
    else form.submit();
  }

  document.addEventListener("submit", function (ev) {
    var form = ev.target;
    if (!(form instanceof HTMLFormElement) || !form.dataset.confirmar) return;
    if (form.dataset.confirmado) return;
    if (typeof HTMLDialogElement !== "function") return;
    ev.preventDefault();
    dialogo = dialogo || montarDialogo();

    dialogo.querySelector("h2").textContent = form.dataset.confirmar;
    dialogo.querySelector("#confirmar-detalhe").textContent = form.dataset.confirmarDetalhe || "";
    var ok = dialogo.querySelector("[data-ok]");
    ok.textContent = form.dataset.confirmarBotao || "Confirmar";

    var palavra = form.dataset.confirmarDigitar || "";
    var caixa = dialogo.querySelector("[data-digitar]");
    var campo = caixa.querySelector("input");
    caixa.hidden = !palavra;
    caixa.querySelector("span").textContent = "Digite " + palavra + " para confirmar";
    campo.value = "";
    ok.disabled = !!palavra;
    campo.oninput = function () {
      ok.disabled = campo.value.trim().toUpperCase() !== palavra;
    };

    dialogo.querySelector("[data-cancelar]").onclick = function () {
      dialogo.close();
    };
    ok.onclick = function () {
      if (palavra) {
        var alvo = form.querySelector('[name="confirm"]');
        if (alvo) alvo.value = campo.value.trim();
      }
      dialogo.close();
      enviar(form, ev.submitter);
    };
    dialogo.showModal();
    (palavra ? campo : dialogo.querySelector("[data-cancelar]")).focus();
  });

  // Voltar pelo navegador restaura a página com o formulário já marcado como confirmado:
  // limpa a marca para a próxima ação perigosa pedir confirmação de novo.
  window.addEventListener("pageshow", function () {
    var marcados = document.querySelectorAll("form[data-confirmado]");
    for (var i = 0; i < marcados.length; i++) delete marcados[i].dataset.confirmado;
  });
})();

// Saúde do operador · "Entrar…" (Fase 7, D076). Cada linha tem o formulário de entrada como
// suporte (motivo + detalhe), que funciona sem JS. Com JS, o formulário vira um botão "Entrar…"
// que abre um <dialog> com uma cópia dele: mesmo POST /painel/escolher, mesmos campos.
(function () {
  "use strict";

  function abrir(form) {
    var d = document.createElement("dialog");
    d.className = "confirmar";
    d.setAttribute("aria-labelledby", "entrar-titulo");
    var titulo = document.createElement("h2");
    titulo.id = "entrar-titulo";
    titulo.textContent = form.dataset.entrar;
    var dica = document.createElement("p");
    dica.className = "dica";
    dica.textContent = "O acesso e o motivo ficam na trilha da imobiliária; o gestor vê em Privacidade › Acessos do suporte.";
    var copia = form.cloneNode(true);
    copia.removeAttribute("data-entrar");
    copia.classList.remove("com-dialogo");
    var acoes = document.createElement("div");
    acoes.className = "acoes";
    var cancelar = document.createElement("button");
    cancelar.type = "button";
    cancelar.className = "secundario";
    cancelar.textContent = "Cancelar";
    cancelar.onclick = function () { d.close(); };
    var enviar = copia.querySelector("button");
    acoes.appendChild(cancelar);
    acoes.appendChild(enviar);
    copia.appendChild(acoes);
    d.appendChild(titulo);
    d.appendChild(dica);
    d.appendChild(copia);
    d.addEventListener("close", function () { d.remove(); });
    document.body.appendChild(d);
    d.showModal();
    copia.querySelector("select").focus();
  }

  function preparar() {
    if (typeof HTMLDialogElement !== "function") return;
    var forms = document.querySelectorAll("form[data-entrar]");
    for (var i = 0; i < forms.length; i++) {
      var form = forms[i];
      var botao = document.createElement("button");
      botao.type = "button";
      botao.className = form.querySelector("button").className;
      botao.textContent = "Entrar…";
      botao.setAttribute("aria-label", form.dataset.entrar);
      botao.onclick = abrir.bind(null, form);
      form.classList.add("com-dialogo");
      form.parentNode.insertBefore(botao, form);
    }
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", preparar);
  else preparar();
})();

// Links de demonstração · "Copiar" (Fase 7, D076): só aparece com JS e Clipboard API.
(function () {
  "use strict";
  var botoes = document.querySelectorAll("[data-copiar]");
  if (!navigator.clipboard) return;
  for (var i = 0; i < botoes.length; i++) {
    var botao = botoes[i];
    botao.hidden = false;
    botao.addEventListener("click", function (ev) {
      var alvo = document.getElementById(ev.currentTarget.dataset.copiar);
      var b = ev.currentTarget;
      navigator.clipboard.writeText(alvo.textContent.trim()).then(function () { b.textContent = "Copiado"; });
    });
  }
})();

// Resumo do test-drive (D119): "Imprimir / Salvar PDF" usa a impressão do navegador.
(function () {
  var botoes = document.querySelectorAll("[data-imprimir]");
  for (var i = 0; i < botoes.length; i++) {
    botoes[i].hidden = false;
    botoes[i].addEventListener("click", function () { window.print(); });
  }
})();
