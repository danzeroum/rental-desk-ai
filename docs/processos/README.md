# Processos do atendimento (BPMN)

Mapa do atendimento de ponta a ponta, da primeira mensagem do hóspede ao desfecho da conversa,
inclusive a conversa esquecida (o hóspede teve a resposta e não escreveu mais).

- **`ANALISE.md`**: análise do processo (participantes, eventos de início, desfechos D1 a D10,
  subprocessos com entradas e saídas, diferenças por canal e pontos de atenção). Leia primeiro.
- **`bpmn/`**: os modelos em BPMN 2.0 (XML com diagrama), um arquivo por processo.
- **`imagens/`**: a imagem de cada modelo, com o mesmo nome.
- **`fonte/`**: o gerador. Os modelos são escritos em `fonte/modelos.mjs` e o XML é gerado; não
  edite o `.bpmn` à mão, senão a próxima geração apaga a mudança.

| Modelo | O que mostra |
|---|---|
| 00 · Atendimento de ponta a ponta | Hóspede, Assistente Certo e imobiliária; os subprocessos 1 a 8 recolhidos; desfechos |
| 01 · Recepção da mensagem | Webhook: assinatura, tipo de evento, eco do app, gravação idempotente, anti-abuso, debounce |
| 02 · Portões de atendimento | Reserva do lote, PARAR/VOLTAR, comandos da equipe, portões que calam o assistente, áudio |
| 03 · Motor de resposta | Atalhos sem IA, extração, decisão, busca e cards, frases da IA e validador, contingência |
| 04 · Envio e trilha | Resposta substituída, modo sombra, envio, `audit_log`, estado, abertura da passagem |
| 05 · Passagem e escalonamento | Horário dos corretores, aviso, rodízio de 10 min, alerta de 15 min, aviso de 60 min |
| 06 · Visita | Horários livres, escolha, pré-agendamento, confirmação ou recusa, nova oferta, vencimento |
| 07 · Atendimento humano e desfecho | Silêncio do assistente, devolução, fim do prazo, desfecho fechou/perdeu/pendente |
| 08 · Conversa parada e retenção | Janela de 24 h, volta do hóspede, retenção de 180 dias, exclusão a pedido do titular |

## Como ler

- Entradas e saídas de cada atividade estão nas propriedades do elemento (`entradas`, `saidas` e,
  quando há, `regra`, com o RF ou a decisão de origem) e, quando são dados guardados, em objetos e
  depósitos de dados ligados por associação.
- Os desfechos (D1 a D10) usam os códigos da seção 4 de `ANALISE.md`.
- O WhatsApp (Meta) não tem pool própria: as mensagens entre hóspede, assistente e equipe passam
  por ele, e isso aparece nos rótulos dos fluxos de mensagem.
- Prazos que vêm de configuração (abertura do plantão, validade do pré-agendamento) ficam como
  temporizador sem expressão fixa; os fixos têm expressão ISO 8601 (`PT24H`, `R/PT60S`, `P180D`).

## Abrir e editar no bpmnPlay

Os arquivos de `bpmn/` abrem no editor do bpmnPlay (rota `/editor`, importar XML) e em qualquer
editor BPMN 2.0. Mudanças feitas no editor precisam voltar para `fonte/modelos.mjs`, que é a fonte.

## Regenerar

O gerador usa a biblioteca `danzeroum/bpmn` (pacotes `@buildtovalue/*`) já compilada:

```bash
git clone https://github.com/danzeroum/bpmn /caminho/bpmn
cd /caminho/bpmn && pnpm install && pnpm -r build
cd /caminho/rental-desk-ai && BPMN_LIB=/caminho/bpmn node docs/processos/fonte/gerar.mjs
```

Para cada modelo, o gerador monta o diagrama, exporta o XML, relê o XML (ida e volta) e roda a
validação da biblioteca, o lint de etiqueta e a análise de soundness. Sai com erro se algum
modelo tiver erro ou se a releitura perder elementos.

As imagens saem de uma página do bpmnPlay que desenha cada arquivo com o `ViewerCanvas` da
biblioteca, fotografada com o Playwright (`fonte/imagens/`): copie `render.html` para a raiz do
bpmnPlay e `render-main.tsx` para `src/`, ponha os `.bpmn` em `public/processos/`, suba o
`pnpm dev` e rode `BPMN_DIR=docs/processos/bpmn OUT=docs/processos/imagens DSF=2 node
docs/processos/fonte/imagens/fotografar.cjs`. Os rótulos de eventos, gateways, dados e anotações são
desenhados por essa página com quebra mais larga, porque o visualizador corta o rótulo na largura
do símbolo (36 px num evento).

## Página pública /fluxo (D094)

A página `assistentecerto.com/fluxo` (`app/web/templates/public/fluxo.html`) explica os nove
modelos para quem nunca viu BPMN e mostra os desenhos originais em tela grande. Ela usa os arquivos
de `app/web/static/fluxo/`: o `.bpmn`, o SVG de cada modelo e `diagramas.json` (o `viewBox` de
cada SVG e a caixa de cada elemento, lida do diagrama), com que o visor leva o desenho até o passo
clicado. Depois de regenerar os modelos, com o bpmnPlay no ar como acima:

```bash
BPMN_DIR=docs/processos/bpmn OUT=/tmp/svgs node docs/processos/fonte/imagens/exportar-svg.cjs
SVG_DIR=/tmp/svgs node docs/processos/fonte/pagina.mjs
```

O `exportar-svg.cjs` grava o SVG desenhado pelo `ViewerCanvas` como arquivo autossuficiente (cores
e fontes fixadas, sem `var()`, `style` nem classes), porque a CSP do site não aceita estilo
embutido. Os passos da página citam elementos pelo `id` do modelo (`data-nos`); se um `id` mudar em
`modelos.mjs`, `tests/integration/test_fluxo.py` aponta o passo que ficou sem elemento.

## Avisos conhecidos do gerador

- `START_EVENT_INCOMING` em evento de início de mensagem: a biblioteca conta o fluxo de mensagem
  que chega de outra pool como entrada proibida, mas o BPMN 2.0 permite. O gerador rebaixa para
  informação só quando todas as entradas são fluxos de mensagem.
- `SND_UNMATCHED_SPLIT`: decisões cujos caminhos terminam em fins diferentes, sem junção. É o
  desenho pretendido.
