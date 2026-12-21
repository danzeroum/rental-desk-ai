# Kit Comercial do Assistente Certo

Material de venda estático, isolado do produto: nada aqui é importado pelo app. Os testes de
unidade só leem os arquivos estáticos (JSON-LD, sitemap) e rodam `scripts/publicar_landing.sh`. Toda frase pública tem lastro em [`CAPACIDADES.md`](CAPACIDADES.md).

| Arquivo | Para quê |
|---|---|
| `CAPACIDADES.md` | Matriz `Promessa → Fonte no código/SPEC` e termos proibidos. Comece por aqui antes de mudar qualquer texto. |
| `content/comercial.json`, `content/guia.json` | Fonte única da vitrine (D140): preço exibido, CNPJ, FAQ, exemplo do resumo semanal, lições do guia. Nomes de plano, condição de fundador e termos proibidos vêm de `app/domain/comercial/catalogo_comercial.yaml`. |
| `content/templates/*.html.j2` | Marcação das páginas (Jinja2). **Mude aqui e rode `make site`**; nunca edite o HTML gerado. |
| `site/index.html`, `site/exemplo.html`, `site/guia.html`, `site/dados-do-site.html`, `site/seguranca.html`, `site/sitemap.xml` | **Gerados** por `make site` (`scripts/gerar_site.py`) e commitados. `make site-conferir` e `tests/unit/test_site_gerado.py` falham se ficarem desatualizados. `exemplo.html` é demonstração (`noindex` fixo, fora do sitemap). |
| `site/styles.css`, `site/config.js` | CSS e o **único** JS da vitrine (escritos à mão). `config.js` tem os marcadores trocados na publicação e o comportamento (abas, piloto, agenda, copiar), sem `innerHTML`. |
| `site/assets/` | `og-card-v4.jpg` (1200×630, prévia do WhatsApp, D140) e o antigo `og-card-v3.png`, favicons e símbolo A-Z `-v3`, desenhos `exemplo-*-v4.svg` da ficha de exemplo, fontes OFL em `fonts/`. |
| `site/assets/demo-AAAA-MM/` | Vídeo e prints do "Veja na prática" (`make marketing-media`) e `dossie-lgpd-exemplo.pdf` (`make marketing-dossie`). Não edite à mão. |
| `playbooks/roteiro-abordagem-e-call.md` | Mensagens de abordagem, call de 15 min e roteiro do vídeo de 60–90 s. |
| `one-pager/assistente-certo-one-pager.html` | Folha A4 para imprimir ou salvar em PDF. |
| `caddy-snippet.Caddyfile` | Bloco Caddy para servir a landing num subdomínio próprio. |

## Abrir localmente

```bash
python3 -m http.server 8080 --directory marketing
```

Landing: `http://localhost:8080/site/` (ficha de exemplo em `/site/exemplo.html`) · One-pager: `http://localhost:8080/one-pager/assistente-certo-one-pager.html` (no Chrome, `Ctrl+P`).

## Publicar no subdomínio dedicado

1. Crie o registro DNS do subdomínio (ex.: `<seu-subdominio>`) apontando para a VPS.
2. No `deploy/docker-compose.yml`, serviço `caddy`, acrescente os dois volumes e a variável:
   ```yaml
   environment:
     MARKETING_HOST: <seu-subdominio>
   volumes:
     - ./marketing/site:/srv/marketing/site:ro
     - ./marketing/caddy-snippet.Caddyfile:/etc/caddy/marketing.Caddyfile:ro
   ```
3. No fim do `deploy/Caddyfile`, acrescente `import /etc/caddy/marketing.Caddyfile`.
4. Recarregue o Caddy (`make up`). O certificado HTTPS do subdomínio sai sozinho.

Os passos 2 e 3 mexem em `deploy/` e ficam para um PR de deploy separado: este kit não altera o
produto. A landing não compartilha cookie, sessão nem cache com `/painel`, `/operador`, `/demo` e
`/privacidade`; essas rotas dão 404 no host da landing.

## Publicar com `scripts/publicar_landing.sh`

No repositório ficam só os marcadores (`https://SEU-SUBDOMINIO.example.com` e `5500000000000`).
Os valores reais entram **só na VPS**, por variável de ambiente, na hora de publicar:

```bash
SITE_ORIGIN=https://<seu-subdominio> APP_ORIGIN=https://<dominio-do-app> \
  WHATSAPP_NUMBER=55DDNNNNNNNNN ALLOW_INDEX=false \
  DEST_DIR=/caminho/servido/pelo/caddy bash scripts/publicar_landing.sh --dry-run
```

Confira a lista e repita sem `--dry-run`. O que o script faz:

- **Valida as entradas.**
  - `SITE_ORIGIN` precisa ser `https://` com domínio, sem caminho; a barra final é removida.
  - `APP_ORIGIN` (D140), mesmas regras: domínio do produto, usado nos links de Termos e Política
    (`/termos`, `/politica-de-privacidade`) do rodapé e de `dados-do-site.html`.
  - `WHATSAPP_NUMBER` precisa casar com `^55[1-9][0-9]{9,10}$`: DDD `00` e lixo são recusados.
  - `ALLOW_INDEX` só aceita `true` ou `false` (padrão `false`).
  - Opcionais do rodapé institucional (veja abaixo): `CNPJ` com 14 dígitos, com ou sem pontuação; `RAZAO_SOCIAL` (até 120 caracteres) e `REGIAO_ATUACAO` (até 80) numa linha só, sem `{{ }}`.
- **Protege o destino.**
  - Recusa `DEST_DIR` vazio, `/`, `/opt`, `/opt/btv`, `$HOME`, pastas de sistema e o próprio repositório.
  - Destino que já tem arquivos é recusado, a menos que venha `--sync` (ou `ALLOW_SYNC=true`). Com ele, o destino é espelhado com `rsync --delete`.
- **Monta numa pasta temporária**, apagada pelo `trap EXIT`.
  - Troca os marcadores em cada `.html` da raiz (inclusive o JSON-LD), `config.js` e `sitemap.xml`.
  - Preenche ou tira a linha de identificação do rodapé (abaixo).
  - Gera o `robots.txt`: `ALLOW_INDEX=true` dá `Allow: /` mais `Sitemap:` e tira a meta `noindex` marcada com `REMOVER NO LANÇAMENTO PÚBLICO`; `false` dá `Disallow: /` e mantém o `noindex`. A página com `NOINDEX FIXO` (`exemplo.html`) fica `noindex` sempre.
  - Aplica `a+rX`.
- **Portão anti-marcador:** se sobrar `SEU-SUBDOMINIO`, `SEU-APP`, `example.com`, `5500000000000`, qualquer `{{MARCADOR}}` (ou `noindex` fora de página `NOINDEX FIXO` com `ALLOW_INDEX=true`), sai com código 4 **antes** de copiar.

Códigos de saída: `0` ok · `2` entrada inválida · `3` destino recusado · `4` marcador sobrando.
Com `ALLOW_INDEX=true`, tire também o `X-Robots-Tag` do `caddy-snippet.Caddyfile` (item 5 do
checklist): o script só mexe nos arquivos.

### Rodapé institucional (opcional)

Desde a D140, o rodapé de todas as páginas já traz fixos a razão social e o CNPJ (de
`content/comercial.json`, fonte `docs/arquitetura.html`): **não** passe `RAZAO_SOCIAL` nem `CNPJ`
na publicação, ou eles saem duplicados; `REGIAO_ATUACAO` continua opcional. Mecanismo, para
referência: as páginas têm a linha fixa "Assistente Certo · um produto BuildToValue · Tecnologia
de atendimento para imobiliárias, pousadas e passeios" e, entre `<!-- INSTITUCIONAL_START -->` e `<!-- INSTITUCIONAL_END -->`, uma linha de
identificação com `{{RAZAO_SOCIAL}}`, `{{CNPJ}}` e `{{REGIAO_ATUACAO}}` (escondida com `hidden` no
repositório). Na publicação:

| Variável (opção) | Exemplo de formato | Sem valor |
|---|---|---|
| `RAZAO_SOCIAL` (`--razao-social`) | `Empresa Exemplo Ltda` | o trecho some |
| `CNPJ` (`--cnpj`) | `00.000.000/0000-00` | o trecho some |
| `REGIAO_ATUACAO` (`--regiao`) | `Litoral Norte de SP` | o trecho some |

O texto entra escapado em HTML (`&`, aspas, `<` e `>`; acentos passam como estão). O separador
` · ` vem do CSS (`span + span::before`), então não sobra ponto solto quando um trecho falta. Sem
nenhuma das três, a linha inteira sai do pacote. Os valores reais ficam só no ambiente da VPS,
nunca no Git.

## Auditoria de acessibilidade (higiene interna)

```bash
node scripts/auditar_landing.mjs --saida /tmp/auditoria-landing.json
```

Roda no Chromium do Playwright já instalado, sem dependência nova. Serve `site/` localmente **com
a mesma Content-Security-Policy do `caddy-snippet.Caddyfile`** e confere as 5 páginas (`index`,
`seguranca`, `exemplo`, `guia`, `dados-do-site`) em 1280×800, 320×568 e 390×844:

- um único `<h1>` e headings sem salto de nível;
- `alt` dos prints, atributos do `<video>`, micro-teste e alternância da agenda (exemplo); abas
  "Para quem é" (index); carimbo e link do PDF de exemplo (segurança);
- 0 violação de CSP (aparece como erro de console);
- 0 erro de console, 0 resposta 404 e 0 estouro lateral (inclusive em 320 px);
- `Tab` alcançando todos os links, perguntas e o vídeo, com foco visível;
- contraste WCAG 2.1 calculado pela luminância relativa: texto normal ≥ 4,5:1, texto grande ≥ 3:1, incluindo botões e o carimbo.

Sai com código 1 se houver falha. Rode antes de cada mudança de texto ou cor. **Não** ponha selo
nem frase de "site acessível" na página: a auditoria é conferência interna, não promessa
comercial.

## Checklist de lançamento

Marque tudo antes do primeiro disparo.

- [ ] **1. Domínio, WhatsApp e demo.**
  - [ ] Publique com `scripts/publicar_landing.sh` (seção acima): ele troca `SITE_ORIGIN` e `WHATSAPP_NUMBER` no `config.js`, no `<head>`, no JSON-LD e no `sitemap.xml` sem tocar no repositório. À mão, só se precisar mudar `WHATSAPP_PREFILL`.
  - [ ] Cada `.html` da raiz de `site/` (as 5 páginas), no `<head>`: **todas** as ocorrências de `https://SEU-SUBDOMINIO.example.com` (`canonical`, `og:url`, `og:image`, `og:image:secure_url`, `twitter:image`) e de `https://SEU-APP.example.com` saem trocadas pelo script. O robô do WhatsApp não executa JavaScript, então o `config.js` não altera essas tags.
    ```bash
    grep -rn 'SEU-SUBDOMINIO\|SEU-APP\|5500000000000' marketing/site
    ```
    Deve voltar vazio depois da troca (o `href` de reserva `wa.me/5500000000000` no HTML também, se quiser que o link funcione sem JavaScript).
  - [ ] `one-pager/`: troque `{Seu nome}`, `{+55 DDD número}` e `{e-mail comercial}`.
- [ ] **2. Mídia do "Veja na prática" e resumo do Dia 2 (D119).**
  - [x] Vídeo e prints reais em `site/assets/demo-2026-12/`, gerados do produto com catálogo fictício (veja "Mídia da seção Veja na prática" abaixo).
  - [ ] Conferir num iPhone real (Safari), depois de publicar:
    - o pôster aparece antes do play;
    - o vídeo toca dentro da página (`playsinline`), sem tela cheia forçada, e as legendas do topo são legíveis;
    - os 3 prints carregam nítidos ao rolar, e a página não rola para o lado.
  - [ ] **[DEPENDE DO MERGE/DEPLOY DO DIA 2 / D119]** O resumo objetivo pós-test-drive (C32 em `CAPACIDADES.md`) só pode ficar no ar se o D119 já estiver em produção. Confira com:
    ```bash
    grep -n '^## D119' docs/DECISIONS.md
    ```
    Se não estiver, retire os trechos marcados (print 3 em `content/templates/exemplo.html.j2` e `make site`, passo 3 e caixa "Resumo do seu teste" do one-pager, bloco 9:00–12:00 da call e 58–75 s do vídeo, que já têm alternativa no playbook):
    ```bash
    grep -rn 'D119' marketing/site marketing/one-pager marketing/playbooks
    ```
    Sem o print 3, a grade fica com 2 prints (a grade é `auto-fit`; na impressão, troque `repeat(3, 1fr)` por `repeat(2, 1fr)` em `.demo-prints`, `site/styles.css`).
- [ ] **3. One-pager em 1 página A4.** No Chrome, abra o one-pager, `Ctrl+P` → Destino "Salvar como PDF", Papel A4, Margens "Padrão", **"Gráficos de plano de fundo" marcado**. A prévia deve mostrar **1 página**. Depois de trocar os `{…}`, confira de novo: nomes longos podem quebrar linha.
- [ ] **4. Teste real da prévia no WhatsApp (obrigatório antes de qualquer disparo).** Publicado o site, mande o link da landing para o seu próprio WhatsApp (ou "Mensagem para mim") e confira no celular:
  - o card `og-card-v4.jpg` aparece, sem corte, com título e subtítulo legíveis;
  - `curl -sI https://SEU-SUBDOMINIO/assets/og-card-v4.jpg` responde `HTTP/2 200` direto, `content-type: image/jpeg`, sem `location:`;
  - se a prévia não aparecer ou vier antiga, o WhatsApp guarda cache por URL: teste com `https://SEU-SUBDOMINIO/?v=4`. Se trocar a imagem, mude o nome do arquivo (ex.: `og-card-v5.jpg`), porque `/assets/*` tem cache de 30 dias `immutable`.
- [ ] **5. Remover o `noindex` na virada para o público** (só quando quiser aparecer no Google):
  - publique com `ALLOW_INDEX=true`: o script tira o `<meta name="robots">` marcado com `<!-- REMOVER NO LANÇAMENTO PÚBLICO -->` e mantém o de `exemplo.html` (`NOINDEX FIXO`);
  - `caddy-snippet.Caddyfile`: apague a linha `X-Robots-Tag "noindex, nofollow"` (com o mesmo comentário) e recarregue o Caddy;
  - confira: `curl -sI https://SEU-SUBDOMINIO/ | grep -i x-robots` deve voltar vazio.
  - O one-pager continua com `noindex`: ele não é servido pelo subdomínio.

## Mídia da seção Veja na prática

Vídeo (`demo-pratica.mp4`, 9:16, ~60 s, sem som, legendado), pôster e 3 prints WebP. Tudo sai
do **produto real** com uma imobiliária **inventada** ("Maré Alta · Litoral Norte", casas MA-…).
A página mostra o carimbo "Demonstração real — catálogo fictício". Para refazer, um comando na
raiz do repositório:

```bash
make marketing-media OUT=marketing/site/assets/demo-2026-12
```

- O comando sobe Postgres, Redis, app e worker descartáveis, com FakeLLM e sem chamada paga.
  Grava os arquivos e apaga tudo ao sair. Nenhum banco existente é tocado. Na falha, os logs
  ficam em `/tmp/marketing-media-logs-<data>`.
- O relógio fica congelado, então duas execuções na mesma máquina dão arquivos idênticos. Em
  outra máquina as fontes podem mudar a renderização.
- **Pré-requisitos no host:** Postgres 16 (`initdb`/`pg_ctl`), `redis-server`, `faketime`
  (`apt install faketime`), `ffmpeg` com libx264 e libwebp, Node com Playwright e o venv
  (`make dev`).
- **Mídia nova = pasta nova** `site/assets/demo-AAAA-MM/`, trocando os caminhos em
  `content/templates/exemplo.html.j2` (e `make site`). `/assets/*` tem cache de 30 dias `immutable`, então sobrescrever na mesma pasta
  deixaria visitantes com o arquivo antigo.
- **Orçamento:** cada print ≤ 200 KB, pôster ≤ 120 KB, vídeo ≤ 3 MB. O vídeo usa
  `preload="none"` e só baixa no play.
- Detalhes e alternativas descartadas: D125 em `docs/DECISIONS.md`.

## Dossiê LGPD de exemplo (seguranca.html)

`site/assets/demo-2026-12/dossie-lgpd-exemplo.pdf` é o Dossiê LGPD **de verdade**, impresso pela
rota do painel (`/painel/dossie-lgpd`), de uma imobiliária **inventada**: "Imobiliária Maré Alta",
casas MA-101, MA-102, MA-204 e MA-305. Vai com o carimbo "Exemplo real — imobiliária fictícia
(Imobiliária Maré Alta)". Para refazer:

```bash
make marketing-dossie
```

- Usa o mesmo orquestrador descartável da mídia (`scripts/gerar_midia_marketing.sh`, com
  `MM_DRIVER=scripts/gerar_dossie_exemplo.mjs` e `MM_SEM_VIDEO=1`): Postgres, Redis, app e worker
  temporários, FakeLLM, relógio congelado, limpeza por `trap EXIT`. Dispensa `ffmpeg`; pede
  `pdfinfo`/`pdftotext` (poppler-utils).
- O gestor fictício aprova o catálogo e o PDF sai em A4 pela impressão do navegador.
- **Portão** antes de copiar: até 2 páginas A4, até 400 KB, texto extraível com "Imobiliária
  Maré Alta" e o carimbo, nenhum e-mail fora de `.example`, telefone, CPF/CNPJ ou sequência
  longa de dígitos, sem estouro lateral. Falhou, nada é gravado.
- Dossiê novo = pasta nova `site/assets/demo-AAAA-MM/`, trocando o link em `content/templates/seguranca.html.j2`
  (mesmo motivo do cache `immutable`).

## Regras para mudar o texto

1. Frase nova só entra se ganhar uma linha em `CAPACIDADES.md` com `arquivo:linha`, com o selo de
   maturidade certo. Edite `content/` (JSON ou template), rode `make site` e commite o HTML gerado.
2. Rode o portão de termos proibidos (deve voltar sem nenhuma linha):
   ```bash
   grep -rniE 'widget|sincroniza|pagamento autom|stripe|asaas|bidirecional|conex[aã]o direta|temporada via xml' marketing/site marketing/one-pager marketing/playbooks
   ```
3. CRM: sempre "por arquivo (`.xlsx`/`.xml`) ou link do feed XML VRSync/CanalPro". Nunca integração nativa.
4. Nada de CDN nem dependência nova: CSS e JS à mão, HTML gerado por `make site` (Jinja2 do próprio projeto). Fontes só locais (`site/assets/fonts/`, OFL, `scripts/baixar_fontes_landing.sh`), com a pilha do sistema como reserva. Sistema visual: [`DESIGN.md`](DESIGN.md).

## Como o `og-card-v4.jpg` e os ícones são feitos

`make marketing-og` (`scripts/gerar_og_card.mjs`) renderiza HTML local no Chromium do Playwright, com
as fontes de `site/assets/fonts/` e os tokens de [`DESIGN.md`](DESIGN.md), sem rede (requisição que
não seja `file://` é bloqueada e faz o script falhar). Sai `og-card-v4.jpg` (JPEG 1200×630, limite de
300 KB, sem EXIF). Com `--icones`, refaz também `favicon-32-v3.png` e `apple-touch-icon-v3.png`
(só quando a arte do símbolo mudar). O `og-card-v3.png`, os `-v2` e os sem sufixo continuam no
repositório pelo cache `immutable` de `/assets/*` e pelo one-pager.

O micro-teste da ficha de exemplo (`exemplo.html`) sai de `make marketing-simulacao`
(`scripts/gerar_simulacao_vitrine.py`): o motor real com o simulador de testes da IA e o catálogo
fictício; `tests/unit/test_simulacao_vitrine.py` falha se o HTML divergir do motor. Depois dele,
rode `make site` (o gerador copia o bloco intacto).
