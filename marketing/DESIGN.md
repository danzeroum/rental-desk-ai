# Sistema visual da vitrine (`marketing/site/`)

Vale para as páginas geradas por `make site` (`index.html`, `exemplo.html`, `guia.html`,
`dados-do-site.html`, `seguranca.html`; D140) e o `og-card-v4.jpg`. O HTML sai dos templates de
`marketing/content/templates/` e dos JSON de `marketing/content/`: mude lá, nunca no HTML gerado.
O conteúdo continua preso a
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
| `--paper-alt` | `#EEEBE4` | seções alternadas | — |
| `--ink` | `#161D2B` | texto principal | 15,35:1 em `--paper` · 14,17:1 em `--paper-alt` |
| `--muted` | `#545B68` | texto de apoio, legendas, metadados | 6,22:1 · 5,74:1 (meta: ≥ 5,0:1) |
| `--rule` | `#DEDAD1` | linhas e bordas de 1 px (decorativas) | 1,27:1 (não carrega informação sozinha) |
| `--accent` | `#22304A` | botão primário, links, numeração (navy Farol) | 12,02:1 em `--paper`; texto `--paper` sobre ele 12,02:1 |
| `--accent-hover` | `#131B2C` | hover do botão primário | 15,65:1 com texto `--paper` |
| `--stamp` | `#B3470F` | carimbo ("Exemplo ilustrativo", "Simulação"), um por seção | 4,99:1 · 4,61:1 |
| `--ok` | `#2C6A4A` | selo "Funciona hoje" e "Agenda conferida" (mesmo verde do produto, D096) | 5,85:1 em `--paper` · 5,40:1 em `--paper-alt` |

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
todas as páginas geradas, e para o `og-card`. Além do léxico abaixo, o texto visível nunca traz
código interno (`Dxxx`, `PR-C2`, `DMN-07`, nomes de modo ou de chave): o portão é
`tests/unit/test_site_gerado.py`. O portão é o `grep` do README (zero ocorrência
do lado esquerdo em `site/*.html`).

| Em vez de (jargão de TI/SaaS) | Escreva (balcão de imobiliária) |
|---|---|
| qualificação de leads, qualificar leads | triagem de interessados, fazer a triagem |
| guardrails, motor determinístico | regras travadas na ficha aprovada |
| handoff, transferência para humano | passagem pronta para o corretor de plantão |
| dashboard, métricas | acompanhamento do plantão |
| base de conhecimento, ingestão | carteira de imóveis, carga pelo XML dos portais |
| compliance, privacy by design | proteção dos dados e relatório LGPD |
| robô, agente inteligente, chatbot (posicionamento) | atendimento automático da imobiliária (exceção: o comparativo genérico "Chatbot comum × Assistente Certo", sem nome de concorrente) |

Exceções conscientes: o FAQ visível e o `FAQPage` do JSON-LD saem da mesma lista
(`marketing/content/comercial.json`, `faq`), então mudam juntos, palavra por palavra
(`tests/unit/test_landing_seo.py`). Os códigos crus do livro de decisões (`handoff`, `quote`…)
ficam em `simulacao.json`; na página, o registro sai com rótulos de balcão do gerador.

## Temperamento de cada página (D140)

- **`index.html` · 7 blocos lineares.** Hero com promessa e mockup leve (ficha + cartão de resumo),
  "Como funciona" em 3 passos, "Para quem é" em 3 abas (imobiliária, pousada, passeios),
  "Confiança prática" com 4 pilares, comparativo genérico e `<details>` "Para TI / DPO", resumo
  semanal como **Exemplo ilustrativo**, planos, FAQ, pedido de piloto e rodapé. Cabeçalho com 4
  links: Como funciona · Para quem é · Planos · Ver demonstração.
- **`exemplo.html` · ficha do parceiro.** Faixa navy "Demonstração · Exemplo ilustrativo", a marca
  fictícia (Imobiliária Maré Alta) em destaque, galeria de 3 desenhos SVG (`aspect-ratio` 3:2,
  espelhando a `.tp-foto` da Tela-Ponte), dados e regras, agenda que alterna "Agenda conferida nas
  últimas 24 h" × "Sob consulta — confirmar com a equipe", perguntas prontas, prévia do resumo
  consolidado, micro-teste do motor real e o vídeo. `noindex` fixo.
- **`guia.html` · leitura no celular e impressão.** Escada de maturidade em 3 degraus, 3 lições com
  passos e mensagem pronta com botão de copiar; `@media print` sem navegação, botões e rodapé.
- **`dados-do-site.html`** e **`seguranca.html` · ficha técnica.** Listas secas com régua fina;
  a segurança mantém a folha com `+` nos cantos e o dossiê como anexo carimbado.

## Selos de maturidade (D140)

Toda promessa que não é "Disponível agora" em `CAPACIDADES.md` sai com selo em monospace:
**Funciona hoje** (contorno `--ok`), **Em implantação controlada** (contorno `--accent`) e
**Disponível na próxima versão** (contorno tracejado `--muted`). O selo nunca é a única pista: o
texto ao lado diz o mesmo. Macro `selo()` em `marketing/content/templates/_macros.html.j2`.

## Micro-simulação (`exemplo.html`, `config.js`)

- Rótulo fixo no topo: "Simulação com respostas reais do sistema — catálogo fictício (Imobiliária
  Maré Alta)".
- As respostas são **capturadas do motor real** (`scripts/gerar_simulacao_vitrine.py`, FakeLLM,
  catálogo Maré Alta) e gravadas em `marketing/site/simulacao.json` e no bloco de `exemplo.html`.
  Não edite à mão: rode `make marketing-simulacao` e depois `make site`.
- Abas acessíveis (`role="tablist"`, `aria-selected`, setas do teclado) pelo mesmo código das abas
  "Para quem é" (`config.js`, `iniciarAbas`); sem JavaScript, os painéis aparecem empilhados.
- Abas, CTAs e botões com área de toque de pelo menos 44×44 px (conferido pelo auditor).

## Símbolo

O símbolo é o A-Z (D133), lido em Z do código ao corretor. `assets/logo-simbolo-v3.svg` é a versão
completa, para 32 px ou mais; `assets/favicon-v3.svg` é a versão desenhada na grade de pixels para
16 e 32 px. Os arquivos `-v2` e sem sufixo continuam no repositório pelo cache e pelo one-pager.

## `og-card-v4.jpg`

Gerado por `make marketing-og` (`scripts/gerar_og_card.mjs`): HTML local com as mesmas fontes e
tokens, exportado em JPEG 1200×630 (< 300 KB, sem EXIF). Conferir sempre a miniatura de ~320 px
(largura da prévia no WhatsApp). Trocou a arte? Troque também o nome do arquivo (cache `immutable`
de 30 dias em `/assets/*`). O `og-card-v3.png` fica no repositório para links antigos.
