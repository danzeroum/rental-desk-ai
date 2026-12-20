# Sistema visual da vitrine (`marketing/site/`)

Vale para `index.html`, `seguranca.html` e o `og-card-v3.png`. O conteúdo continua preso a
[`CAPACIDADES.md`](CAPACIDADES.md): este arquivo diz **como** a página se apresenta, nunca **o que** ela
promete.

## Princípios

1. **Papel, tinta e um acento.** Fundo de papel quente, texto em tinta navy, um único navy para ação e
   um terracota usado como carimbo pontual. Nada de degradê, sombra grossa ou cor chapada grande.
2. **Hierarquia por linha e espaço.** Linha seca de 1 px em `--rule`, respiro generoso e alternância
   `--paper` / `--paper-alt`. Cards iguais com ícone em bolinha estão fora.
3. **Assinatura arquitetônica discreta.** Numeração editorial em monospace (`01 ·`, `02 ·`) e o `+`
   nos cantos de fichas e molduras. Uma vez por bloco, no máximo.
4. **Zero dependência em runtime.** Fontes `.woff2` locais, nenhum `<link>`/`@import` externo, nenhum
   script de terceiro. A auditoria (`scripts/auditar_landing.mjs`) falha se a página pedir qualquer
   host fora de `127.0.0.1`.
5. **Zero imagem "plástico".** Sem foto de banco de imagem e sem retrato ou cenário gerado por IA. Só
   telas reais do produto (`assets/demo-AAAA-MM/`), SVG simples e o `og-card-v3.png` renderizado do HTML.

## Paleta (tokens em `styles.css`, `:root`)

Desde a D133, a vitrine usa a paleta Farol do produto (`app/web/static/painel.css`): os mesmos
valores de fundo, tinta, navy e terracota. Os nomes dos tokens da vitrine não mudaram. A mesma troca
vale para a Tela-Ponte e os impressos (`app/web/static/divulgacao/`).

| Token | Valor | Uso | Contraste medido |
|---|---|---|---|
| `--paper` | `#F6F4EF` | fundo principal (creme Farol) | — |
| `--paper-alt` | `#EEEBE4` | seções alternadas, bloco de autoria | — |
| `--ink` | `#161D2B` | texto principal | 15,35:1 em `--paper` · 14,17:1 em `--paper-alt` |
| `--muted` | `#545B68` | texto de apoio, legendas, metadados | 6,22:1 · 5,74:1 (meta: ≥ 5,0:1) |
| `--rule` | `#DEDAD1` | linhas e bordas de 1 px (decorativas) | 1,27:1 (não carrega informação sozinha) |
| `--accent` | `#22304A` | botão primário, links, numeração (navy Farol) | 12,02:1 em `--paper`; texto `--paper` sobre ele 12,02:1 |
| `--accent-hover` | `#131B2C` | hover do botão primário | 15,65:1 com texto `--paper` |
| `--stamp` | `#B3470F` | carimbo ("Exemplo real", "Simulação"), um por seção | 4,99:1 · 4,61:1 |

Terracota: `#B3470F` é a versão de texto (carimbo, botão com texto branco: 5,49:1). A cor de marca
`#BD4E1C` fica só no símbolo, decorativa. Uma vez por bloco, no destaque principal.

Regras de contraste: texto normal ≥ 4,5:1, texto grande (≥ 24 px, ou ≥ 18,66 px em negrito) ≥ 3:1,
medidos pela auditoria em 1280×800, 320×568 e 390×844. `--rule` nunca é a única pista de um estado.

## Tipografia

| Papel | Família (`assets/fonts/`) | Pesos | Pilha de reserva |
|---|---|---|---|
| Títulos, perguntas do FAQ, citação | Newsreader (`--serif`) | 400, 400 itálico, 600 | Georgia, Iowan Old Style, serif |
| Corpo, botões, navegação | DM Sans (`--sans`) | 400, 500, 600 | system-ui |
| Códigos (`MA-101`), horários, ficha técnica, registro de auditoria | IBM Plex Mono (`--mono`) | 400, 500 | ui-monospace |

- Subconjunto `latin` (cobre á é í ó ú â ê ô ã õ ç, travessão, aspas e "·"); `font-display: swap`.
- Escala: corpo 1,0625 rem (17 px) / altura de linha 1,6 · `h1` `clamp(2.1rem, 5vw, 3.6rem)` ·
  `h2` `clamp(1.6rem, 3.2vw, 2.4rem)` · `h3` 1,25 rem · metadado mono 0,8125 rem em caixa alta com
  espaçamento 0,06 em.
- Linha de texto com no máximo ~68 caracteres (`max-width: 38rem` nos parágrafos longos).
- Para trocar versões: edite `scripts/baixar_fontes_landing.sh` (versão + `integrity` do registro npm) e
  rode `bash scripts/baixar_fontes_landing.sh`.

## Superfícies

- Cantos de 2 a 6 px (`--raio: 4px`). Botão primário: fundo `--accent`, texto `--paper`, 48 px de
  altura mínima. Secundário: só contorno de 1 px em `--ink`.
- Molduras de mídia: borda 1 px `--rule` sobre `--paper`, sem sombra.
- Foco por teclado: contorno de 3 px `--accent` com afastamento de 3 px em todo link, botão, aba e
  `summary`.
- Impressão (`@media print`): preto e cinza sobre branco, faixa fina navy no topo, sem fundos de
  cor, sem menu nem botões; links mostram o destino só quando é documento (PDF).

## Voz

"Mesa de café": frase curta, concreta, do jeito que o dono da imobiliária fala ("respondendo às 23h de
domingo", "seu corretor recebe a ficha pronta"). Sem jargão de SaaS ("solução", "plataforma
robusta", "potencialize"), sem superlativo, sem garantia absoluta, sem estatística de terceiro sem
fonte primária. Lista do que é proibido: `CAPACIDADES.md`, "Termos proibidos".

### Léxico de balcão (contrato editorial)

Vale para texto visível, títulos, legendas, `aria-label`, `alt`, `description` e `og:description` de
`index.html` e `seguranca.html`, e para o `og-card`. O portão é o `grep` do README (zero ocorrência
do lado esquerdo em `site/*.html`).

| Em vez de (jargão de TI/SaaS) | Escreva (balcão de imobiliária) |
|---|---|
| qualificação de leads, qualificar leads | triagem de interessados, fazer a triagem |
| guardrails, motor determinístico | regras travadas na ficha aprovada |
| handoff, transferência para humano | passagem pronta para o corretor de plantão |
| dashboard, métricas | acompanhamento do plantão |
| base de conhecimento, ingestão | carteira de imóveis, carga pelo XML dos portais |
| compliance, privacy by design | proteção dos dados e relatório LGPD |
| robô, agente inteligente, chatbot (posicionamento) | atendimento automático da imobiliária |

Exceções conscientes: a citação do fundador fica literal ("passa para um humano"), porque é a fala
assinada do fundador ("lead" virou "interessado" a pedido); e o FAQ só muda junto com o `FAQPage` do JSON-LD, palavra por palavra
(`tests/unit/test_landing_seo.py`). Os códigos crus do livro de decisões (`handoff`, `quote`…)
ficam em `simulacao.json`; na página, o registro sai com rótulos de balcão do gerador.

## Temperamento de cada página

- **`index.html` · Editorial Arquitetônico + autoria.** Hero assimétrico (título serifado à esquerda,
  explicação e CTA à direita), micro-simulação com respostas reais do sistema, blocos numerados
  `01 · 02 · 03` com título à esquerda e texto à direita, prints reais em moldura fina, nota do
  fundador em primeira pessoa e FAQ em estilo livro.
- **`seguranca.html` · Ficha Técnica / Planta Baixa.** Cabeçalho de ficha em monospace com `+` nos
  cantos, blocos `01`–`04` separados por divisórias finas, tabela de retenção sem bordas pesadas e o
  dossiê apresentado como documento anexado com carimbo `--stamp`.

## Micro-simulação (`index.html`, `simulador.js`)

- Rótulo fixo no topo: "Simulação com respostas reais do sistema — catálogo fictício (Imobiliária
  Maré Alta)".
- As respostas são **capturadas do motor real** (`scripts/gerar_simulacao_vitrine.py`, FakeLLM, catálogo
  Maré Alta) e gravadas em `marketing/site/simulacao.json`. Não edite as respostas à mão: rode o
  gerador de novo.
- Abas acessíveis (`role="tablist"`, `aria-selected`, setas do teclado); sem JavaScript, os três
  cenários aparecem um abaixo do outro.
- À esquerda, a **ficha do imóvel** `REF. MA-101` montada do catálogo fictício (valor da diária e
  condição, tipologia, bairro e região, comodidades cadastradas; nunca rua, número nem CEP). À
  direita, o balão "Atendimento automático · Imobiliária Maré Alta". O campo da ficha que sustentou
  a resposta ganha filete `--stamp` e a marca "Sustentou a resposta"; o balão é o texto literal do
  motor e a linha "Campo da ficha" diz de onde ele saiu.
- Abas, CTAs e botões com área de toque de pelo menos 44×44 px (conferido pelo auditor).

## Foto do fundador (drop-in)

O bloco de autoria está acabado **sem foto**: nada de caixa cinza nem imagem gerada por IA. Quando houver
uma foto natural:

1. Recorte em 4:5 (por exemplo 800×1000), exporte em WebP com até 300 KB e salve como
   `marketing/site/assets/fundador.webp`.
2. Em `index.html`, no bloco `<section id="autoria">`, acrescente a classe `com-foto` à
   `<div class="autoria">` e descomente o `<figure class="autoria-foto">` que já está lá (com `alt`
   descrevendo a pessoa e o lugar).
3. O CSS pronto (`.autoria.com-foto`, `.autoria-foto`) põe a foto à esquerda no desktop e acima do
   texto no celular, com moldura de 1 px `--rule`. Rode `node scripts/auditar_landing.mjs`.

## Símbolo

O símbolo é o A-Z (D133), lido em Z do código ao corretor. `assets/logo-simbolo-v3.svg` é a versão
completa, para 32 px ou mais; `assets/favicon-v3.svg` é a versão desenhada na grade de pixels para
16 e 32 px. Os arquivos `-v2` e sem sufixo continuam no repositório pelo cache e pelo one-pager.

## `og-card-v3.png`

Gerado por `make marketing-og` (`scripts/gerar_og_card.mjs`): HTML local com as mesmas fontes e
tokens, exportado em 1200×630 (≤ 150 KB). Conferir sempre a miniatura de ~320 px (largura da prévia
no WhatsApp). Trocou a arte? Troque também o nome do arquivo (cache `immutable` de 30 dias em
`/assets/*`).
