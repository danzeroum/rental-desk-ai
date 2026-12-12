// Painel · chat embutido nas Passagens (D100). Arquivo estático, sem dependências além do HTMX
// já carregado; CSP (script-src 'self'): nada inline. Sem JS, a tela funciona por link e
// formulário; isto só acrescenta:
//   1. tempo real: EventSource em /painel/stream (cookie de sessão). Evento de passagem atualiza a
//      fila e as contagens das abas; mensagem nova da conversa aberta atualiza só a linha do
//      tempo (o rascunho fica). A conexão cai a cada 15 min ou numa queda de rede: o navegador
//      reconecta sozinho e, ao voltar, a tela busca de novo o que pode ter perdido;
//   2. recusa do servidor (403/404/409/422) também troca a conversa: a mensagem aparece no lugar;
//   3. Ctrl/Cmd + Enter envia; falha de rede mostra aviso e mantém o texto (o client_id é o
//      mesmo, então tentar de novo não duplica a mensagem).
(function () {
  "use strict";

  var mesa = document.querySelector("[data-mesa]");
  if (!mesa || typeof window.EventSource !== "function") return;
  var aoVivo = document.querySelector("[data-ao-vivo]");
  var timers = {};

  function atual(nome) {
    var painel = document.getElementById("painel-conversa");
    return painel ? painel.getAttribute("data-" + nome) || "" : mesa.getAttribute("data-" + nome) || "";
  }

  function depois(chave, fn) {
    clearTimeout(timers[chave]);
    timers[chave] = setTimeout(fn, 250);
  }

  function rascunho() {
    var campo = document.querySelector("[data-responder] textarea");
    return campo && campo.value.trim() !== "";
  }

  function atualizarFila() {
    depois("fila", function () {
      var url = "/painel/passagens/fila?show=" + encodeURIComponent(mesa.getAttribute("data-show") || "abertas") +
        "&atual=" + encodeURIComponent(atual("handoff"));
      window.htmx.ajax("GET", url, { target: "#fila", swap: "innerHTML" });
    });
  }

  function atualizarLinha() {
    var conversa = atual("conversa");
    if (!conversa || !document.getElementById("linha-tempo")) return;
    depois("linha", function () {
      window.htmx.ajax("GET", "/painel/conversas/" + conversa + "/linha", { target: "#linha-tempo", swap: "innerHTML" });
    });
  }

  function atualizarConversa() {
    var handoff = atual("handoff");
    if (!handoff) return;
    if (rascunho()) {  // não apaga o que a pessoa está digitando: só a linha do tempo
      atualizarLinha();
      return;
    }
    depois("conversa", function () {
      var url = "/painel/passagens/" + handoff + "/conversa?show=" + encodeURIComponent(mesa.getAttribute("data-show") || "abertas");
      window.htmx.ajax("GET", url, { target: "#conversa", swap: "innerHTML" });
    });
  }

  function estado(texto) {
    if (!aoVivo) return;
    aoVivo.hidden = false;
    aoVivo.textContent = texto;
  }

  function dados(ev) {
    try { return JSON.parse(ev.data || "{}"); } catch (e) { return {}; }
  }

  var fonte = null;
  var conectouAntes = false;
  var falhas = 0;

  function conectar() {
    fonte = new EventSource("/painel/stream");
    fonte.onopen = function () {
      falhas = 0;
      estado("Ao vivo");
      if (conectouAntes) {  // pode ter perdido eventos enquanto estava fora
        atualizarFila();
        atualizarLinha();
      }
      conectouAntes = true;
    };
    fonte.onerror = function () {
      estado("Reconectando…");
      if (fonte.readyState === EventSource.CLOSED) {  // recusado (ex.: sessão encerrada)
        falhas += 1;
        if (falhas > 5) { window.location.reload(); return; }
        setTimeout(conectar, Math.min(30000, 2000 * falhas));
      }
    };
    ["passagem.criada", "visita.atualizada"].forEach(function (tipo) {
      fonte.addEventListener(tipo, atualizarFila);
    });
    fonte.addEventListener("passagem.atualizada", function (ev) {
      atualizarFila();
      if (dados(ev).handoff_id === atual("handoff")) atualizarConversa();
    });
    fonte.addEventListener("mensagem.nova", function (ev) {
      if (dados(ev).conversation_id === atual("conversa")) atualizarLinha();
      atualizarFila();
    });
    fonte.addEventListener("tenant.status_alterado", function () { window.location.reload(); });
    fonte.addEventListener("sessao.revogada", function () {
      fonte.close();
      window.location.reload();
    });
  }

  // Recusa do servidor também troca a conversa (a mensagem de erro vem no HTML).
  document.body.addEventListener("htmx:beforeSwap", function (ev) {
    var codigo = ev.detail.xhr.status;
    var alvo = ev.detail.target;
    if ([403, 404, 409, 413, 415, 422].indexOf(codigo) >= 0 && alvo && alvo.closest && alvo.closest("[data-mesa]")) {
      ev.detail.shouldSwap = true;
      ev.detail.isError = false;
    }
  });

  // Falha de rede: avisa e mantém o texto (o mesmo client_id evita mensagem dobrada).
  document.body.addEventListener("htmx:sendError", function (ev) {
    var form = ev.target && ev.target.closest ? ev.target.closest("form") : null;
    var aviso = form ? form.querySelector("[data-erro-rede], [data-anexo-erro]") : null;
    if (aviso) {
      aviso.hidden = false;
      aviso.textContent = "Sem conexão: a mensagem não saiu. Confira a internet e toque em Enviar de novo.";
    }
  });

  // Imagem (D101): confere tipo e tamanho antes de subir e mostra a prévia local (blob, só na
  // memória do navegador). O servidor confere de novo pelos magic bytes e tira EXIF/GPS.
  var TIPOS = ["image/jpeg", "image/png", "image/webp"];
  var LIMITE = 5 * 1024 * 1024;
  document.body.addEventListener("change", function (ev) {
    var campo = ev.target;
    if (!campo || !campo.matches || !campo.matches("[data-anexo-arquivo]")) return;
    var form = campo.closest("[data-anexo]");
    var previa = form.querySelector("[data-anexo-previa]");
    var erro = form.querySelector("[data-anexo-erro]");
    if (previa.src) { URL.revokeObjectURL(previa.src); previa.removeAttribute("src"); }
    previa.hidden = true;
    erro.hidden = true;
    var arquivo = campo.files && campo.files[0];
    if (!arquivo) return;
    var problema = TIPOS.indexOf(arquivo.type) < 0 ? "Escolha uma imagem JPG, PNG ou WebP."
      : arquivo.size > LIMITE ? "A imagem passa de 5 MB. Escolha uma foto menor." : "";
    if (problema) {
      campo.value = "";
      erro.textContent = problema;
      erro.hidden = false;
      return;
    }
    previa.src = URL.createObjectURL(arquivo);
    previa.hidden = false;
  });

  // Rolagem da linha do tempo para a mensagem mais nova depois de cada troca.
  document.body.addEventListener("htmx:afterSettle", function () {
    var caixa = document.getElementById("linha-tempo");
    if (caixa) caixa.scrollTop = caixa.scrollHeight;
    var conversa = document.getElementById("painel-conversa");
    if (conversa) {
      mesa.setAttribute("data-handoff", conversa.getAttribute("data-handoff") || "");
      mesa.setAttribute("data-conversa", conversa.getAttribute("data-conversa") || "");
    }
  });

  document.addEventListener("keydown", function (ev) {
    if (ev.key !== "Enter" || !(ev.ctrlKey || ev.metaKey)) return;
    var form = ev.target && ev.target.closest ? ev.target.closest("[data-responder]") : null;
    if (!form) return;
    ev.preventDefault();
    if (form.requestSubmit) form.requestSubmit();
    else form.submit();
  });

  var inicio = document.getElementById("linha-tempo");
  if (inicio) inicio.scrollTop = inicio.scrollHeight;
  conectar();
})();
