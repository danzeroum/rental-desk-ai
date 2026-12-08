// Demonstração ao Vivo / simulador WhatsApp (área do operador): envio, polling do estado e desenho das duas colunas.
// Todo texto entra por textContent (nada de innerHTML com dado do servidor).
(function () {
  "use strict";
  var raiz = document.getElementById("simulador");
  if (!raiz) return;

  var BASE = "/operador/simulador";
  var csrf = raiz.getAttribute("data-csrf");
  var versao = raiz.getAttribute("data-versao");
  var el = function (id) { return document.getElementById(id); };
  var persona = el("persona");
  var conversa = el("conversa"), lista = el("mensagens"), digitando = el("digitando"), vazio = el("vazio");
  var status = el("status"), processando = el("processando"), erro = el("erro");
  var form = el("envio"), texto = el("texto"), botao = form.querySelector("button");
  var timer = null, ultimo = { total: -1, typing: null }, pendentes = [];
  var ultimoEstado = { messages: [], typing: false };

  var guardada = sessionStorage.getItem("rd-sim-persona");
  if (guardada && persona.querySelector('option[value="' + guardada + '"]')) persona.value = guardada;

  function novo(tag, classe, conteudo) {
    var n = document.createElement(tag);
    if (classe) n.className = classe;
    if (conteudo !== undefined && conteudo !== null) n.textContent = conteudo;
    return n;
  }

  // *negrito* do WhatsApp, com quebras de linha preservadas pelo CSS.
  function textoWhatsApp(destino, valor) {
    valor.split(/\*([^*\n]+)\*/).forEach(function (parte, i) {
      destino.appendChild(i % 2 ? novo("strong", null, parte) : document.createTextNode(parte));
    });
  }

  function mostrarErro(msg) {
    el("erro-texto").textContent = msg || "";
    erro.hidden = !msg;
  }

  function agora() {
    var d = new Date();
    return String(d.getHours()).padStart(2, "0") + ":" + String(d.getMinutes()).padStart(2, "0");
  }

  // --- Rede -------------------------------------------------------------------------------

  function pedir(metodo, caminho, dados) {
    var opcoes = { method: metodo, credentials: "same-origin", headers: { "x-csrf-token": csrf } };
    if (dados) {
      opcoes.body = new URLSearchParams(dados);
      opcoes.headers["content-type"] = "application/x-www-form-urlencoded";
    }
    return fetch(BASE + caminho, opcoes).then(function (r) {
      var tipo = r.headers.get("content-type") || "";
      if (r.redirected || tipo.indexOf("application/json") < 0) {
        throw new Error("Sua sessão expirou. Recarregue a página e entre de novo.");
      }
      return r.json().then(function (corpo) {
        if (!r.ok) throw new Error(corpo.error || corpo.detail || "Não foi possível concluir. Tente de novo.");
        return corpo;
      });
    });
  }

  function agendar(ms) {
    clearTimeout(timer);
    timer = setTimeout(atualizar, ms);
  }

  function atualizar() {
    return pedir("GET", "/estado?phone=" + encodeURIComponent(persona.value))
      .then(function (estado) { desenhar(estado); mostrarErro(""); agendar(estado.poll_ms); })
      .catch(function (e) { mostrarErro(e.message); agendar(10000); });
  }

  // --- Celular ----------------------------------------------------------------------------

  function balao(m, enviando) {
    var li = novo("li", "wa-balao " + (m.inbound ? "wa-meu" : "wa-dele") + (enviando ? " wa-enviando" : ""));
    textoWhatsApp(li, m.text);
    var hora = novo("span", "wa-hora", m.time);
    if (m.inbound) hora.appendChild(novo("span", enviando ? "" : "wa-lido", enviando ? " 🕓" : "✓✓"));
    li.appendChild(hora);
    if (m.status) li.appendChild(novo("small", "wa-sim", m.status));
    return li;
  }

  function desenharConversa(estado) {
    lista.replaceChildren();
    estado.messages.forEach(function (m) { lista.appendChild(balao(m, false)); });
    pendentes.forEach(function (t) { lista.appendChild(balao({ inbound: true, text: t, time: agora() }, true)); });
    var total = estado.messages.length + pendentes.length;
    var typing = estado.typing || pendentes.length > 0;
    vazio.hidden = total > 0;
    digitando.hidden = !typing;
    status.textContent = typing ? "digitando..." : "online";
    processando.hidden = !typing;
    if (estado.stalled) {
      mostrarErro("O atendimento está demorando mais que o normal. Confira se o worker e a IA estão rodando (make logs).");
    }
    if (total !== ultimo.total || typing !== ultimo.typing) conversa.scrollTop = conversa.scrollHeight;
    ultimo = { total: total, typing: typing };
  }

  // --- Painel ao vivo ---------------------------------------------------------------------

  function desenharPedido(estado) {
    var fatos = el("fatos");
    fatos.replaceChildren();
    estado.facts.forEach(function (f) {
      var caixa = novo("div", f.value === "—" ? "vazio" : "");
      caixa.appendChild(novo("dt", null, f.label));
      caixa.appendChild(novo("dd", null, f.value));
      fatos.appendChild(caixa);
    });
    var exig = el("exigencias");
    exig.replaceChildren();
    if (!estado.required.length) exig.appendChild(novo("span", "dica", "nenhuma anotada"));
    estado.required.forEach(function (r) { exig.appendChild(novo("span", "badge", r)); });
    var intencao = el("intencao");
    intencao.replaceChildren(estado.intent
      ? novo("span", "badge forte", estado.intent)
      : novo("span", "dica", "aguardando a primeira resposta"));
  }

  function desenharDecisao(estado) {
    var caixa = el("decisao");
    caixa.replaceChildren();
    var d = estado.decision;
    if (!d) {
      caixa.appendChild(novo("p", "dica", "A decisão aparece aqui depois da primeira resposta."));
      return;
    }
    caixa.appendChild(novo("span", d.action.indexOf("corretor") >= 0 ? "badge alerta" : "badge forte", d.action));
    caixa.appendChild(novo("p", "decisao-frase", d.explanation));
    if (d.notes.length) {
      var ul = novo("ul", "notas");
      d.notes.forEach(function (n) { ul.appendChild(novo("li", null, n)); });
      caixa.appendChild(ul);
    }
  }

  function desenharLinha(estado) {
    var ol = el("linha");
    ol.replaceChildren();
    if (!estado.timeline.length) ol.appendChild(novo("li", "dica", "Sem eventos ainda."));
    estado.timeline.forEach(function (e) {
      var li = novo("li", e.kind);
      li.appendChild(novo("span", "quando", e.time));
      li.appendChild(novo("strong", null, e.title));
      if (e.details.length) {
        var ul = novo("ul");
        e.details.forEach(function (d) { ul.appendChild(novo("li", null, d)); });
        li.appendChild(ul);
      }
      ol.appendChild(li);
    });
    ol.scrollTop = ol.scrollHeight;
  }

  function desenharImoveis(estado) {
    var caixa = el("imoveis"), criterios = el("busca-criterios");
    caixa.replaceChildren();
    var b = estado.search;
    if (!b) {
      criterios.textContent = "Nenhuma busca no catálogo ainda.";
      return;
    }
    criterios.textContent = "Busca de " + b.when + " · " + (b.criteria || "critérios do pedido") +
      " · " + b.properties.length + " resultado(s). Valores calculados pelo sistema, não pela IA.";
    b.properties.forEach(function (p) {
      var card = novo("div", "imovel");
      card.appendChild(novo("span", "codigo", p.code));
      card.appendChild(novo("strong", null, p.title));
      // Só partes preenchidas: nada de "null" ou "undefined" na tela.
      var detalhes = [p.neighborhood, p.bedrooms ? p.bedrooms + " quarto(s)" : "", p.capacity_label]
        .filter(function (parte) { return parte; });
      card.appendChild(novo("p", null, detalhes.join(" · ")));
      if (p.price_label) card.appendChild(novo("p", "valor", p.price_label));
      if (p.nightly) card.appendChild(novo("p", "dica", p.nightly));
      caixa.appendChild(card);
    });
  }

  function desenharPassagens(estado) {
    var caixa = el("passagens");
    caixa.replaceChildren();
    if (!estado.handoffs.length) {
      caixa.appendChild(novo("p", "dica", "Nenhuma passagem aberta nesta conversa."));
      return;
    }
    estado.handoffs.forEach(function (h) {
      var card = novo("div", "passagem " + h.status);
      var topo = novo("div", "passagem-topo");
      topo.appendChild(novo("strong", null, "Passagem ao corretor"));
      topo.appendChild(novo("span", h.can_assume ? "badge alerta" : "badge", h.status_label));
      card.appendChild(topo);
      var dl = novo("dl");
      [["Quando", h.when], ["Motivo", h.reason], ["Pedido", h.summary || "—"]].forEach(function (par) {
        dl.appendChild(novo("dt", null, par[0]));
        dl.appendChild(novo("dd", null, par[1]));
      });
      card.appendChild(dl);
      var acoes = novo("div", "acoes");
      if (h.can_assume) {
        var b = novo("button", null, "Assumir como corretor");
        b.type = "button";
        b.addEventListener("click", function () { assumir(h.id, b); });
        acoes.appendChild(b);
      }
      var link = novo("a", null, "Abrir em Passagens");
      link.href = "/painel/passagens";
      acoes.appendChild(link);
      card.appendChild(acoes);
      caixa.appendChild(card);
    });
  }

  // Aba aberta antes de uma atualização: o servidor já serve outro JS. Recarrega uma vez só
  // (sem laço, se o navegador insistir no arquivo antigo).
  function versaoNova(estado) {
    if (!estado.asset || !versao || estado.asset === versao) return false;
    if (sessionStorage.getItem("rd-sim-recarregou") === estado.asset) return false;
    sessionStorage.setItem("rd-sim-recarregou", estado.asset);
    location.reload();
    return true;
  }

  function desenhar(estado) {
    if (versaoNova(estado)) return;
    ultimoEstado = estado;
    el("aviso-texto").textContent = estado.warning || "";
    el("aviso").hidden = !estado.warning;
    desenharConversa(estado);
    desenharPedido(estado);
    desenharDecisao(estado);
    desenharLinha(estado);
    desenharImoveis(estado);
    desenharPassagens(estado);
  }

  // --- Ações ------------------------------------------------------------------------------

  function enviar(valor) {
    valor = (valor || "").trim();
    if (!valor) return;
    mostrarErro("");
    clearTimeout(timer);  // sem polling no meio do envio (evita o balão aparecer duas vezes)
    pendentes.push(valor);
    desenharConversa(ultimoEstado);  // o balão aparece na hora, antes da resposta do servidor
    botao.disabled = true;
    pedir("POST", "/enviar", { phone: persona.value, text: valor })
      .then(function (estado) { pendentes = []; desenhar(estado); agendar(estado.poll_ms); })
      .catch(function (e) { pendentes = []; desenharConversa(ultimoEstado); mostrarErro(e.message); texto.value = valor; })
      .then(function () { botao.disabled = false; texto.focus(); });
  }

  function assumir(id, b) {
    b.disabled = true;
    pedir("POST", "/assumir", { phone: persona.value, handoff_id: id })
      .then(function (estado) { desenhar(estado); agendar(estado.poll_ms); })
      .catch(function (e) { b.disabled = false; mostrarErro(e.message); });
  }

  form.addEventListener("submit", function (ev) {
    ev.preventDefault();
    var valor = texto.value;
    texto.value = "";
    crescer();
    enviar(valor);
  });
  texto.addEventListener("keydown", function (ev) {
    if (ev.key === "Enter" && !ev.shiftKey && !ev.isComposing) {
      ev.preventDefault();
      form.requestSubmit();
    }
  });
  function crescer() {
    texto.style.height = "auto";
    texto.style.height = Math.min(texto.scrollHeight, 120) + "px";
  }
  texto.addEventListener("input", crescer);

  document.querySelectorAll("[data-cenario]").forEach(function (chip) {
    chip.addEventListener("click", function () { enviar(chip.getAttribute("data-cenario")); });
  });

  persona.addEventListener("change", function () {
    sessionStorage.setItem("rd-sim-persona", persona.value);
    pendentes = [];
    ultimo = { total: -1, typing: null };
    atualizar();
  });

  var reset = el("reset");
  var confirmar = reset.querySelector(".sim-confirmar");
  var pedirReset = reset.querySelector('[data-reset="pedir"]');
  reset.addEventListener("click", function (ev) {
    var acao = ev.target.getAttribute && ev.target.getAttribute("data-reset");
    if (acao === "pedir") { confirmar.hidden = false; pedirReset.hidden = true; }
    if (acao === "cancelar") { confirmar.hidden = true; pedirReset.hidden = false; }
    if (acao === "confirmar") {
      ev.target.disabled = true;
      pedir("POST", "/resetar", { phone: persona.value })
        .then(function (estado) { desenhar(estado); mostrarErro(""); agendar(estado.poll_ms); })
        .catch(function (e) { mostrarErro(e.message); })
        .then(function () { ev.target.disabled = false; confirmar.hidden = true; pedirReset.hidden = false; });
    }
  });

  // Modo apresentação (D071): esconde a casca do operador e o que é só dele ([data-so-operador]),
  // texto maior para o telão. Botão ou tecla F liga/desliga (fora de campo de texto); Esc sai.
  var apresentar = raiz.querySelector("[data-apresentar]");
  function modoApresentacao(ligar) {
    document.body.classList.toggle("apresentando", ligar);
    apresentar.setAttribute("aria-pressed", ligar ? "true" : "false");
    apresentar.textContent = ligar ? "Sair da apresentação (Esc)" : "Modo apresentação (F)";
    var tela = document.documentElement;
    if (ligar && tela.requestFullscreen && !document.fullscreenElement) {
      tela.requestFullscreen().catch(function () {});
    } else if (!ligar && document.fullscreenElement && document.exitFullscreen) {
      document.exitFullscreen().catch(function () {});
    }
  }
  apresentar.addEventListener("click", function () {
    modoApresentacao(!document.body.classList.contains("apresentando"));
  });
  document.addEventListener("keydown", function (ev) {
    var alvo = document.activeElement;
    var digitando = alvo && /^(INPUT|TEXTAREA|SELECT)$/.test(alvo.tagName);
    if (ev.key === "Escape" && document.body.classList.contains("apresentando")) modoApresentacao(false);
    if ((ev.key === "f" || ev.key === "F") && !digitando && !ev.ctrlKey && !ev.metaKey && !ev.altKey) {
      modoApresentacao(!document.body.classList.contains("apresentando"));
    }
  });
  document.addEventListener("fullscreenchange", function () {
    if (!document.fullscreenElement && document.body.classList.contains("apresentando")) modoApresentacao(false);
  });

  atualizar();
})();
