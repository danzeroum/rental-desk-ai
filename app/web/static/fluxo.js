// Página pública /fluxo (D094): comportamento da explicação dos processos em BPMN.
// Sem dependências. Tudo é melhoria progressiva: sem JS, a página continua legível (textos,
// desenhos originais e links de download), só sem visor, quiz, simulador e sumário ativo.
(function () {
  "use strict";

  var reduzMovimento = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  function $(sel, raiz) { return (raiz || document).querySelector(sel); }
  function $$(sel, raiz) { return Array.prototype.slice.call((raiz || document).querySelectorAll(sel)); }

  function lerGuardado(chave) {
    try { return window.localStorage.getItem(chave); } catch (e) { return null; }
  }
  function guardar(chave, valor) {
    try { window.localStorage.setItem(chave, valor); } catch (e) { /* navegação privada: segue sem guardar */ }
  }

  // ---------- aviso rápido (toast) ----------
  var toastTimer = null;
  function avisar(texto) {
    var t = $("#toast");
    if (!t) return;
    t.textContent = texto;
    t.classList.add("visivel");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { t.classList.remove("visivel"); }, 2800);
  }

  function copiar(texto, mensagem) {
    function reserva() {
      var area = document.createElement("textarea");
      area.value = texto;
      area.setAttribute("readonly", "");
      area.className = "oculto";
      document.body.appendChild(area);
      area.select();
      var ok = false;
      try { ok = document.execCommand("copy"); } catch (e) { ok = false; }
      area.remove();
      avisar(ok ? mensagem : "Não deu para copiar. Selecione o texto e copie à mão.");
    }
    if (navigator.clipboard && window.isSecureContext) {
      navigator.clipboard.writeText(texto).then(function () { avisar(mensagem); }, reserva);
    } else {
      reserva();
    }
  }

  // ---------- tema claro/escuro ----------
  function aplicarTema(tema) {
    document.documentElement.setAttribute("data-tema", tema);
    var botao = $("#tema-botao");
    if (!botao) return;
    var escuro = tema === "escuro";
    $("#tema-icone").textContent = escuro ? "☀️" : "🌙";
    $("#tema-rotulo").textContent = escuro ? "Claro" : "Escuro";
    botao.setAttribute("aria-label", escuro ? "Trocar para o tema claro" : "Trocar para o tema escuro");
  }
  function iniciarTema() {
    var sistemaEscuro = window.matchMedia("(prefers-color-scheme: dark)");
    var guardado = lerGuardado("theme");
    aplicarTema(guardado === "escuro" || guardado === "claro" ? guardado : (sistemaEscuro.matches ? "escuro" : "claro"));
    var botao = $("#tema-botao");
    if (botao) {
      botao.addEventListener("click", function () {
        var novo = document.documentElement.getAttribute("data-tema") === "escuro" ? "claro" : "escuro";
        guardar("theme", novo);
        aplicarTema(novo);
      });
    }
    sistemaEscuro.addEventListener("change", function (ev) {
      if (!lerGuardado("theme")) aplicarTema(ev.matches ? "escuro" : "claro");
    });
  }

  // ---------- barra de progresso da leitura ----------
  function iniciarProgressoLeitura() {
    var fill = $("#progresso-fill");
    if (!fill) return;
    var pendente = false;
    function atualizar() {
      pendente = false;
      var doc = document.documentElement;
      var total = doc.scrollHeight - doc.clientHeight;
      var fracao = total > 0 ? Math.min(1, Math.max(0, doc.scrollTop / total)) : 0;
      fill.style.transform = "scaleX(" + fracao.toFixed(4) + ")";
    }
    window.addEventListener("scroll", function () {
      if (!pendente) { pendente = true; window.requestAnimationFrame(atualizar); }
    }, { passive: true });
    atualizar();
  }

  // ---------- sumário com scroll-spy e progresso ----------
  var secoes = [];
  var linksSumario = [];
  function iniciarSumario() {
    linksSumario = $$("#sumario a");
    secoes = linksSumario.map(function (a) { return document.getElementById(a.getAttribute("href").slice(1)); })
      .filter(Boolean);
    var lidas = {};
    (lerGuardado("fluxo-lidas") || "").split(" ").forEach(function (id) { if (id) lidas[id] = true; });

    function marcarLidas() {
      var n = 0;
      linksSumario.forEach(function (a) {
        var id = a.getAttribute("href").slice(1);
        var lida = !!lidas[id];
        a.classList.toggle("lida", lida);
        if (lida) n += 1;
      });
      var texto = $("#progresso-texto");
      if (texto) texto.textContent = n + " de " + secoes.length + " seções lidas";
      var barra = $("#progresso-barra");
      if (barra) barra.style.transform = "scaleX(" + (secoes.length ? n / secoes.length : 0).toFixed(4) + ")";
      return n;
    }
    marcarLidas();

    if (!("IntersectionObserver" in window)) return;
    var ativo = new IntersectionObserver(function (entradas) {
      entradas.forEach(function (e) {
        if (!e.isIntersecting) return;
        linksSumario.forEach(function (a) {
          var atual = a.getAttribute("href") === "#" + e.target.id;
          a.classList.toggle("ativo", atual);
          if (atual) a.setAttribute("aria-current", "true"); else a.removeAttribute("aria-current");
        });
      });
    }, { rootMargin: "-30% 0px -55% 0px" });
    // Uma seção conta como lida quando o fim dela passa pela tela.
    var leitura = new IntersectionObserver(function (entradas) {
      entradas.forEach(function (e) {
        if (!e.isIntersecting) return;
        var id = e.target.parentElement.id;
        if (lidas[id]) return;
        lidas[id] = true;
        guardar("fluxo-lidas", Object.keys(lidas).join(" "));
        var n = marcarLidas();
        if (n === secoes.length) avisar("🎉 Você leu todas as seções do mapa.");
        else if (n % 5 === 0) avisar("📍 " + n + " de " + secoes.length + " seções lidas.");
      });
    }, { threshold: 1 });
    secoes.forEach(function (s) {
      ativo.observe(s);
      var fim = s.querySelector(".em-uma-frase:last-of-type") || s.lastElementChild;
      if (fim) leitura.observe(fim);
    });
  }

  // ---------- trilhas de leitura ----------
  function iniciarTrilhas() {
    var botoes = $$(".trilha");
    function aplicar(botao, rolar) {
      var ids = (botao.getAttribute("data-trilha") || "").split(" ").filter(Boolean);
      botoes.forEach(function (b) { b.setAttribute("aria-pressed", b === botao ? "true" : "false"); });
      linksSumario.forEach(function (a) {
        var id = a.getAttribute("href").slice(1);
        a.parentElement.classList.toggle("fora-da-trilha", ids.length > 0 && ids.indexOf(id) < 0);
      });
      guardar("fluxo-trilha", botoes.indexOf(botao).toString());
      if (rolar && ids.length) {
        var alvo = document.getElementById(ids[0]);
        if (alvo) alvo.scrollIntoView({ behavior: reduzMovimento ? "auto" : "smooth" });
      }
    }
    botoes.forEach(function (b) {
      b.setAttribute("aria-pressed", "false");
      b.addEventListener("click", function () {
        aplicar(b, true);
        avisar("Trilha \"" + b.textContent.trim() + "\": o sumário destaca as seções dela.");
      });
    });
    var guardada = parseInt(lerGuardado("fluxo-trilha") || "", 10);
    if (botoes[guardada]) aplicar(botoes[guardada], false);
  }

  // ---------- atalhos de teclado ----------
  function digitando(el) {
    return el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.isContentEditable);
  }
  function iniciarAtalhos() {
    document.addEventListener("keydown", function (ev) {
      if (ev.altKey || ev.ctrlKey || ev.metaKey || digitando(ev.target)) return;
      if ($("#visor") && $("#visor").open) return; // o visor tem os seus próprios atalhos
      var foco = document.activeElement;
      var indice = linksSumario.indexOf(foco);
      if (indice >= 0 && (ev.key === "ArrowDown" || ev.key === "ArrowUp")) {
        ev.preventDefault();
        var prox = linksSumario[(indice + (ev.key === "ArrowDown" ? 1 : -1) + linksSumario.length) % linksSumario.length];
        prox.focus();
        return;
      }
      if (ev.key === "Escape") {
        fecharPopover();
        $$("details[open]").forEach(function (d) { d.open = false; });
        return;
      }
      if (ev.key === "c" || ev.key === "C") {
        var atual = $("#sumario a.ativo");
        var id = atual ? atual.getAttribute("href") : "";
        copiar(window.location.origin + window.location.pathname + id, "Link da seção copiado.");
      }
    });
    // ↑ ↓ no sumário quando nada está focado: começa pelo item ativo.
    var sumario = $("#sumario");
    if (sumario) {
      sumario.addEventListener("focusin", function () { sumario.classList.add("navegando"); });
      sumario.addEventListener("focusout", function () { sumario.classList.remove("navegando"); });
    }
  }

  // ---------- glossário: popover dos termos ----------
  var popover = null;
  var termoAberto = null;
  function fecharPopover() {
    if (popover) popover.hidden = true;
    if (termoAberto) termoAberto.setAttribute("aria-expanded", "false");
    termoAberto = null;
  }
  function abrirPopover(termo) {
    var dd = document.getElementById("g-" + termo.getAttribute("data-termo"));
    var dt = document.getElementById("g-" + termo.getAttribute("data-termo") + "-t");
    if (!dd) return;
    if (!popover) {
      popover = document.createElement("div");
      popover.className = "popover-termo";
      popover.setAttribute("role", "tooltip");
      popover.hidden = true;
      document.body.appendChild(popover);
    }
    popover.innerHTML = "";
    var titulo = document.createElement("strong");
    titulo.textContent = dt ? dt.textContent : termo.textContent;
    var texto = document.createElement("span");
    texto.textContent = dd.textContent;
    var link = document.createElement("a");
    link.href = "#glossario";
    link.textContent = "Ver no glossário";
    popover.appendChild(titulo);
    popover.appendChild(texto);
    popover.appendChild(link);
    popover.hidden = false;
    var r = termo.getBoundingClientRect();
    var largura = popover.offsetWidth;
    var x = Math.min(Math.max(8, r.left + window.scrollX), window.scrollX + document.documentElement.clientWidth - largura - 8);
    var y = r.bottom + window.scrollY + 8;
    if (r.bottom + popover.offsetHeight + 16 > window.innerHeight) y = r.top + window.scrollY - popover.offsetHeight - 8;
    popover.style.left = x + "px";
    popover.style.top = y + "px";
    if (termoAberto && termoAberto !== termo) termoAberto.setAttribute("aria-expanded", "false");
    termoAberto = termo;
    termo.setAttribute("aria-expanded", "true");
  }
  function iniciarGlossario() {
    $$(".termo").forEach(function (t) {
      t.setAttribute("aria-expanded", "false");
      t.addEventListener("click", function (ev) {
        ev.stopPropagation();
        if (termoAberto === t) fecharPopover(); else abrirPopover(t);
      });
      t.addEventListener("mouseenter", function () { abrirPopover(t); });
      t.addEventListener("focus", function () { abrirPopover(t); });
      t.addEventListener("blur", function () { setTimeout(function () { if (termoAberto === t && !(popover && popover.matches(":hover"))) fecharPopover(); }, 150); });
      t.addEventListener("mouseleave", function () {
        setTimeout(function () {
          if (termoAberto === t && document.activeElement !== t && !(popover && popover.matches(":hover"))) fecharPopover();
        }, 200);
      });
    });
    document.addEventListener("click", function (ev) {
      if (popover && !popover.contains(ev.target)) fecharPopover();
    });
    window.addEventListener("resize", fecharPopover);
  }

  // ---------- quiz ----------
  function iniciarQuiz() {
    $$(".quiz").forEach(function (quiz) {
      var chave = "fluxo-quiz-" + quiz.getAttribute("data-quiz");
      var perguntas = $$(".quiz-pergunta", quiz);
      var placar = $(".quiz-placar", quiz);
      var respostas = {};
      try { respostas = JSON.parse(lerGuardado(chave) || "{}") || {}; } catch (e) { respostas = {}; }

      function atualizarPlacar() {
        var feitas = 0; var certas = 0;
        perguntas.forEach(function (p, i) {
          if (respostas[i] === undefined) return;
          feitas += 1;
          if (respostas[i]) certas += 1;
        });
        if (!placar) return;
        if (feitas === 0) { placar.textContent = ""; return; }
        placar.textContent = certas + " de " + perguntas.length + " certas" +
          (feitas === perguntas.length ? (certas === perguntas.length ? ". Perfeito!" : ". Releia a seção e tente de novo quando quiser.") : ".");
      }

      function responder(p, i, botao, silencioso) {
        var opcoes = $$(".quiz-opcao", p);
        var certa = botao.getAttribute("data-certa") === "sim";
        opcoes.forEach(function (o) {
          o.disabled = true;
          o.classList.toggle("certa", o.getAttribute("data-certa") === "sim");
          o.classList.toggle("errada", o === botao && !certa);
          o.setAttribute("aria-pressed", o === botao ? "true" : "false");
        });
        var retorno = $(".quiz-retorno", p);
        var correta = opcoes.filter(function (o) { return o.getAttribute("data-certa") === "sim"; })[0];
        retorno.textContent = certa ? "✓ Isso mesmo." : "✗ Não é bem isso. A resposta é: " + correta.textContent + ".";
        retorno.className = "quiz-retorno " + (certa ? "ok" : "erro");
        respostas[i] = certa;
        if (!silencioso) {
          guardar(chave, JSON.stringify(respostas));
          var tudo = perguntas.every(function (_, k) { return respostas[k] !== undefined; });
          if (tudo) avisar("Teste respondido. Veja o placar logo abaixo.");
        }
        atualizarPlacar();
      }

      perguntas.forEach(function (p, i) {
        var opcoes = $$(".quiz-opcao", p);
        opcoes.forEach(function (o, k) {
          o.addEventListener("click", function () { responder(p, i, o, false); });
          o.setAttribute("data-k", k);
        });
        if (respostas[i] !== undefined) {
          var escolhida = opcoes.filter(function (o) { return (o.getAttribute("data-certa") === "sim") === respostas[i]; })[0];
          if (escolhida) responder(p, i, escolhida, true);
        }
      });

      if (placar) {
        var refazer = document.createElement("button");
        refazer.type = "button";
        refazer.className = "secundario quiz-refazer";
        refazer.textContent = "Refazer o teste";
        refazer.addEventListener("click", function () {
          respostas = {};
          guardar(chave, "{}");
          perguntas.forEach(function (p) {
            $$(".quiz-opcao", p).forEach(function (o) {
              o.disabled = false;
              o.classList.remove("certa", "errada");
              o.removeAttribute("aria-pressed");
            });
            var r = $(".quiz-retorno", p);
            r.textContent = "";
            r.className = "quiz-retorno";
          });
          atualizarPlacar();
          var primeira = $(".quiz-opcao", quiz);
          if (primeira) primeira.focus();
        });
        placar.insertAdjacentElement("afterend", refazer);
      }
      atualizarPlacar();
    });
  }

  // ---------- a viagem: uma estação por vez ----------
  function iniciarViagem() {
    var passos = $$("#viagem-passos > li");
    var proximo = $("#viagem-proximo");
    var tudo = $("#viagem-tudo");
    if (!passos.length || !proximo) return;
    var visiveis = 1;
    function mostrar() {
      passos.forEach(function (li, i) {
        li.hidden = i >= visiveis;
        li.classList.toggle("recente", i === visiveis - 1 && visiveis > 1);
      });
      var acabou = visiveis >= passos.length;
      proximo.disabled = acabou;
      tudo.disabled = acabou;
      proximo.textContent = acabou ? "Fim da viagem" : "Mostrar a próxima estação";
    }
    proximo.addEventListener("click", function () {
      visiveis = Math.min(passos.length, visiveis + 1);
      mostrar();
      passos[visiveis - 1].scrollIntoView({ block: "nearest", behavior: reduzMovimento ? "auto" : "smooth" });
    });
    tudo.addEventListener("click", function () { visiveis = passos.length; mostrar(); });
    mostrar();
  }

  // ---------- mapa de metrô: estações acendem em sequência ----------
  function iniciarMetro() {
    var estacoes = $$(".metro .estacao");
    if (!estacoes.length || reduzMovimento || !("IntersectionObserver" in window)) return;
    var metro = $(".metro");
    metro.classList.add("animar");
    var obs = new IntersectionObserver(function (entradas) {
      if (!entradas[0].isIntersecting) return;
      obs.disconnect();
      estacoes.forEach(function (e, i) { setTimeout(function () { e.classList.add("acesa"); }, 120 * i); });
    }, { threshold: 0.4 });
    obs.observe(metro);
  }

  // ---------- simulador ----------
  var NOMES_ESTACAO = { 1: "Recepção", 2: "Portões", 3: "Motor", 4: "Envio", 5: "Passagem", 6: "Visita", 7: "Equipe", 8: "Parada" };
  function iniciarSimulador() {
    var chips = $$(".simulador .chip");
    var trilho = $("#simulador-trilho");
    var texto = $("#simulador-texto");
    var botaoCopiar = $("#simulador-copiar");
    var botaoLimpar = $("#simulador-limpar");
    if (!chips.length || !trilho) return;
    var atual = null;

    function limpar() {
      atual = null;
      chips.forEach(function (c) { c.setAttribute("aria-pressed", "false"); });
      trilho.innerHTML = "";
      texto.textContent = "Escolha uma situação ao lado.";
      texto.className = "simulador-vazio";
      botaoCopiar.disabled = true;
      botaoLimpar.disabled = true;
      $$(".metro .estacao").forEach(function (e) { e.classList.remove("no-cenario"); });
    }

    function escolher(chip) {
      atual = chip;
      chips.forEach(function (c) { c.setAttribute("aria-pressed", c === chip ? "true" : "false"); });
      var estacoes = chip.getAttribute("data-estacoes").split(" ");
      trilho.innerHTML = "";
      estacoes.forEach(function (n, i) {
        var li = document.createElement("li");
        li.className = "trilho-estacao linha-" + (n >= 5 && n <= 7 ? "equipe" : "assistente");
        var a = document.createElement("a");
        a.href = "#fluxo-0" + n;
        a.innerHTML = "<span class=\"estacao-mini\" aria-hidden=\"true\"></span>";
        a.firstChild.textContent = n;
        a.appendChild(document.createTextNode(" " + NOMES_ESTACAO[n]));
        li.appendChild(a);
        if (!reduzMovimento) li.classList.add("entrando");
        trilho.appendChild(li);
        if (!reduzMovimento) setTimeout(function () { li.classList.remove("entrando"); }, 90 * i + 30);
      });
      var fim = document.createElement("li");
      fim.className = "trilho-final";
      fim.textContent = "Final: " + chip.getAttribute("data-final");
      trilho.appendChild(fim);
      texto.textContent = chip.getAttribute("data-texto");
      texto.className = "";
      botaoCopiar.disabled = false;
      botaoLimpar.disabled = false;
      $$(".metro .estacao").forEach(function (e) {
        e.classList.toggle("no-cenario", estacoes.indexOf(e.getAttribute("data-estacao")) >= 0);
      });
    }

    chips.forEach(function (c) { c.addEventListener("click", function () { escolher(c); }); });
    botaoLimpar.addEventListener("click", function () { limpar(); chips[0].focus(); });
    botaoCopiar.addEventListener("click", function () {
      if (!atual) return;
      var estacoes = atual.getAttribute("data-estacoes").split(" ").map(function (n) { return n + " " + NOMES_ESTACAO[n]; });
      var resumo = atual.textContent.trim() + "\nEstações: " + estacoes.join(" → ") +
        "\nFinal: " + atual.getAttribute("data-final") + "\n" + atual.getAttribute("data-texto");
      copiar(resumo, "Resumo copiado.");
    });
  }

  // ---------- os 10 finais: filtro e busca ----------
  function semAcento(s) {
    return s.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
  }
  function iniciarFinais() {
    var cartoes = $$("#finais-lista .final");
    var chips = $$("#finais .chip");
    var busca = $("#finais-busca");
    var contador = $("#finais-contador");
    var vazio = $("#finais-vazio");
    if (!cartoes.length) return;
    var filtro = "todos";
    function aplicar() {
      var termo = semAcento((busca && busca.value || "").trim());
      var n = 0;
      cartoes.forEach(function (c) {
        var mostra = (filtro === "todos" || c.getAttribute("data-grupo") === filtro) &&
          (!termo || semAcento(c.textContent).indexOf(termo) >= 0);
        c.hidden = !mostra;
        if (mostra) n += 1;
      });
      contador.textContent = n === cartoes.length ? "Mostrando os " + n + " finais." : "Mostrando " + n + " de " + cartoes.length + " finais.";
      vazio.hidden = n > 0;
    }
    chips.forEach(function (c) {
      c.addEventListener("click", function () {
        filtro = c.getAttribute("data-filtro");
        chips.forEach(function (o) { o.setAttribute("aria-pressed", o === c ? "true" : "false"); });
        aplicar();
      });
    });
    if (busca) busca.addEventListener("input", aplicar);
    aplicar();
  }

  // ---------- matriz: dica flutuante ----------
  function iniciarMatriz() {
    var dica = $("#dica-flutuante");
    var celulas = $$("#matriz .celula");
    if (!dica || !celulas.length) return;
    function mostrar(c, x, y) {
      dica.textContent = c.getAttribute("data-dica");
      dica.hidden = false;
      var largura = dica.offsetWidth;
      var altura = dica.offsetHeight;
      var esquerda = Math.min(x + 14, document.documentElement.clientWidth - largura - 8);
      var topo = y + 18 + altura > window.innerHeight ? y - altura - 12 : y + 18;
      dica.style.left = Math.max(8, esquerda) + "px";
      dica.style.top = Math.max(8, topo) + "px";
    }
    function esconder() { dica.hidden = true; }
    celulas.forEach(function (c) {
      c.addEventListener("mousemove", function (ev) { mostrar(c, ev.clientX, ev.clientY); });
      c.addEventListener("mouseleave", esconder);
      c.addEventListener("focus", function () {
        var r = c.getBoundingClientRect();
        mostrar(c, r.left, r.bottom - 6);
      });
      c.addEventListener("blur", esconder);
    });
    window.addEventListener("scroll", esconder, { passive: true });
  }

  // ---------- flashcards ----------
  function iniciarFlashcards() {
    var cartoes = $$("#flashcards .flashcard");
    var virar = $("#flashcard-virar");
    var proximo = $("#flashcard-proximo");
    var embaralhar = $("#flashcard-embaralhar");
    var posicao = $("#flashcard-posicao");
    if (!cartoes.length || !virar) return;
    var ordem = cartoes.map(function (_, i) { return i; });
    var atual = 0;
    var virado = false;
    function mostrar() {
      cartoes.forEach(function (c, i) {
        var ativo = i === ordem[atual];
        c.hidden = !ativo;
        $(".flashcard-verso", c).hidden = !(ativo && virado);
        c.classList.toggle("virado", ativo && virado);
      });
      virar.textContent = virado ? "Esconder a resposta" : "Mostrar a resposta";
      virar.setAttribute("aria-expanded", virado ? "true" : "false");
      posicao.textContent = "Cartão " + (atual + 1) + " de " + cartoes.length;
    }
    virar.addEventListener("click", function () { virado = !virado; mostrar(); });
    cartoes.forEach(function (c) {
      c.addEventListener("click", function () { virado = !virado; mostrar(); });
    });
    proximo.addEventListener("click", function () {
      atual = (atual + 1) % cartoes.length;
      virado = false;
      mostrar();
      if (atual === 0) avisar("Você passou por todos os cartões. Recomeçando.");
    });
    embaralhar.addEventListener("click", function () {
      for (var i = ordem.length - 1; i > 0; i -= 1) {
        var j = Math.floor(Math.random() * (i + 1));
        var t = ordem[i]; ordem[i] = ordem[j]; ordem[j] = t;
      }
      atual = 0;
      virado = false;
      mostrar();
      avisar("Cartões embaralhados.");
    });
    mostrar();
  }

  // ---------- visor em tela grande ----------
  // O desenho original (SVG gerado pelo visualizador da biblioteca) é mostrado com zoom e
  // arraste. Os passos de cada seção sabem quais peças do desenho explicam (data-nos); o visor
  // leva a câmera até elas e desenha um destaque por cima, com as caixas lidas do .bpmn
  // (diagramas.json, gerado por docs/processos/fonte/pagina.mjs).
  var visor = {
    dados: null, carregando: null, arquivo: null, info: null,
    escala: 1, x: 0, y: 0, passos: [], passoAtual: -1, arrastando: null
  };

  function carregarDados() {
    if (visor.dados) return Promise.resolve(visor.dados);
    if (visor.carregando) return visor.carregando;
    var lista = $("#visor-arquivos");
    visor.carregando = fetch(lista.getAttribute("data-dados"), { credentials: "same-origin" })
      .then(function (r) {
        if (!r.ok) throw new Error("HTTP " + r.status);
        return r.json();
      })
      .then(function (d) { visor.dados = d; return d; })
      .catch(function () { visor.carregando = null; visor.dados = null; return null; });
    return visor.carregando;
  }

  function infoArquivo(arquivo) {
    var li = $("#visor-arquivos li[data-arquivo=\"" + arquivo + "\"]");
    if (!li) return null;
    return { titulo: li.getAttribute("data-titulo"), svg: li.getAttribute("data-svg"), bpmn: li.getAttribute("data-bpmn") };
  }

  function aplicarCamera(suave) {
    var mundo = $("#visor-mundo");
    mundo.classList.toggle("suave", !!suave && !reduzMovimento);
    mundo.style.transform = "translate(" + visor.x.toFixed(1) + "px," + visor.y.toFixed(1) + "px) scale(" + visor.escala.toFixed(4) + ")";
  }

  function tamanhoDesenho() {
    var d = visor.dados && visor.dados[visor.arquivo];
    if (d) return { w: d.viewBox[2], h: d.viewBox[3] };
    var img = $("#visor-img");
    return { w: img.naturalWidth || 1000, h: img.naturalHeight || 600 };
  }

  function enquadrar(caixa, suave, maximo) {
    var palco = $("#visor-palco");
    var pw = palco.clientWidth;
    var ph = palco.clientHeight;
    var margem = 48;
    var escala = Math.min((pw - margem * 2) / caixa.w, (ph - margem * 2) / caixa.h);
    escala = Math.max(0.1, Math.min(maximo || 4, escala));
    visor.escala = escala;
    visor.x = pw / 2 - (caixa.x + caixa.w / 2) * escala;
    visor.y = ph / 2 - (caixa.y + caixa.h / 2) * escala;
    aplicarCamera(suave);
  }

  function ajustarTudo(suave) {
    var t = tamanhoDesenho();
    enquadrar({ x: 0, y: 0, w: t.w, h: t.h }, suave, 2);
  }

  function zoomEm(fator, cx, cy) {
    var palco = $("#visor-palco");
    if (cx === undefined) { cx = palco.clientWidth / 2; cy = palco.clientHeight / 2; }
    var nova = Math.max(0.1, Math.min(6, visor.escala * fator));
    var f = nova / visor.escala;
    visor.x = cx - (cx - visor.x) * f;
    visor.y = cy - (cy - visor.y) * f;
    visor.escala = nova;
    aplicarCamera(false);
  }

  function limparDestaques() {
    $("#visor-destaques").innerHTML = "";
  }

  // Converte as caixas do .bpmn para as coordenadas da imagem: a imagem começa na origem do viewBox.
  function caixasDosNos(nos) {
    var d = visor.dados && visor.dados[visor.arquivo];
    if (!d) return [];
    var ox = d.viewBox[0];
    var oy = d.viewBox[1];
    return nos.map(function (id) { return d.nos[id]; }).filter(Boolean).map(function (b) {
      return { x: b[0] - ox, y: b[1] - oy, w: b[2], h: b[3] };
    });
  }

  function destacar(nos, suave) {
    limparDestaques();
    var caixas = caixasDosNos(nos);
    if (!caixas.length) { ajustarTudo(suave); return; }
    var camada = $("#visor-destaques");
    var x1 = Infinity, y1 = Infinity, x2 = -Infinity, y2 = -Infinity;
    caixas.forEach(function (c) {
      var folga = 8;
      var div = document.createElement("div");
      div.className = "destaque";
      div.style.left = (c.x - folga) + "px";
      div.style.top = (c.y - folga) + "px";
      div.style.width = (c.w + folga * 2) + "px";
      div.style.height = (c.h + folga * 2) + "px";
      camada.appendChild(div);
      x1 = Math.min(x1, c.x); y1 = Math.min(y1, c.y);
      x2 = Math.max(x2, c.x + c.w); y2 = Math.max(y2, c.y + c.h);
    });
    var folgaCena = 140;
    enquadrar({ x: x1 - folgaCena, y: y1 - folgaCena, w: x2 - x1 + folgaCena * 2, h: y2 - y1 + folgaCena * 2 }, suave, 1.6);
  }

  function irAoPasso(i, suave) {
    if (i < 0 || i >= visor.passos.length) return;
    visor.passoAtual = i;
    $$("#visor-passos button").forEach(function (b, k) {
      b.classList.toggle("ativo", k === i);
      if (k === i) b.setAttribute("aria-current", "step"); else b.removeAttribute("aria-current");
    });
    var atual = $$("#visor-passos button")[i];
    if (atual) atual.scrollIntoView({ block: "nearest" });
    $("#visor-anterior").disabled = i <= 0;
    $("#visor-proximo").disabled = i >= visor.passos.length - 1;
    destacar(visor.passos[i].nos, suave);
  }

  // Os passos vêm da lista "Em palavras simples" do mesmo fluxo, quando existe na página.
  function passosDoFluxo(arquivo) {
    var lista = $("ol.passos[data-fluxo=\"" + arquivo + "\"]");
    if (!lista) return [];
    return $$(":scope > li", lista).map(function (li) {
      var botao = $(".ver-desenho", li);
      return {
        texto: $("span", li).textContent.trim(),
        nos: ((botao && botao.getAttribute("data-nos")) || "").split(" ").filter(Boolean)
      };
    });
  }

  function montarPassos(arquivo, nosPedidos, textoPedido) {
    visor.passos = passosDoFluxo(arquivo);
    var inicial = -1;
    if (nosPedidos.length) {
      var chave = nosPedidos.join(" ");
      inicial = visor.passos.findIndex(function (p) { return p.nos.join(" ") === chave; });
      if (inicial < 0) {
        visor.passos.unshift({ texto: textoPedido || "O trecho que você escolheu", nos: nosPedidos });
        inicial = 0;
      }
    }
    var ol = $("#visor-passos");
    ol.innerHTML = "";
    visor.passos.forEach(function (p, i) {
      var li = document.createElement("li");
      var b = document.createElement("button");
      b.type = "button";
      b.className = "visor-passo";
      b.textContent = p.texto;
      b.addEventListener("click", function () { irAoPasso(i, true); });
      li.appendChild(b);
      ol.appendChild(li);
    });
    var lado = $(".visor-lado");
    lado.hidden = visor.passos.length === 0;
    $("#visor-anterior").disabled = true;
    $("#visor-proximo").disabled = visor.passos.length < 2;
    return inicial;
  }

  function textoDoGatilho(botao) {
    var item = botao.closest("li, article");
    if (!item) return "";
    var span = $(":scope > span", item);
    if (span) return span.textContent.trim();
    var titulo = $("h3", item);
    return titulo ? titulo.textContent.trim() : "";
  }

  function abrirVisor(arquivo, nos, gatilho) {
    var dialogo = $("#visor");
    var info = infoArquivo(arquivo);
    if (!dialogo || !info) return;
    if (typeof dialogo.showModal !== "function") {
      window.open(info.svg, "_blank", "noopener");
      return;
    }
    visor.arquivo = arquivo;
    visor.info = info;
    visor.gatilho = gatilho || null;
    $("#visor-titulo").textContent = info.titulo;
    var baixarBpmn = $("#visor-bpmn");
    baixarBpmn.href = info.bpmn;
    baixarBpmn.setAttribute("download", arquivo + ".bpmn");
    var baixarSvg = $("#visor-svg");
    baixarSvg.href = info.svg;
    baixarSvg.setAttribute("download", arquivo + ".svg");
    limparDestaques();
    var inicial = montarPassos(arquivo, nos, gatilho ? textoDoGatilho(gatilho) : "");
    var img = $("#visor-img");
    img.alt = "Desenho BPMN original: " + info.titulo + ".";
    dialogo.showModal();
    document.documentElement.classList.add("visor-aberto");
    var palco = $("#visor-palco");

    function pronto() {
      carregarDados().then(function () {
        var t = tamanhoDesenho();
        img.width = t.w;
        img.height = t.h;
        $("#visor-destaques").style.width = t.w + "px";
        $("#visor-destaques").style.height = t.h + "px";
        if (inicial >= 0) irAoPasso(inicial, false);
        else { visor.passoAtual = -1; ajustarTudo(false); }
        palco.focus({ preventScroll: true });
      });
    }
    if (img.getAttribute("src") !== info.svg) {
      img.classList.add("carregando");
      img.onload = function () { img.classList.remove("carregando"); pronto(); };
      img.onerror = function () { img.classList.remove("carregando"); avisar("Não deu para abrir o desenho. Use o botão Baixar imagem."); };
      img.src = info.svg;
    } else {
      pronto();
    }
  }

  function fecharVisor() {
    var dialogo = $("#visor");
    if (dialogo.open) dialogo.close();
  }

  function iniciarVisor() {
    var dialogo = $("#visor");
    if (!dialogo) return;
    document.addEventListener("click", function (ev) {
      var botao = ev.target.closest(".ver-desenho, .original-abrir");
      if (!botao) return;
      ev.preventDefault();
      var nos = (botao.getAttribute("data-nos") || "").split(" ").filter(Boolean);
      abrirVisor(botao.getAttribute("data-fluxo"), nos, botao.classList.contains("ver-desenho") ? botao : null);
      visor.foco = botao;
    });
    dialogo.addEventListener("close", function () {
      document.documentElement.classList.remove("visor-aberto");
      if (visor.foco && document.body.contains(visor.foco)) visor.foco.focus({ preventScroll: true });
    });
    $("#visor-fechar").addEventListener("click", fecharVisor);
    // Clique no fundo escurecido (fora da caixa) também fecha.
    dialogo.addEventListener("click", function (ev) { if (ev.target === dialogo) fecharVisor(); });
    $$("[data-zoom]", dialogo).forEach(function (b) {
      b.addEventListener("click", function () {
        var tipo = b.getAttribute("data-zoom");
        if (tipo === "mais") zoomEm(1.25);
        else if (tipo === "menos") zoomEm(0.8);
        else { limparDestaques(); ajustarTudo(true); }
      });
    });
    $("#visor-anterior").addEventListener("click", function () { irAoPasso(visor.passoAtual - 1, true); });
    $("#visor-proximo").addEventListener("click", function () { irAoPasso(visor.passoAtual + 1, true); });

    var palco = $("#visor-palco");
    palco.addEventListener("wheel", function (ev) {
      ev.preventDefault();
      var r = palco.getBoundingClientRect();
      zoomEm(ev.deltaY < 0 ? 1.12 : 1 / 1.12, ev.clientX - r.left, ev.clientY - r.top);
    }, { passive: false });

    // Arraste com mouse, caneta ou um dedo; pinça com dois dedos.
    var ponteiros = {};
    var pinca = null;
    palco.addEventListener("pointerdown", function (ev) {
      palco.setPointerCapture(ev.pointerId);
      ponteiros[ev.pointerId] = { x: ev.clientX, y: ev.clientY };
      var ids = Object.keys(ponteiros);
      if (ids.length === 2) {
        var a = ponteiros[ids[0]], b = ponteiros[ids[1]];
        pinca = { dist: Math.hypot(a.x - b.x, a.y - b.y) };
        visor.arrastando = null;
      } else {
        visor.arrastando = { x: ev.clientX - visor.x, y: ev.clientY - visor.y };
        palco.classList.add("arrastando");
      }
    });
    palco.addEventListener("pointermove", function (ev) {
      if (!ponteiros[ev.pointerId]) return;
      ponteiros[ev.pointerId] = { x: ev.clientX, y: ev.clientY };
      var ids = Object.keys(ponteiros);
      if (pinca && ids.length === 2) {
        var a = ponteiros[ids[0]], b = ponteiros[ids[1]];
        var dist = Math.hypot(a.x - b.x, a.y - b.y);
        var r = palco.getBoundingClientRect();
        zoomEm(dist / pinca.dist, (a.x + b.x) / 2 - r.left, (a.y + b.y) / 2 - r.top);
        pinca.dist = dist;
      } else if (visor.arrastando) {
        visor.x = ev.clientX - visor.arrastando.x;
        visor.y = ev.clientY - visor.arrastando.y;
        aplicarCamera(false);
      }
    });
    function soltar(ev) {
      delete ponteiros[ev.pointerId];
      if (Object.keys(ponteiros).length < 2) pinca = null;
      if (!Object.keys(ponteiros).length) { visor.arrastando = null; palco.classList.remove("arrastando"); }
    }
    palco.addEventListener("pointerup", soltar);
    palco.addEventListener("pointercancel", soltar);

    dialogo.addEventListener("keydown", function (ev) {
      if (ev.altKey || ev.ctrlKey || ev.metaKey) return;
      var passo = 80;
      switch (ev.key) {
        case "+": case "=": zoomEm(1.25); break;
        case "-": case "_": zoomEm(0.8); break;
        case "0": limparDestaques(); ajustarTudo(true); break;
        case "n": case "N": irAoPasso(visor.passoAtual + 1, true); break;
        case "p": case "P": irAoPasso(visor.passoAtual - 1, true); break;
        case "ArrowLeft": if (document.activeElement !== palco) return; visor.x += passo; aplicarCamera(false); break;
        case "ArrowRight": if (document.activeElement !== palco) return; visor.x -= passo; aplicarCamera(false); break;
        case "ArrowUp": if (document.activeElement !== palco) return; visor.y += passo; aplicarCamera(false); break;
        case "ArrowDown": if (document.activeElement !== palco) return; visor.y -= passo; aplicarCamera(false); break;
        default: return;
      }
      ev.preventDefault();
    });
    window.addEventListener("resize", function () {
      if (!dialogo.open) return;
      if (visor.passoAtual >= 0) irAoPasso(visor.passoAtual, false); else ajustarTudo(false);
    });
  }

  function iniciar() {
    iniciarTema();
    iniciarProgressoLeitura();
    iniciarSumario();
    iniciarTrilhas();
    iniciarAtalhos();
    iniciarGlossario();
    iniciarQuiz();
    iniciarViagem();
    iniciarMetro();
    iniciarSimulador();
    iniciarFinais();
    iniciarMatriz();
    iniciarFlashcards();
    iniciarVisor();
    document.documentElement.classList.add("fluxo-js");
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", iniciar);
  else iniciar();
})();
