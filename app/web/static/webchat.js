/*
 * Chat do site (D082). Uso, antes de </body>:
 *   <script src="https://SEU-SISTEMA/static/webchat.js" data-canal="wc_..." defer></script>
 *
 * Script único, sem dependências e isolado em Shadow DOM (não herda nem altera o CSS do site).
 * Todo texto vindo do servidor entra por textContent (nunca innerHTML). Links só https.
 * A sessão do visitante fica no localStorage do site; no servidor fica só o hash dela.
 * As respostas chegam por consulta periódica: rápida logo depois de enviar, lenta com a janela
 * aberta e parada com a janela fechada ou a aba escondida.
 */
(function () {
  "use strict";
  var script = document.currentScript;
  if (!script || window.__webchatCarregado) return;
  window.__webchatCarregado = true;
  var canal = script.getAttribute("data-canal") || "";
  if (!/^wc_[A-Za-z0-9_-]{20,40}$/.test(canal)) return;
  var api = new URL(script.src).origin + "/api/webchat/" + canal;
  var guardado = "webchat:" + canal;
  var RAPIDO = 2000, LENTO = 15000, JANELA_RAPIDA = 90000, MAX_TEXTO = 1000;

  var estado = { sessao: null, cursor: null, info: null, timer: null, rapidoAte: 0, vistos: {} };
  try { estado.sessao = localStorage.getItem(guardado); } catch (e) { /* modo privado */ }

  var css = [
    ":host{all:initial;font:15px/1.45 system-ui,-apple-system,'Segoe UI',Roboto,sans-serif;color:#13232b}",
    "*{box-sizing:border-box}",
    ".abrir{position:fixed;right:20px;bottom:20px;z-index:2147483000;border:0;border-radius:28px;",
    "padding:0 20px;height:56px;background:#0b6e72;color:#fff;font:inherit;font-weight:600;cursor:pointer;",
    "box-shadow:0 6px 20px rgba(0,0,0,.2)}",
    ".abrir:focus-visible,button:focus-visible,textarea:focus-visible{outline:3px solid #f2b705;outline-offset:2px}",
    ".janela{position:fixed;right:20px;bottom:88px;z-index:2147483000;width:min(380px,calc(100vw - 24px));",
    "height:min(560px,calc(100vh - 120px));display:flex;flex-direction:column;background:#fff;",
    "border-radius:14px;box-shadow:0 12px 40px rgba(0,0,0,.25);overflow:hidden}",
    ".janela[hidden]{display:none}",
    ".topo{display:flex;align-items:center;gap:8px;padding:12px 14px;background:#0b6e72;color:#fff}",
    ".topo strong{flex:1}.fechar{border:0;background:transparent;color:#fff;font-size:22px;cursor:pointer;min-width:44px;min-height:44px}",
    ".lista{flex:1;overflow-y:auto;padding:12px;display:flex;flex-direction:column;gap:8px;background:#f4f7f8}",
    ".msg{max-width:85%;padding:8px 12px;border-radius:12px;white-space:pre-wrap;overflow-wrap:anywhere}",
    ".msg .imagem{display:block;max-width:100%;max-height:240px;border-radius:8px;margin-bottom:4px}",
    ".msg .imagem-expirada{margin:0;font-style:italic;opacity:.75}",
    ".imobiliaria{align-self:flex-start;background:#fff;border:1px solid #d6e0e3}",
    ".voce{align-self:flex-end;background:#0b6e72;color:#fff}.voce a{color:#fff}",
    ".aviso{font-size:13px;color:#3c4f57;background:#fff;border:1px solid #d6e0e3;border-radius:10px;padding:10px}",
    ".aviso a,.imobiliaria a{color:#0b5f63}",
    ".digitando{font-size:13px;color:#3c4f57;padding:0 12px 6px;background:#f4f7f8}",
    ".erro{font-size:13px;color:#8a1c1c;padding:6px 12px;background:#fdecec}",
    "form{display:flex;gap:8px;padding:10px;border-top:1px solid #d6e0e3;background:#fff}",
    "textarea{flex:1;resize:none;height:44px;max-height:120px;padding:10px;border:1px solid #9fb2b8;border-radius:10px;font:inherit}",
    ".enviar{border:0;border-radius:10px;padding:0 16px;min-height:44px;background:#0b6e72;color:#fff;font:inherit;font-weight:600;cursor:pointer}",
    ".enviar:disabled{opacity:.5;cursor:default}",
    "@media (prefers-reduced-motion:no-preference){.janela{transition:opacity .15s}}"
  ].join("");

  function el(tag, attrs, texto) {
    var n = document.createElement(tag);
    for (var k in attrs) if (Object.prototype.hasOwnProperty.call(attrs, k)) n.setAttribute(k, attrs[k]);
    if (texto) n.textContent = texto;
    return n;
  }

  // Texto formatado sem HTML (D107, mesmas regras de app/domain/chat_format.py): cada pedaço
  // vira nó de texto, <strong>, <em> ou <a> só para https:// com domínio; a pontuação final
  // fica fora do link. Nada passa por innerHTML.
  var LINK = /https:\/\/[^\s<>"'`]+/g;
  var ESTILO = /\*([^*\n]+)\*|(^|[^0-9A-Za-zÀ-ÿ_])_([^_\n]+)_(?![0-9A-Za-zÀ-ÿ_])/g;

  function linkSeguro(url) {
    try {
      var u = new URL(url);
      return u.protocol === "https:" && !!u.hostname && url.indexOf("\\") < 0;
    } catch (e) { return false; }
  }

  function estilizar(destino, texto) {
    var pos = 0, m;
    ESTILO.lastIndex = 0;
    while ((m = ESTILO.exec(texto)) !== null) {
      var antes = m[1] !== undefined ? "" : m[2];
      if (m.index + antes.length > pos) destino.appendChild(document.createTextNode(texto.slice(pos, m.index) + antes));
      destino.appendChild(m[1] !== undefined ? el("strong", {}, m[1]) : el("em", {}, m[3]));
      pos = ESTILO.lastIndex;
    }
    if (pos < texto.length) destino.appendChild(document.createTextNode(texto.slice(pos)));
  }

  function preencher(destino, texto) {
    texto = String(texto);
    var pos = 0, m;
    LINK.lastIndex = 0;
    while ((m = LINK.exec(texto)) !== null) {
      var url = m[0].replace(/[.,;:!?)]+$/, "");
      if (!linkSeguro(url)) continue;
      estilizar(destino, texto.slice(pos, m.index));
      destino.appendChild(el("a", { href: url, target: "_blank", rel: "noopener noreferrer" }, url));
      pos = m.index + url.length;
      LINK.lastIndex = pos;
    }
    estilizar(destino, texto.slice(pos));
  }

  var host = el("div", { "data-webchat": "" });
  var raiz = host.attachShadow({ mode: "closed" });
  raiz.appendChild(el("style", {}, css));
  var botao = el("button", { "class": "abrir", type: "button", "aria-expanded": "false", "aria-controls": "janela" }, "Converse com a gente");
  var janela = el("section", { "class": "janela", id: "janela", role: "dialog", "aria-label": "Chat", hidden: "" });
  var topo = el("div", { "class": "topo" });
  var titulo = el("strong", {}, "Atendimento");
  var fechar = el("button", { "class": "fechar", type: "button", "aria-label": "Fechar o chat" }, "×");
  topo.appendChild(titulo); topo.appendChild(fechar);
  var lista = el("div", { "class": "lista", role: "log", "aria-live": "polite" });
  var digitando = el("div", { "class": "digitando", hidden: "" }, "Digitando…");
  var erro = el("div", { "class": "erro", role: "alert", hidden: "" });
  var form = el("form", {});
  var campo = el("textarea", { "aria-label": "Sua mensagem", placeholder: "Escreva sua mensagem", maxlength: String(MAX_TEXTO) });
  var enviar = el("button", { "class": "enviar", type: "submit" }, "Enviar");
  form.appendChild(campo); form.appendChild(enviar);
  janela.appendChild(topo); janela.appendChild(lista); janela.appendChild(digitando);
  janela.appendChild(erro); janela.appendChild(form);
  raiz.appendChild(janela); raiz.appendChild(botao);

  function mostrarErro(texto) { erro.textContent = texto || ""; erro.hidden = !texto; }

  function pedir(metodo, caminho, corpo) {
    var opcoes = { method: metodo, headers: {}, credentials: "omit", mode: "cors" };
    if (estado.sessao) opcoes.headers["X-Webchat-Sessao"] = estado.sessao;
    if (corpo) { opcoes.headers["Content-Type"] = "application/json"; opcoes.body = JSON.stringify(corpo); }
    return fetch(api + caminho, opcoes).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (dados) { return { status: r.status, dados: dados }; });
    });
  }

  function avisoPrivacidade(info) {
    var aviso = el("p", { "class": "aviso" });
    aviso.appendChild(document.createTextNode(
      "Você está falando com " + (info.assistente || "o assistente virtual") + ", da " + (info.imobiliaria || "imobiliária") +
      ". As respostas sobre imóveis vêm do cadastro e podem passar por um corretor. Não envie documentos ou dados bancários por aqui. "));
    if (info.privacidade && /^https:\/\//.test(info.privacidade)) {
      aviso.appendChild(el("a", { href: info.privacidade, target: "_blank", rel: "noopener noreferrer" }, "Aviso de privacidade"));
    }
    aviso.appendChild(document.createTextNode(". Para não receber mais respostas, escreva SAIR."));
    lista.appendChild(aviso);
  }

  function abrirSessao() {
    estado.sessao = null;
    return pedir("POST", "/sessao").then(function (r) {
      if (r.status !== 201) throw new Error(r.dados.erro || "O chat está indisponível no momento.");
      estado.sessao = r.dados.sessao; estado.cursor = null; estado.info = r.dados;
      try { localStorage.setItem(guardado, estado.sessao); } catch (e) { /* modo privado */ }
      return r.dados;
    });
  }

  // Imagem da equipe (D101): buscada com a sessão no cabeçalho e mostrada por URL de blob, só
  // em memória (nada de URL pública nem cache: o servidor manda no-store).
  function imagem(bolha, info) {
    if (info.expirada) {
      bolha.appendChild(el("p", { "class": "imagem-expirada" }, "Imagem removida pela política de retenção"));
      return;
    }
    if (!/^\/midias\/[0-9a-f-]{36}$/.test(info.caminho || "")) return;
    var opcoes = { method: "GET", headers: { "X-Webchat-Sessao": estado.sessao || "" }, credentials: "omit", mode: "cors", cache: "no-store" };
    fetch(api + info.caminho, opcoes).then(function (r) {
      if (r.status === 410) { bolha.appendChild(el("p", { "class": "imagem-expirada" }, "Imagem removida pela política de retenção")); return null; }
      return r.ok ? r.blob() : null;
    }).then(function (blob) {
      if (!blob || !/^image\/(jpeg|png|webp)$/.test(blob.type)) return;
      var foto = el("img", { "class": "imagem", alt: "Imagem enviada pela imobiliária" });
      foto.src = URL.createObjectURL(blob);
      bolha.insertBefore(foto, bolha.firstChild);
      lista.scrollTop = lista.scrollHeight;
    }).catch(function () { /* sem conexão: a legenda continua */ });
  }

  function acrescentar(m) {
    if (estado.vistos[m.id]) return;
    estado.vistos[m.id] = true;
    var bolha = el("div", { "class": "msg " + (m.de === "voce" ? "voce" : "imobiliaria") });
    if (m.texto) preencher(bolha, m.texto);
    if (m.imagem) imagem(bolha, m.imagem);
    lista.appendChild(bolha);
    lista.scrollTop = lista.scrollHeight;
  }

  function agendar() {
    clearTimeout(estado.timer);
    if (janela.hidden || document.hidden || !estado.sessao) return;
    var espera = Date.now() < estado.rapidoAte ? RAPIDO : LENTO;
    estado.timer = setTimeout(buscar, espera);
  }

  function buscar() {
    var q = estado.cursor ? "?depois=" + encodeURIComponent(estado.cursor) : "";
    return pedir("GET", "/mensagens" + q).then(function (r) {
      if (r.status === 401) return abrirSessao();
      if (r.status !== 200) { mostrarErro(r.dados.erro || "Sem conexão com o chat."); return; }
      mostrarErro("");
      (r.dados.mensagens || []).forEach(acrescentar);
      if (r.dados.cursor) estado.cursor = r.dados.cursor;
      digitando.hidden = !(r.dados.aguardando && Date.now() < estado.rapidoAte);
    }).catch(function () { mostrarErro("Sem conexão com o chat. Tentando de novo…"); })
      .then(agendar);
  }

  function iniciar() {
    var pronto = estado.sessao ? Promise.resolve(null) : abrirSessao();
    return pronto.then(function (info) {
      if (info) { titulo.textContent = info.assistente || "Atendimento"; avisoPrivacidade(info); }
      else if (!estado.info) {
        // Sessão de outra visita: as mensagens antigas vêm do servidor; o aviso fica no topo.
        estado.info = {};
        lista.appendChild(el("p", { "class": "aviso" }, "Conversa retomada. Para não receber mais respostas, escreva SAIR."));
      }
      return buscar();
    }).catch(function (e) { mostrarErro(e.message); });
  }

  function idCliente() {
    if (window.crypto && crypto.randomUUID) return crypto.randomUUID();
    return Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 12);
  }

  form.addEventListener("submit", function (ev) {
    ev.preventDefault();
    var texto = campo.value.trim().slice(0, MAX_TEXTO);
    if (!texto || !estado.sessao) return;
    enviar.disabled = true;
    pedir("POST", "/mensagens", { texto: texto, id: idCliente() }).then(function (r) {
      if (r.status === 401) { return abrirSessao().then(function () { mostrarErro("A conversa expirou. Envie de novo, por favor."); }); }
      if (r.status !== 202) { mostrarErro(r.dados.erro || "Não consegui enviar. Tente de novo."); return; }
      campo.value = ""; mostrarErro("");
      estado.rapidoAte = Date.now() + JANELA_RAPIDA;
      digitando.hidden = false;
      return buscar();
    }).catch(function () { mostrarErro("Não consegui enviar. Verifique a conexão."); })
      .then(function () { enviar.disabled = false; campo.focus(); });
  });

  campo.addEventListener("keydown", function (ev) {
    if (ev.key === "Enter" && !ev.shiftKey) { ev.preventDefault(); form.requestSubmit ? form.requestSubmit() : enviar.click(); }
  });

  function alternar(abrir) {
    janela.hidden = !abrir;
    botao.setAttribute("aria-expanded", String(abrir));
    if (abrir) {
      campo.focus();
      if (!estado.iniciado) { estado.iniciado = true; iniciar(); } else { buscar(); }
    } else { clearTimeout(estado.timer); botao.focus(); }
  }

  botao.addEventListener("click", function () { alternar(janela.hidden); });
  fechar.addEventListener("click", function () { alternar(false); });
  janela.addEventListener("keydown", function (ev) { if (ev.key === "Escape") alternar(false); });
  document.addEventListener("visibilitychange", function () { if (!document.hidden && !janela.hidden) buscar(); });
  document.body.appendChild(host);
})();
