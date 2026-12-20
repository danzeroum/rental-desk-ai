# Processos do Assistente Certo (BPMN e DMN, em níveis)

Mapa do serviço de cima para baixo, da cadeia de valor até a regra exata, inclusive a conversa
esquecida (o hóspede teve a resposta e não escreveu mais). A arquitetura em níveis é a D095.

- **`CATALOGO.md`**: a árvore de processos, a matriz de interfaces (gatilho, entradas, saídas e
  quem executa) e as tabelas de decisão. Gerado; comece por ele.
- **`ANALISE.md`**: análise do processo de atendimento (participantes, eventos de início, desfechos
  D1 a D10, subprocessos com entradas e saídas, diferenças por canal e pontos de atenção).
- **Uma pasta por bloco da cadeia de valor**, com os `.bpmn`, os `.dmn` e a imagem (`.png`) de cada
  desenho ao lado do arquivo:
  - `00-cadeia-de-valor/`: AC-00 (nível 0).
  - `02-atender-o-hospede/`: AC-02 (nível 1), AC-02.1 a AC-02.8 (nível 2), AC-02.3.1 e as tabelas
    DMN-02.2, DMN-02.3 e DMN-02.5 (nível 3).
  - `04-proteger-os-dados/`: AC-04 (nível 1), AC-04.1 e AC-04.2 (nível 2) e a tabela DMN-04.1.
  - AC-01 (implantar a imobiliária) e AC-03 (medir os resultados) aparecem na cadeia de valor, mas
    ainda não têm desenho próprio; quando tiverem, ganham as pastas `01-…` e `03-…`.
- **`fonte/`**: o gerador. Não edite `.bpmn`, `.dmn` nem `CATALOGO.md` à mão: a próxima geração
  apaga a mudança.

## Camada de negócio: P-xx, L0/L1/L2 (D128)

Por cima dos modelos técnicos `AC-xx`, a visão do negócio inteiro em Markdown, uma página por peça:

- **`L0-CADEIA-DE-VALOR-CEO.md`**: ecossistema → comercial (`P-10..P-13`) → produção do serviço
  (`P-01..P-08`) → estratégico (`P-20..P-23`), tabela mestre e quadro do CEO.
- **`L1/`**: uma ficha por processo (os grupos P-10..P-13 e P-20..P-23 numa ficha cada), sempre com
  os 7 blocos: cabeçalho com **Status real**, atores, fluxo Mermaid (`[Humana]`,
  `[Automática Síncrona]`, `[Automática Assíncrona]`, `[Regra DMN]`), orquestração, regras, KPIs e
  **exceções e rastreabilidade** (caminhos reais do repositório).
- **`L2/`**: `DMN-01..DMN-06`, meia página cada, com hit policy, entradas, saídas, tabela e
  rastreabilidade. Sem ponto = regra de negócio; com ponto (`DMN-02.3`) = tabela gerada do `AC-xx`.
- **`ECOSSISTEMA-E-JORNADAS.md`**, **`PAINEL-BPM-OPERACIONAL.md`** e **`PROCESS-MINING-READINESS.md`**.

**Status:** `em_producao` · `planejado_ciclo_2` · `backlog` · `congelado` · `operacao_ceo`. Nunca
`em_producao` para o que não está na `main`.

**4 regras de ouro:** (1) L1 em até 1 página; (2) L2 em até meia página; (3) toda ficha aponta para
código e teste reais, ou marca a linha com `[Alvo Ciclo 2]`, `[Backlog]`, `[Alvo futuro]` ou
`[Congelado]`; (4) todo processo operacional tem ao menos 1 KPI ligado ao painel.

**Validar:** `uv run pytest tests/unit/test_processos_bpm.py`. O teste também valida todos os
`.bpmn`/`.dmn` daqui e confere que a cópia da página `/fluxo` é idêntica. Renomeou ou apagou um
arquivo citado numa ficha? Atualize a ficha no mesmo commit. Entregou algo do Ciclo 2? Troque o
status e o `[Alvo Ciclo 2]` pelo caminho real.

## Os níveis

| Nível | Nome | Pergunta | Regra de desenho |
|---|---|---|---|
| 0 | Cadeia de valor | Quais são os grandes blocos do serviço? | Só blocos, sem decisão nem tarefa |
| 1 | Ponta a ponta | Como os blocos e os participantes se conectam? | Pools e mensagens; etapas como caixas [+] |
| 2 | Subprocesso | Como cada etapa funciona, com decisões e exceções? | Gateways, eventos, finais; regras em tarefa de regra |
| 3 | Instrução ou regra | Qual é o passo a passo ou a regra exata? | Instrução de trabalho em BPMN ou tabela DMN |

- **Código**: `AC-<bloco>[.<subprocesso>[.<instrução>]]`, como `AC-02.3.1`; tabelas de decisão:
  `DMN-<processo que usa>`, como `DMN-02.3`. O código vai no `id` do processo, no começo do nome do
  arquivo e no rótulo da caixa que o chama.
- **Navegação entre níveis**: a caixa com [+] é uma *call activity* com `calledElement` igual ao
  código do processo de baixo. A tarefa de regra (*business rule task*) tem a propriedade
  `decisionRef` com o código da tabela DMN.
- **Fluxo separado da regra**: o desenho diz quando decidir; a tabela diz o que decidir. Cada tabela
  resume o código indicado em `fonte`; a fonte da verdade continua sendo o código.

## Como ler

- Entradas e saídas de cada atividade estão nas propriedades do elemento (`entradas`, `saidas` e,
  quando há, `regra`, com o RF ou a decisão de origem) e, quando são dados guardados, em objetos e
  depósitos de dados ligados por associação.
- Os desfechos (D1 a D10) usam os códigos da seção 4 de `ANALISE.md`.
- O WhatsApp (Meta) não tem pool própria: as mensagens entre hóspede, assistente e equipe passam
  por ele, e isso aparece nos rótulos dos fluxos de mensagem.
- Prazos que vêm de configuração (abertura do plantão, validade do pré-agendamento) ficam como
  temporizador sem expressão fixa; os fixos têm expressão ISO 8601 (`PT24H`, `R/PT60S`, `P180D`).
- Nas tabelas DMN, as células estão em FEEL: `-` vale qualquer valor. Política `F`: vale a primeira
  regra que casar; `R`: valem todas as que casarem, na ordem.

## Onde está cada coisa em `fonte/`

| Arquivo | O que tem |
|---|---|
| `catalogo.mjs` | Níveis, pastas e o catálogo: código, nível, tipo, pai, arquivo e a matriz de interfaces |
| `modelos.mjs` | Os desenhos do atendimento: AC-02 e AC-02.1 a AC-02.8 |
| `arquitetura.mjs` | AC-00, AC-04, AC-04.1, AC-04.2 e AC-02.3.1 |
| `decisoes.mjs` | As tabelas DMN (entradas, saídas, política e regras em FEEL) |
| `layout.mjs` | Montagem do diagrama em grade (raias, colunas, rotas) e os atalhos `chama` e `regra` |
| `gerar.mjs` | Gera os arquivos, confere tudo e escreve `CATALOGO.md` |
| `pagina.mjs` | Leva os arquivos para a página `/fluxo` |
| `imagens/` | Página de desenho do bpmnPlay e os scripts de PNG e SVG |

Um processo novo entra no catálogo (`catalogo.mjs`), ganha o desenho (`modelos.mjs` ou
`arquitetura.mjs`, na chave do seu código) e é chamado pelo pai por uma caixa `chama('<código>')`
ou, se for tabela, por uma tarefa `regra('<código>')`.

## Abrir e editar no bpmnPlay

Os `.bpmn` abrem no editor do bpmnPlay (rota `/editor`, importar XML) e em qualquer editor BPMN
2.0; os `.dmn`, em editores DMN 1.3. Mudanças feitas no editor precisam voltar para `fonte/`.

## Regenerar

O gerador usa a biblioteca `danzeroum/bpmn` (pacotes `@buildtovalue/*`) já compilada:

```bash
git clone https://github.com/danzeroum/bpmn /caminho/bpmn
cd /caminho/bpmn && pnpm install && pnpm -r build
cd /caminho/rental-desk-ai && BPMN_LIB=/caminho/bpmn node docs/processos/fonte/gerar.mjs
```

O gerador:

1. Para cada `.bpmn` do catálogo, monta o diagrama, exporta o XML, relê o XML (ida e volta) e roda
   a validação da biblioteca, o lint de etiqueta e a análise de soundness.
2. Para cada `.dmn`, monta a decisão com a tabela, os dados de entrada e os requisitos de
   informação, valida as células (`validateDecisionTable`) e relê o XML.
3. Confere a navegação: toda caixa [+] chama um código do catálogo, toda tarefa de regra aponta para
   uma tabela e todo processo com pai é alcançado pelo desenho do pai.
4. Escreve `CATALOGO.md`.

Sai com erro se algo falhar.

As imagens saem de uma página do bpmnPlay que desenha cada arquivo com o `ViewerCanvas` da
biblioteca, fotografada com o Playwright (`fonte/imagens/`): copie `render.html` para a raiz do
bpmnPlay e `render-main.tsx` para `src/`, copie todos os `.bpmn` (de todas as pastas) para
`public/processos/`, suba o `pnpm dev` e rode
`BPMN_DIR=docs/processos DSF=2 PLAY_URL=http://localhost:5173 node docs/processos/fonte/imagens/fotografar.cjs`:
o PNG sai ao lado de cada `.bpmn`. Os rótulos de eventos, gateways, dados e anotações são
desenhados por essa página com quebra mais larga, porque o visualizador corta o rótulo na largura
do símbolo (36 px num evento).

## Página pública /fluxo (D094, D095)

A página `assistentecerto.com/fluxo` (`app/web/templates/public/fluxo.html`) explica os níveis e
os desenhos para quem nunca viu BPMN, mostra os desenhos originais em tela grande e as tabelas DMN.
Ela usa os arquivos de `app/web/static/fluxo/`: o `.bpmn`, o `.dmn` e o SVG de cada processo,
`diagramas.json` (o `viewBox` de cada SVG e a caixa de cada elemento, com que o visor leva o desenho
até o passo clicado) e `arquitetura.json` (níveis, catálogo e tabelas, lido pela rota). Depois de
regenerar, com o bpmnPlay no ar como acima:

```bash
BPMN_DIR=docs/processos OUT=/tmp/svgs node docs/processos/fonte/imagens/exportar-svg.cjs
SVG_DIR=/tmp/svgs node docs/processos/fonte/pagina.mjs
```

O `exportar-svg.cjs` grava o SVG desenhado pelo `ViewerCanvas` como arquivo autossuficiente (cores
e fontes fixadas, sem `var()`, `style` nem classes), porque a CSP do site não aceita estilo
embutido. Os passos da página citam elementos pelo `id` do modelo (`data-nos`); se um `id` mudar,
`tests/integration/test_fluxo.py` aponta o passo que ficou sem elemento.

## Avisos conhecidos do gerador

- `START_EVENT_INCOMING` em evento de início de mensagem: a biblioteca conta o fluxo de mensagem
  que chega de outra pool como entrada proibida, mas o BPMN 2.0 permite. O gerador rebaixa para
  informação só quando todas as entradas são fluxos de mensagem.
- `SND_UNMATCHED_SPLIT`: decisões cujos caminhos terminam em fins diferentes, sem junção. É o
  desenho pretendido.
