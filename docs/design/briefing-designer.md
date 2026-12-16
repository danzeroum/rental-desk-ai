# Briefing para análise de design (UX/UI) — rental-desk-ai

Você é um(a) designer de produto sênior (UX + UI). Sua tarefa é **analisar toda a interface web
deste repositório e propor opções de redesenho** mais modernas, minimalistas e fáceis de usar —
para quem usa no dia a dia (gestor e corretor da imobiliária) e para quem opera e dá suporte
(operador). **Nesta etapa você não altera código**: entrega diagnóstico e propostas.

## 1. O produto em 1 minuto

Assistente de atendimento com IA para imobiliárias (temporada, locação anual e venda). O cliente
final conversa pelo **WhatsApp ou Telegram**; o assistente busca imóveis no catálogo aprovado da
imobiliária e, quando precisa de gente, faz a **passagem ao corretor**. A interface web que você
vai analisar **não é a do cliente final** — é o painel da imobiliária e a área do operador.

Público e momentos de uso:

| Quem | Papel no sistema | Usa para | Contexto |
|---|---|---|---|
| Gestor da imobiliária | `gestor` | configurar, subir planilha, acompanhar resultados, equipe | computador, algumas vezes por semana |
| Corretor | `corretor` | ver e assumir passagens, marcar datas ocupadas | **celular**, várias vezes ao dia, com pressa |
| Operador / suporte | `operador` | saúde das imobiliárias, rastreio de conversas, demonstração ao vivo para vender | computador, entrando na conta de várias imobiliárias |
| Prospect (demonstração) | sem login | ver o produto funcionando | celular ou telão em reunião |

## 2. Como explorar o repositório (ordem recomendada)

1. `AGENTS.md` e `docs/agentes/01-mapa.md` — mapa do código e nomes que confundem.
2. `docs/agentes/MAPA-GERADO.md`, seção **Rotas HTTP** — todas as telas (GET) e ações (POST),
   com o arquivo que monta cada uma.
3. `docs/agentes/05-glossario.md` — vocabulário (passagem, modo sombra, modalidade…) e as **três
   demonstrações diferentes** (simulador do painel, Demonstração ao Vivo, kit de vendas).
4. Telas (HTML/Jinja): `app/web/templates/`
   - `base.html` (casca de todas as páginas), `panel/_layout.html` (menu do painel),
     `operator/_nav.html` (menu do operador)
   - `panel/` — painel da imobiliária (início, passagens, datas, planilha, configurações, canais…)
   - `operator/` — área do operador (saúde, rastreio, Demonstração ao Vivo, links de demo)
   - `demo/` — test-drive por link (conversa de celular e painel da Apresentação)
   - `public/`, `login.html`, `totp*.html`, `password_*.html` — acesso e páginas públicas
5. Estilo e comportamento: `app/web/static/painel.css` (todo o visual do painel, ~80 linhas),
   `app/web/static/simulador.css` + `simulador.js`, `app/web/static/demo.css` + `demo.js`.
6. O que cada tela mostra e por quê: `app/web/routes_*.py` (a função citada no mapa de rotas).
7. Regras de produto: `docs/SPEC.md` (requisitos RFxx) e, quando uma tela citar Dxxx,
   `docs/DECISIONS.md`. Roteiro de uso real, tela a tela: `docs/teste-local.md`, seção 4.

Para ver rodando: `bash scripts/teste-local.sh` (guia em `docs/teste-local.md`) cria operador,
imobiliárias de demonstração e dados fictícios.

## 3. Estado atual (o que já sabemos)

- **Menu do painel com até 13 itens soltos no topo** (Início, Passagens, Datas, Meus avisos,
  Resultados, Planilha, Calendários, Implantação, Situação, Titulares, Acessos do suporte, Canais,
  Configurações), mais Ajuda, Demonstração ao Vivo e Operador para quem é operador. Não há
  agrupamento, hierarquia nem destaque do que é urgente.
- **Configurações** concentra assunto demais numa página (assistente, horário dos corretores,
  modalidades, perfil da imobiliária, equipe, convite), e **Canais** é página separada.
- Visual "formulário de sistema": cartões brancos com borda, botões azuis, tipografia do sistema,
  pouca hierarquia, poucas visões de estado (vazio, carregando, sucesso).
- O operador alterna entre "sou suporte dentro da imobiliária X" e "área do operador" — o contexto
  atual nem sempre fica claro.
- Já existe tema claro/escuro por `prefers-color-scheme` e variáveis CSS (`--acento`, `--ok`…).

## 4. Restrições técnicas (as propostas precisam caber nelas)

- **Sem SPA e sem framework de front-end** (React/Vue/Angular): páginas renderizadas no servidor
  com Jinja2 e interações pontuais com **HTMX** (já incluído). JavaScript próprio só em arquivo
  estático, pequeno.
- **CSP rígida** (`app/web/common.py`): só CSS/JS/imagens do próprio domínio. **Sem CDN**, sem
  Google Fonts, sem script ou estilo inline. Fontes e ícones, se houver, entram como arquivo local
  (SVG inline no HTML é permitido).
- CSS sem build obrigatório (um ou poucos arquivos `.css`); dependência nova pesada precisa de
  justificativa.
- Português do Brasil em toda a interface; acessibilidade **WCAG 2.1 AA** (contraste, foco
  visível, rótulos, uso por teclado); responsivo de verdade (corretor usa no celular).
- Regras do produto que a interface não pode esconder ou contrariar: aviso "valores sujeitos à
  confirmação do corretor"; trilha de acesso do suporte visível ao gestor; confirmação explícita
  antes de apagar dados de titular; token/segredo nunca exibido depois de salvo.

## 5. O que analisar

1. **Arquitetura de informação**: agrupar o menu (ex.: Atendimento · Catálogo · Resultados ·
   Configurações), o que vira submenu, o que junta ou separa (Configurações × Canais × Implantação;
   Datas × Calendários × Planilha; Titulares × Acessos do suporte).
2. **Navegação por papel**: o que o corretor precisa ver (provavelmente só passagens e datas), o
   que é do gestor e o que é do operador; como deixar claro "em qual imobiliária estou" e "estou
   como suporte".
3. **Tela inicial**: o que é urgente (passagem esperando, datas vencidas, canal desconectado,
   planilha com erro) deve aparecer primeiro, com uma ação clara.
4. **Fluxos críticos, passo a passo** (contar cliques e decisões):
   corretor assumindo uma passagem no celular; gestor subindo e aprovando planilha; gestor ligando
   o Telegram; operador investigando "o que o assistente respondeu ao cliente X" (rastreio);
   operador fazendo a Demonstração ao Vivo numa reunião.
5. **Sistema visual**: tipografia, escala de espaçamento, cores e estados (ok, alerta, erro,
   desativado), componentes (botão, campo, cartão, tabela, selo/status, aviso, estado vazio,
   confirmação perigosa), ícones.
6. **Conteúdo**: títulos, rótulos e textos de ajuda — mais curtos e consistentes (o vocabulário
   oficial está no glossário).
7. **Acessibilidade e celular**: problemas concretos por tela.

## 6. O que entregar

1. **Diagnóstico por tela** — tabela: tela (rota e template) · para quem · problema · gravidade
   (alta/média/baixa) · sugestão.
2. **Três direções de design**, cada uma com nome, princípio, menu proposto (árvore), como fica a
   tela inicial e uma tela de formulário, prós e contras. Exemplo de eixo:
   - A. *Evolução enxuta* — mesmo layout, menu agrupado, sistema visual novo; menor esforço.
   - B. *Barra lateral por áreas* — navegação lateral com seções e indicadores (ex.: número de
     passagens abertas), topo só com imobiliária atual e conta.
   - C. *Orientado a tarefas* — início como "caixa de entrada" do que precisa de ação, demais
     telas como destinos secundários.
3. **Recomendação** de uma direção, com justificativa.
4. **Sistema de design proposto** para a direção recomendada: tokens (cores claro/escuro com
   contraste conferido, tipografia, espaçamentos, raios, sombras) **no formato de variáveis CSS**,
   compatível com `app/web/static/painel.css`, e a lista de componentes com estados.
5. **Mapa de impacto no código**: para cada mudança, quais arquivos de `app/web/templates/` e
   `app/web/static/` mudam, e se exige mudança em `app/web/routes_*.py` (rota nova, dado novo na
   tela). Separe o que é **só visual** do que **muda comportamento**.
6. **Plano em fases** pequenas e independentes (cada uma entregável e testável sozinha), começando
   pelo maior ganho com menor risco.
7. Wireframes ou mockups das telas-chave (início do gestor, passagens no celular, configurações,
   canais, área do operador, Demonstração ao Vivo), em imagem ou HTML estático.

## 7. Fora do escopo desta etapa

Mudar regras de negócio, textos que o assistente envia ao cliente pelo WhatsApp/Telegram
(`app/domain/render.py`), fluxo de login/segurança (TOTP, CSRF) ou estrutura do banco. Se uma
proposta depender disso, sinalize como "exige decisão de produto".
