/* Atlas BPM · Operador (D134). Sem dependência externa e sem handler embutido: tudo por
   addEventListener e delegação. Também roda embutido no HTML offline (file://): localStorage pode
   faltar, então toda leitura/gravação é protegida. Os dados vêm do bloco application/json. */
(function () {
  "use strict";

  var $ = function (sel, raiz) { return (raiz || document).querySelector(sel); };
  var $$ = function (sel, raiz) { return Array.prototype.slice.call((raiz || document).querySelectorAll(sel)); };
  var DADOS = {};

  function guardar(chave, valor) {
    try { window.localStorage.setItem("atlas-bpm:" + chave, JSON.stringify(valor)); } catch (e) { /* sem armazenamento */ }
  }
  function ler(chave, padrao) {
    try {
      var bruto = window.localStorage.getItem("atlas-bpm:" + chave);
      return bruto === null ? padrao : JSON.parse(bruto);
    } catch (e) { return padrao; }
  }

  // ---------- toast singleton ----------
  var toastTimer = null;
  function toast(texto) {
    var t = $("#toast");
    if (!t) return;
    t.textContent = texto;
    t.classList.add("visivel");
    window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(function () { t.classList.remove("visivel"); }, 2600);
  }

  function copiar(texto, aviso) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(texto).then(function () { toast(aviso); }, function () { toast(texto); });
    } else {
      toast(texto);
    }
  }

  // ---------- tema ----------
  function aplicarTema(tema) {
    var escuro = tema === "escuro";
    document.documentElement.setAttribute("data-tema", tema);
    var icone = $("#tema-icone"), rotulo = $("#tema-rotulo");
    if (icone) icone.textContent = escuro ? "☀️" : "🌙";
    if (rotulo) rotulo.textContent = escuro ? "Claro" : "Escuro";
  }
  function iniciarTema() {
    var salvo = ler("tema", null);
    var sistema = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches ? "escuro" : "claro";
    aplicarTema(salvo || sistema);
    var botao = $("#tema-botao");
    if (botao) botao.addEventListener("click", function () {
      var novo = document.documentElement.getAttribute("data-tema") === "escuro" ? "claro" : "escuro";
      aplicarTema(novo);
      guardar("tema", novo);
      toast(novo === "escuro" ? "Tema escuro." : "Tema claro.");
    });
  }

  // ---------- lentes e trilhas (grupos de rádio) ----------
  function marcarRadio(grupo, attr, valor) {
    $$(grupo + " [" + attr + "]").forEach(function (b) {
      b.setAttribute("aria-checked", b.getAttribute(attr) === valor ? "true" : "false");
    });
  }
  function aplicarLente(lente) {
    document.body.setAttribute("data-lente", lente);
    marcarRadio(".lentes", "data-lente", lente);
  }
  function aplicarTrilha(trilha) {
    document.body.setAttribute("data-trilha", trilha);
    marcarRadio(".trilhas", "data-trilha", trilha);
    $$(".secao[data-trilhas], #sumario li[data-trilhas]").forEach(function (el) {
      var dentro = trilha === "todas" || el.getAttribute("data-trilhas").split(" ").indexOf(trilha) >= 0;
      el.classList.toggle("fora-da-trilha", !dentro);
    });
  }
  function iniciarGrupos() {
    aplicarLente(ler("lente", "ceo"));
    aplicarTrilha(ler("trilha", "todas"));
    document.addEventListener("click", function (ev) {
      var lente = ev.target.closest(".lentes [data-lente]");
      if (lente) {
        aplicarLente(lente.getAttribute("data-lente"));
        guardar("lente", lente.getAttribute("data-lente"));
        toast("Lente: " + lente.textContent.trim());
        return;
      }
      var trilha = ev.target.closest(".trilhas [data-trilha]");
      if (trilha) {
        aplicarTrilha(trilha.getAttribute("data-trilha"));
        guardar("trilha", trilha.getAttribute("data-trilha"));
        toast("Trilha: " + trilha.textContent.trim());
      }
    });
    // setas dentro de um grupo de rádio
    $$(".lentes, .trilhas").forEach(function (grupo) {
      grupo.addEventListener("keydown", function (ev) {
        if (["ArrowRight", "ArrowLeft", "ArrowDown", "ArrowUp"].indexOf(ev.key) < 0) return;
        var botoes = $$("[role=radio]", grupo);
        var i = botoes.indexOf(document.activeElement);
        if (i < 0) return;
        ev.preventDefault();
        var passo = ev.key === "ArrowRight" || ev.key === "ArrowDown" ? 1 : -1;
        var prox = botoes[(i + passo + botoes.length) % botoes.length];
        prox.focus();
        prox.click();
      });
    });
  }

  // ---------- leitura: barra, scroll-spy e progresso ----------
  var linksSumario = [];
  function iniciarLeitura() {
    var fill = $("#barra-leitura-fill");
    var pendente = false;
    function atualizar() {
      pendente = false;
      var max = document.documentElement.scrollHeight - window.innerHeight;
      var fracao = max > 0 ? Math.min(1, window.scrollY / max) : 0;
      if (fill) fill.style.transform = "scaleX(" + fracao.toFixed(4) + ")";
    }
    window.addEventListener("scroll", function () {
      if (!pendente) { pendente = true; window.requestAnimationFrame(atualizar); }
    }, { passive: true });
    atualizar();

    linksSumario = $$("#sumario a");
    if (!("IntersectionObserver" in window)) return;
    var spy = new IntersectionObserver(function (entradas) {
      entradas.forEach(function (e) {
        if (!e.isIntersecting) return;
        linksSumario.forEach(function (a) {
          var atual = a.getAttribute("href") === "#" + e.target.id;
          a.classList.toggle("ativo", atual);
          if (atual) a.setAttribute("aria-current", "true"); else a.removeAttribute("aria-current");
        });
      });
    }, { rootMargin: "-30% 0px -60% 0px" });
    $$(".secao").forEach(function (s) { spy.observe(s); });

    var feitos = ler("progresso", {});
    var caixas = $$("#progresso input[data-secao]");
    function contar() {
      var n = caixas.filter(function (c) { return c.checked; }).length;
      var txt = $("#progresso-texto");
      if (txt) txt.textContent = n + "/" + caixas.length;
    }
    caixas.forEach(function (c) {
      c.checked = !!feitos[c.getAttribute("data-secao")];
      c.addEventListener("change", function () {
        feitos[c.getAttribute("data-secao")] = c.checked;
        guardar("progresso", feitos);
        contar();
      });
    });
    contar();
    var fim = new IntersectionObserver(function (entradas) {
      entradas.forEach(function (e) {
        if (!e.isIntersecting) return;
        var secao = e.target.closest(".secao");
        var caixa = secao && $('#progresso input[data-secao="' + secao.id + '"]');
        if (caixa && !caixa.checked) {
          caixa.checked = true;
          feitos[secao.id] = true;
          guardar("progresso", feitos);
          contar();
          toast("Seção concluída: " + $(".numero", secao).textContent);
        }
      });
    }, { threshold: 1 });
    $$(".secao .em-uma-frase").forEach(function (p) { fim.observe(p); });
  }

  // ---------- atalhos ----------
  function digitando(el) {
    return el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.tagName === "SELECT" || el.isContentEditable);
  }
  function fecharFlutuantes() {
    fecharPopover();
    esconderTooltip();
    $$("details.exportar[open]").forEach(function (d) { d.open = false; });
  }
  function iniciarAtalhos() {
    document.addEventListener("keydown", function (ev) {
      if (ev.altKey || ev.ctrlKey || ev.metaKey) return;
      if (ev.key === "Escape") {
        var abertos = $$("#popover:not([hidden]), details.exportar[open]");
        fecharFlutuantes();
        if (!abertos.length) $$(".card-processo[open]").forEach(function (d) { d.open = false; });
        return;
      }
      if (digitando(ev.target)) return;
      var indice = linksSumario.indexOf(document.activeElement);
      if (ev.key === "ArrowDown" || ev.key === "ArrowUp") {
        if (indice < 0) return;
        ev.preventDefault();
        var visiveis = linksSumario.filter(function (a) { return !a.parentNode.classList.contains("fora-da-trilha"); });
        var i = visiveis.indexOf(document.activeElement);
        visiveis[(i + (ev.key === "ArrowDown" ? 1 : -1) + visiveis.length) % visiveis.length].focus();
        return;
      }
      if (ev.key === "c" || ev.key === "C") {
        var atual = $("#sumario a.ativo");
        var id = atual ? atual.getAttribute("href") : "";
        copiar(window.location.href.split("#")[0] + id, "Link da seção copiado.");
      }
    });
  }

  // ---------- navegação: Z, cartões e marcos ----------
  function abrirProcesso(id) {
    var card = document.getElementById("proc-" + id);
    if (!card) return;
    var filtrado = card.classList.contains("filtrado");
    if (filtrado) limparFiltros();
    card.open = true;
    card.scrollIntoView({ block: "start" });
    var resumo = $("summary", card);
    if (resumo) resumo.focus({ preventScroll: true });
  }
  function iniciarNavegacao() {
    document.addEventListener("click", function (ev) {
      var abrir = ev.target.closest("[data-abrir]");
      if (abrir) {
        ev.preventDefault();
        abrirProcesso(abrir.getAttribute("data-abrir"));
        return;
      }
      var cen = ev.target.closest("[data-cenario]");
      if (cen) {
        var radio = $('input[name="cenario"][value="' + cen.getAttribute("data-cenario") + '"]');
        if (radio) { radio.checked = true; iniciarCenario(radio.value); }
      }
      var marco = ev.target.closest(".marco-botao");
      if (marco) {
        var alvo = document.getElementById(marco.getAttribute("aria-controls"));
        var aberto = marco.getAttribute("aria-expanded") === "true";
        marco.setAttribute("aria-expanded", aberto ? "false" : "true");
        if (alvo) alvo.hidden = aberto;
      }
      var estado = ev.target.closest(".filtro-estado");
      if (estado) {
        var valor = estado.getAttribute("data-estado");
        $$(".filtro-estado").forEach(function (b) { b.setAttribute("aria-pressed", b === estado ? "true" : "false"); });
        $$(".as-is tbody tr").forEach(function (tr) {
          tr.hidden = valor !== "todos" && tr.getAttribute("data-estado") !== valor;
        });
      }
      var aviso = ev.target.closest("[data-avisar]");
      if (aviso) toast(aviso.getAttribute("data-avisar"));
      var exp = ev.target.closest("[data-exportar]");
      if (exp) exportarJson();
    });
  }

  function exportarJson() {
    var bloco = $("#atlas-inventario") || $("#atlas-dados");
    var blob = new Blob([bloco.getAttribute("data-json")], { type: "application/json" });
    var a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "atlas-bpm-assistente-certo.json";
    document.body.appendChild(a);
    a.click();
    window.setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 500);
    toast("JSON exportado.");
  }

  // ---------- grafo de dependências ----------
  function iniciarGrafo() {
    var svg = $("#grafo");
    if (!svg) return;
    var figura = svg.closest(".grafo");
    var legenda = $("#grafo-legenda");
    function selecionar(no) {
      var id = no.getAttribute("data-proc");
      var ja = no.classList.contains("selecionado");
      $$(".no-grafo", svg).forEach(function (n) {
        n.classList.remove("selecionado", "entrada", "saida");
        n.setAttribute("aria-pressed", "false");
      });
      $$(".aresta", svg).forEach(function (l) { l.classList.remove("realce-entrada", "realce-saida"); });
      if (ja) { figura.classList.remove("focado"); legenda.textContent = "Nenhum processo selecionado."; return; }
      figura.classList.add("focado");
      no.classList.add("selecionado");
      no.setAttribute("aria-pressed", "true");
      var entra = [], sai = [];
      (DADOS.arestas || []).forEach(function (a) {
        if (a.para === id) entra.push(a.de);
        if (a.de === id) sai.push(a.para);
      });
      $$(".aresta", svg).forEach(function (l) {
        if (l.getAttribute("data-para") === id) l.classList.add("realce-entrada");
        if (l.getAttribute("data-de") === id) l.classList.add("realce-saida");
      });
      entra.forEach(function (c) { var n = $('.no-grafo[data-proc="' + c + '"]', svg); if (n) n.classList.add("entrada"); });
      sai.forEach(function (c) { var n = $('.no-grafo[data-proc="' + c + '"]', svg); if (n) n.classList.add("saida"); });
      legenda.textContent = id + " — alimentado por: " + (entra.join(", ") || "nenhum") + " · dispara: " + (sai.join(", ") || "nenhum") + ".";
    }
    svg.addEventListener("click", function (ev) {
      var no = ev.target.closest(".no-grafo");
      if (no) selecionar(no);
    });
    svg.addEventListener("keydown", function (ev) {
      var no = ev.target.closest(".no-grafo");
      if (no && (ev.key === "Enter" || ev.key === " ")) { ev.preventDefault(); selecionar(no); }
    });
  }

  // ---------- simulador ----------
  var sim = { cenario: null, passo: -1 };
  function cenarioAtual() {
    return (DADOS.cenarios || []).filter(function (c) { return c.id === sim.cenario; })[0];
  }
  function preencher(id, texto) {
    var el = document.getElementById(id);
    if (!el) return;
    el.textContent = texto || "—";
    el.classList.remove("mudou");
    void el.offsetWidth;
    el.classList.add("mudou");
  }
  function desenharSim() {
    var c = cenarioAtual();
    var lista = $("#sim-passos");
    if (!c || !lista) return;
    lista.textContent = "";
    c.passos.forEach(function (p, i) {
      if (i > sim.passo) return;
      var li = document.createElement("li");
      var b = document.createElement("button");
      b.type = "button";
      b.textContent = p.raia + " · " + p.etapa;
      b.setAttribute("data-passo", String(i));
      li.appendChild(b);
      if (i === sim.passo) { li.classList.add("atual"); li.setAttribute("aria-current", "step"); }
      lista.appendChild(li);
    });
    $("#sim-titulo").textContent = c.titulo + (sim.passo >= 0 ? " — passo " + (sim.passo + 1) + " de " + c.passos.length : "");
    var p = c.passos[sim.passo];
    preencher("sim-raia", p && p.raia);
    preencher("sim-etapa", p && p.etapa);
    preencher("sim-regra", p && (p.regra ? p.regra + (DADOS.regras[p.regra] ? " — " + DADOS.regras[p.regra].nome : "") : "Nenhuma regra DMN neste passo"));
    preencher("sim-infra", p && p.infra);
    preencher("sim-fail", p && p.fail_closed);
    preencher("sim-evento", p && (p.evento + (p.evento_codigo ? " [" + p.evento_codigo + "]" : "")));
    preencher("sim-arquivos", p && p.arquivos.join(" · "));
    $("#sim-anterior").disabled = sim.passo <= 0;
    $("#sim-proximo").disabled = sim.passo >= c.passos.length - 1;
  }
  function iniciarCenario(id) {
    sim.cenario = id;
    sim.passo = 0;
    desenharSim();
  }
  function iniciarSimulador() {
    var primeiro = $('input[name="cenario"]:checked');
    if (!primeiro) return;
    iniciarCenario(primeiro.value);
    document.addEventListener("change", function (ev) {
      if (ev.target.name === "cenario") iniciarCenario(ev.target.value);
    });
    $("#sim-proximo").addEventListener("click", function () {
      var c = cenarioAtual();
      if (c && sim.passo < c.passos.length - 1) { sim.passo += 1; desenharSim(); }
      if (c && sim.passo === c.passos.length - 1) toast("Instância concluída: " + c.titulo);
    });
    $("#sim-anterior").addEventListener("click", function () {
      if (sim.passo > 0) { sim.passo -= 1; desenharSim(); }
    });
    $("#sim-reiniciar").addEventListener("click", function () { sim.passo = 0; desenharSim(); });
    $("#sim-passos").addEventListener("click", function (ev) {
      var b = ev.target.closest("[data-passo]");
      if (b) { sim.passo = parseInt(b.getAttribute("data-passo"), 10); desenharSim(); }
    });
  }

  // ---------- pulso: atualizar sem recarregar ----------
  function itens(obj) {
    var ul = document.createElement("ul");
    Object.keys(obj || {}).forEach(function (k) {
      var li = document.createElement("li");
      li.textContent = k + ": " + obj[k];
      ul.appendChild(li);
    });
    return ul;
  }
  function cartaoMetrica(titulo, conteudo) {
    var art = document.createElement("article");
    art.className = "metrica";
    var h = document.createElement("h3");
    h.textContent = titulo;
    art.appendChild(h);
    art.appendChild(conteudo);
    return art;
  }
  function desenharPulso(p) {
    var corpo = $("#pulso-corpo");
    if (!corpo) return;
    corpo.textContent = "";
    var grade = document.createElement("div");
    grade.className = "pulso-grade";
    var servicos = {};
    Object.keys(p.servicos).forEach(function (k) {
      var s = p.servicos[k];
      servicos[k] = (s.ok ? "ok" : "falhou") + (s.latencia_ms !== null ? " (" + s.latencia_ms + " ms)" : "");
    });
    grade.appendChild(cartaoMetrica("Serviços", itens(servicos)));
    if (p.disponivel) {
      grade.appendChild(cartaoMetrica("Imobiliárias (" + p.imobiliarias.total + ")", itens(Object.assign({}, p.imobiliarias.por_status))));
      grade.appendChild(cartaoMetrica("Conversas e passagens", itens({
        "Takeover ativo": (p.conversas || {}).takeover_ativo || 0,
        "Passagens abertas": (p.passagens || {}).abertas || 0
      })));
      [["propostas", "Propostas (P-02)"], ["kit_pedidos", "Pedidos do Kit Físico"], ["expedicoes", "Expedições Correios"], ["interessados", "Interessados (Tenant Zero)"], ["unidades", "Unidades do quarto (D135)"], ["telemetria_qr_30d", "QR: Utilidade vs Descoberta (30 dias)"], ["parceiros", "Parceiros: 3 travas"], ["parceiros_ical", "Frescor por iCal (D136)"], ["ponte_turismo_30d", "Ponte com o turismo (30 dias, D136)"], ["resumo_quarto_semana", "Resumo de 4 linhas: semana anterior (D136)"]].forEach(function (par) {
        grade.appendChild(cartaoMetrica(par[1], Object.keys(p[par[0]] || {}).length ? itens(p[par[0]]) : document.createTextNode("Nenhuma instância ainda.")));
      });
      var custo = Object.assign({}, p.custos_llm_mes || {});
      Object.keys(p.teto_custo || {}).forEach(function (k) { custo["teto " + k] = p.teto_custo[k]; });
      if (!p.custo_preco_configurado) custo["Lacuna"] = "tabela de preço do LLM não configurada";
      grade.appendChild(cartaoMetrica("Custo do LLM no mês (D135)", itens(custo)));
      grade.appendChild(cartaoMetrica("Banco", itens({ "Tabelas com FORCE RLS": p.tabelas_force_rls })));
    }
    corpo.appendChild(grade);
  }
  function iniciarPulso() {
    var botao = $("#pulso-atualizar");
    if (!botao) return;
    botao.addEventListener("click", function () {
      botao.disabled = true;
      fetch("/operador/bpm/pulso.json", { credentials: "same-origin", headers: { Accept: "application/json" } })
        .then(function (r) { if (!r.ok) throw new Error(String(r.status)); return r.json(); })
        .then(function (p) { desenharPulso(p); toast("Pulso atualizado."); })
        .catch(function () { toast("Não foi possível atualizar o Pulso agora."); })
        .then(function () { botao.disabled = false; });
    });
  }

  // ---------- catálogo: filtros combinados ----------
  function limparFiltros() {
    ["#f-dominio", "#f-camada", "#f-sinc", "#f-busca"].forEach(function (s) { var el = $(s); if (el) el.value = ""; });
    filtrarCatalogo();
  }
  function filtrarCatalogo() {
    var dom = ($("#f-dominio") || {}).value || "";
    var cam = ($("#f-camada") || {}).value || "";
    var sinc = ($("#f-sinc") || {}).value || "";
    var busca = (($("#f-busca") || {}).value || "").trim().toLowerCase();
    var visiveis = 0;
    $$("#lista-processos .card-processo").forEach(function (card) {
      var ok = (!dom || card.getAttribute("data-dominio") === dom) &&
        (!cam || card.getAttribute("data-camada") === cam) &&
        (!sinc || card.getAttribute("data-sinc").split(" ").indexOf(sinc) >= 0) &&
        (!busca || card.getAttribute("data-busca").indexOf(busca) >= 0 || card.textContent.toLowerCase().indexOf(busca) >= 0);
      card.classList.toggle("filtrado", !ok);
      if (ok) visiveis += 1;
    });
    var out = $("#f-contagem");
    if (out) out.textContent = visiveis + (visiveis === 1 ? " processo" : " processos");
  }
  function iniciarCatalogo() {
    var form = $("#filtros");
    if (!form) return;
    form.addEventListener("input", filtrarCatalogo);
    form.addEventListener("change", filtrarCatalogo);
    form.addEventListener("submit", function (ev) { ev.preventDefault(); });
  }

  // ---------- regras: tooltip e filtro pela matriz ----------
  var tip = null;
  function esconderTooltip() { if (tip) tip.hidden = true; }
  function mostrarTooltip(celula) {
    tip = tip || $("#tooltip");
    if (!tip) return;
    var id = celula.getAttribute("data-regra");
    var risco = celula.getAttribute("data-risco");
    var regra = DADOS.regras[id] || { nome: "" };
    tip.textContent = id + " · " + regra.nome + " — protege: " + (DADOS.risco_rotulo[risco] || risco);
    tip.hidden = false;
    var r = celula.getBoundingClientRect();
    var x = Math.min(window.innerWidth - 330, Math.max(8, r.left));
    tip.style.left = x + "px";
    tip.style.top = (r.bottom + 8) + "px";
    celula.setAttribute("aria-describedby", "tooltip");
  }
  function iniciarRegras() {
    var matriz = $("#matriz-regras");
    if (!matriz) return;
    ["mouseover", "focusin"].forEach(function (tipo) {
      matriz.addEventListener(tipo, function (ev) {
        var cel = ev.target.closest(".celula.ativa");
        if (cel) mostrarTooltip(cel);
      });
    });
    ["mouseout", "focusout"].forEach(function (tipo) {
      matriz.addEventListener(tipo, function (ev) { if (ev.target.closest(".celula.ativa")) esconderTooltip(); });
    });
    var info = $("#filtro-regras"), limpar = $("#limpar-regras");
    function filtrar(risco, celula) {
      $$(".celula.ativa", matriz).forEach(function (c) { c.setAttribute("aria-pressed", c === celula ? "true" : "false"); });
      var n = 0;
      $$("#lista-regras .card-regra").forEach(function (card) {
        var ok = !risco || card.getAttribute("data-riscos").split(" ").indexOf(risco) >= 0;
        card.classList.toggle("filtrado", !ok);
        if (ok) n += 1;
      });
      info.firstChild.textContent = risco ? n + " regras protegem: " + DADOS.risco_rotulo[risco] + ". " : "Mostrando todas as regras. ";
      limpar.hidden = !risco;
    }
    matriz.addEventListener("click", function (ev) {
      var cel = ev.target.closest(".celula.ativa");
      if (!cel) return;
      var ja = cel.getAttribute("aria-pressed") === "true";
      filtrar(ja ? null : cel.getAttribute("data-risco"), ja ? null : cel);
      if (!ja) toast("Filtro: " + DADOS.risco_rotulo[cel.getAttribute("data-risco")]);
    });
    limpar.addEventListener("click", function () { filtrar(null, null); });
  }

  // ---------- popovers do glossário ----------
  var termoAberto = null;
  function fecharPopover() {
    var pop = $("#popover");
    if (pop && !pop.hidden) {
      pop.hidden = true;
      if (termoAberto) { termoAberto.setAttribute("aria-expanded", "false"); termoAberto.focus(); }
      termoAberto = null;
    }
  }
  function iniciarPopovers() {
    var pop = $("#popover");
    if (!pop) return;
    var defs = {};
    (DADOS.glossario || []).forEach(function (g) { defs[g.termo] = g.definicao; });
    document.addEventListener("click", function (ev) {
      var termo = ev.target.closest(".termo");
      if (termo) {
        var nome = termo.getAttribute("data-termo");
        $("#popover-texto").textContent = nome + ": " + (defs[nome] || "veja o glossário (seção 09).");
        pop.hidden = false;
        var r = termo.getBoundingClientRect();
        pop.style.left = Math.min(window.innerWidth - 360, Math.max(8, r.left)) + "px";
        pop.style.top = (r.bottom + 8) + "px";
        termo.setAttribute("aria-expanded", "true");
        termoAberto = termo;
        $("#popover-fechar").focus();
        return;
      }
      if (!ev.target.closest("#popover")) fecharPopover();
    });
    $("#popover-fechar").addEventListener("click", fecharPopover);
    window.addEventListener("scroll", function () { if (!pop.hidden) fecharPopover(); esconderTooltip(); }, { passive: true });
  }

  // ---------- guia do CEO: rotina e quiz ----------
  function iniciarCeo() {
    var rotina = ler("rotina", {});
    $$("#rotina input[data-rotina]").forEach(function (c) {
      c.checked = !!rotina[c.getAttribute("data-rotina")];
      c.addEventListener("change", function () {
        rotina[c.getAttribute("data-rotina")] = c.checked;
        guardar("rotina", rotina);
        if (c.checked) toast("Rotina marcada.");
      });
    });
    var quiz = $("#quiz");
    if (!quiz) return;
    var placar = $("#quiz-placar");
    var historico = ler("quiz", null);
    if (historico) placar.textContent = "Última: " + historico.ultimo + "/" + historico.total + " · melhor: " + historico.melhor + "/" + historico.total;
    quiz.addEventListener("submit", function (ev) {
      ev.preventDefault();
      var certas = 0;
      (DADOS.quiz || []).forEach(function (q, i) {
        var campo = $('fieldset[data-questao="' + i + '"]', quiz);
        var marcada = $('input[name="q' + i + '"]:checked', quiz);
        var ok = !!marcada && parseInt(marcada.value, 10) === q.correta;
        if (ok) certas += 1;
        campo.classList.toggle("certa", ok);
        campo.classList.toggle("errada", !ok);
        $(".explicacao", campo).hidden = false;
      });
      var total = (DADOS.quiz || []).length;
      var melhor = Math.max(certas, historico ? historico.melhor : 0);
      historico = { ultimo: certas, melhor: melhor, total: total };
      guardar("quiz", historico);
      placar.textContent = "Você acertou " + certas + " de " + total + " · melhor: " + melhor + "/" + total;
      toast("Quiz: " + certas + "/" + total);
    });
    $("#quiz-limpar").addEventListener("click", function () {
      quiz.reset();
      $$(".questao", quiz).forEach(function (f) { f.classList.remove("certa", "errada"); $(".explicacao", f).hidden = true; });
    });
  }

  // ---------- impressão: abre tudo e devolve depois ----------
  function iniciarImpressao() {
    var fechados = [];
    window.addEventListener("beforeprint", function () {
      fechados = $$("details:not([open])");
      fechados.forEach(function (d) { d.open = true; });
      $$(".marco-detalhe[hidden]").forEach(function (m) { m.setAttribute("data-impressao", "1"); m.hidden = false; });
    });
    window.addEventListener("afterprint", function () {
      fechados.forEach(function (d) { d.open = false; });
      $$('.marco-detalhe[data-impressao="1"]').forEach(function (m) { m.hidden = true; m.removeAttribute("data-impressao"); });
    });
  }

  function iniciar() {
    var bloco = $("#atlas-dados");
    try { DADOS = bloco ? JSON.parse(bloco.getAttribute("data-json")) : {}; } catch (e) { DADOS = {}; }
    iniciarTema();
    iniciarGrupos();
    iniciarLeitura();
    iniciarAtalhos();
    iniciarNavegacao();
    iniciarGrafo();
    iniciarSimulador();
    iniciarPulso();
    iniciarCatalogo();
    iniciarRegras();
    iniciarPopovers();
    iniciarCeo();
    iniciarImpressao();
    if (window.location.hash) {
      var alvo = window.location.hash.slice(1);
      if (alvo.indexOf("proc-") === 0) abrirProcesso(alvo.slice(5));
    }
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", iniciar);
  else iniciar();
})();
