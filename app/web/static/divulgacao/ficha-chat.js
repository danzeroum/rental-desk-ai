/* Chat embutido da Ficha Web (D139). Arquivo estático (CSP script-src 'self'): nada inline,
   só addEventListener; tudo que vem do servidor entra por textContent (nunca innerHTML).
   Mesma origem, sem cookie: o session_ref vai no cabeçalho X-Ficha-Sessao e vive só na memória
   da aba. Sem JS, a seção continua escondida e a ficha funciona igual. */
(function () {
  "use strict";

  var ESPERA_MS = 3000;
  var ESPERA_MAX = 20;

  function criar(tag, classe, texto) {
    var el = document.createElement(tag);
    if (classe) el.className = classe;
    if (texto) el.textContent = texto;
    return el;
  }

  function Chat(raiz) {
    this.raiz = raiz;
    this.base = raiz.getAttribute("data-base");
    this.src = raiz.getAttribute("data-src") || "direto";
    this.lista = raiz.querySelector(".tp-chat-lista");
    this.aviso = raiz.querySelector(".tp-chat-aviso");
    this.form = raiz.querySelector(".tp-chat-form");
    this.texto = raiz.querySelector(".tp-chat-texto");
    this.chips = raiz.querySelector(".tp-chips");
    this.sessao = null;
    this.cursor = null;
    this.vistos = {};
    this.consultas = 0;
    this.timer = null;
  }

  Chat.prototype.url = function (caminho) {
    return this.base + caminho + "?src=" + encodeURIComponent(this.src);
  };

  Chat.prototype.pedir = function (metodo, caminho, corpo, extra) {
    var cabecalhos = { "Content-Type": "application/json" };
    if (this.sessao) cabecalhos["X-Ficha-Sessao"] = this.sessao;
    var url = this.url(caminho) + (extra || "");
    return fetch(url, {
      method: metodo, headers: cabecalhos, credentials: "omit", cache: "no-store",
      body: corpo ? JSON.stringify(corpo) : undefined
    }).then(function (r) {
      return r.text().then(function (t) {
        var dados = {};
        try { dados = t ? JSON.parse(t) : {}; } catch (e) { dados = {}; }
        return { status: r.status, dados: dados };
      });
    });
  };

  Chat.prototype.linha = function (de, texto, id) {
    if (id && this.vistos[id]) return;
    if (id) this.vistos[id] = true;
    var item = criar("li", "tp-msg tp-msg-" + de);
    item.appendChild(criar("p", null, texto));
    this.lista.appendChild(item);
    item.scrollIntoView({ block: "nearest" });
  };

  Chat.prototype.estado = function (dados) {
    if (!dados || !dados.estado) return;
    var bloqueado = dados.estado !== "ativo";
    this.texto.disabled = bloqueado;
    this.form.querySelector("button").disabled = bloqueado;
    this.aviso.textContent = "";
    if (dados.aviso) {
      this.aviso.appendChild(criar("span", null, dados.aviso + " "));
      if (dados.whatsapp) {
        var link = criar("a", "tp-chat-whats", "Continuar no WhatsApp");
        link.href = dados.whatsapp + "?src=" + encodeURIComponent(this.src);
        link.rel = "nofollow";
        this.aviso.appendChild(link);
      }
    }
    this.aviso.hidden = !dados.aviso;
  };

  Chat.prototype.consultar = function () {
    var self = this;
    var extra = this.cursor ? "&depois=" + encodeURIComponent(this.cursor) : "";
    this.pedir("GET", "/mensagens", null, extra).then(function (r) {
      if (r.status !== 200) return;
      (r.dados.mensagens || []).forEach(function (m) { self.linha(m.de, m.texto, m.id); });
      if (r.dados.cursor) self.cursor = r.dados.cursor;
      self.consultas += 1;
      if (r.dados.aguardando && self.consultas < ESPERA_MAX) self.agendar();
    }).catch(function () { /* rede instável: a próxima mensagem tenta de novo */ });
  };

  Chat.prototype.agendar = function () {
    var self = this;
    clearTimeout(this.timer);
    this.timer = setTimeout(function () { self.consultar(); }, ESPERA_MS);
  };

  Chat.prototype.enviar = function (ev) {
    ev.preventDefault();
    var self = this;
    var texto = (this.texto.value || "").trim();
    if (!texto || !this.sessao) return;
    this.texto.value = "";
    this.linha("voce", texto);
    var id = (window.crypto && crypto.randomUUID) ? crypto.randomUUID() : String(Date.now());
    this.pedir("POST", "/mensagens", { texto: texto, id: id }).then(function (r) {
      self.estado(r.dados);
      if (r.status === 202) { self.consultas = 0; self.agendar(); }
      else if (r.dados && r.dados.erro) self.erro(r.dados.erro);
    }).catch(function () { self.erro("Sem conexão agora. Tente de novo em instantes."); });
  };

  Chat.prototype.erro = function (texto) {
    this.aviso.textContent = texto;
    this.aviso.hidden = false;
  };

  Chat.prototype.chip = function (botao) {
    var self = this;
    var topico = botao.getAttribute("data-topico");
    if (!topico || !this.sessao) return;
    this.pedir("POST", "/chip", { topico: topico }).then(function (r) {
      if (r.status !== 200) return;
      self.linha("voce", r.dados.pergunta);
      self.linha("imobiliaria", r.dados.resposta + " " + r.dados.fonte);
    }).catch(function () { /* o dado também está na ficha acima */ });
  };

  Chat.prototype.desenharChips = function (chips) {
    var self = this;
    (chips || []).forEach(function (c) {
      var botao = criar("button", "tp-chip", c.rotulo);
      botao.type = "button";
      botao.setAttribute("data-topico", c.topico);
      self.chips.appendChild(botao);
    });
    this.chips.addEventListener("click", function (ev) {
      var alvo = ev.target.closest ? ev.target.closest("[data-topico]") : null;
      if (alvo) self.chip(alvo);
    });
  };

  Chat.prototype.iniciar = function () {
    var self = this;
    this.pedir("POST", "/sessao").then(function (r) {
      if (r.status !== 201) return;
      self.sessao = r.dados.sessao;
      self.desenharChips(r.dados.chips);
      self.estado(r.dados);
      self.form.addEventListener("submit", function (ev) { self.enviar(ev); });
      self.raiz.hidden = false;
    }).catch(function () { /* sem chat: a ficha e o WhatsApp seguem valendo */ });
  };

  function galeria(base, src) {
    var trilho = document.querySelector(".tp-trilho");
    if (!trilho || !base) return;
    var enviado = false;
    trilho.addEventListener("scroll", function () {
      if (enviado || trilho.scrollLeft < 40) return;
      enviado = true;
      var corpo = JSON.stringify({ evento: "gallery_swiped" });
      fetch(base + "/evento?src=" + encodeURIComponent(src), {
        method: "POST", headers: { "Content-Type": "application/json" }, body: corpo,
        credentials: "omit", keepalive: true
      }).catch(function () { /* telemetria é fail-open */ });
    }, { passive: true });
  }

  function iniciar() {
    var raiz = document.getElementById("tp-chat");
    if (!raiz || !window.fetch || !window.JSON) return;
    galeria(raiz.getAttribute("data-base"), raiz.getAttribute("data-src") || "direto");
    new Chat(raiz).iniciar();
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", iniciar);
  else iniciar();
})();
