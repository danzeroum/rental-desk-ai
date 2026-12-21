# Pendências humanas da vitrine (D140)

O que o redesenho da vitrine (`marketing/site/`, decisão D140) **não** consegue fechar sozinho:
contas, decisões comerciais, ações na VPS `srv1351082` e conferências com gente de verdade. Cada
item diz o que fazer, onde e como conferir. Nada aqui foi inventado para "preencher": o que falta
no repositório aparece como `null` em `marketing/content/comercial.json` e "a confirmar" na página.

## 1. Divergência produção × repositório (registrada na Fase 0)

| Ponto | Produção (confirmado no briefing de 21/12/2026) | Repositório | O que fazer |
|---|---|---|---|
| Domínio | `https://assistentecerto.com/` responde `302` para `https://imoveis.assistentecerto.com.br/` (host da vitrine separado do app) | Marcadores `https://SEU-SUBDOMINIO.example.com` (vitrine) e `https://SEU-APP.example.com` (app, novo na D140) | Publicar com `SITE_ORIGIN` e `APP_ORIGIN` reais (passo 3). A D133 fala em `assistentecerto.com` sem `.com.br`: confirmar qual domínio é o oficial da vitrine e registrar. |
| Indexação | Site servido **sem** `<meta name="robots">` (indexável) | Páginas com `noindex` + comentário `REMOVER NO LANÇAMENTO PÚBLICO`; `X-Robots-Tag` no snippet | Decidir: se a vitrine já é pública, publicar com `ALLOW_INDEX=true` e tirar o `X-Robots-Tag` global do `caddy-snippet.Caddyfile`. `/exemplo.html` continua `noindex` de qualquer jeito (comentário `NOINDEX FIXO` e `X-Robots-Tag` próprio). |

O ambiente do agente não alcança esses hosts (rede restrita): a divergência vem do briefing e
não foi reconferida daqui. Como reproduzir: `curl -sI https://assistentecerto.com/ | grep -i location` e
`curl -s https://imoveis.assistentecerto.com.br/ | grep -ci 'name="robots"'` (volta `0`).

## 2. Tabela comercial (confirmar o mapeamento)

Preços aprovados pelo dono para a vitrine (D140). A faixa por plano é **indicativa** e precisa de
confirmação; a página diz isso ("confirmamos na conversa do piloto").

| Plano | Exibido | Centavos | Faixa indicada (`comercial.json`) | Confirmado? |
|---|---|---|---|---|
| Básico | R$ 297 | 29700 | carteira pequena (até 50 imóveis) | não |
| Carro-Chefe | R$ 497 | 49700 | carteira média (até 300 imóveis) | não |
| Escala | R$ 897 | 89700 | carteira grande (acima de 300 imóveis) | não |

- As faixas reaproveitam os cortes de triagem do catálogo (`triagem.pequena_ate: 50`,
  `media_ate: 300`). Confirme se é esse o critério de cada plano. Se mudar, edite
  `marketing/content/comercial.json` e rode `make site`.
- **PR separado (não feito aqui, `app/` é somente leitura nesta rodada):** espelhar os mesmos
  valores em `politica_preco.planos_tabela` de `app/domain/comercial/catalogo_comercial.yaml`
  (`{tier: basico, nome: "Básico", valor_mensal: 29700, resumo: "..."}` e os outros dois). O
  gerador já confere: com `planos_tabela` preenchida, valor diferente da vitrine quebra o
  `make site` e o teste `tests/unit/test_site_gerado.py`.
- Esta tabela é conferida pelo teste (linha `| Plano | Exibido | Centavos |`): mudou o preço,
  atualize aqui também.
- Condição de fundador: `condicao_fundador_ativa: false` no catálogo, então a página não mostra
  nada. Número de vagas de fundador: sem lastro (`vagas_fundador: null`), nunca exibido.

## 3. Dados que faltam no repositório

| Campo (`comercial.json`) | Situação | Na página |
|---|---|---|
| `termo_adesao_url` | O Termo de Adesão (v2.1 × v2.2) não está no repositório | Não aparece |
| `email_privacidade` (canal do titular / DPO) | Não definido | "Canal do titular de dados: a confirmar" (rodapé e `/dados-do-site.html`) |
| `vagas_fundador` | Não definido | Não aparece |
| `resumo_semanal_exemplo.prova_social_autorizada` | Nenhum depoimento autorizado | Bloco 5 mostra só o **Exemplo ilustrativo** |

O CNPJ e a razão social vêm de `docs/arquitetura.html` (DANZEROUM TECNOLOGIA DA INFORMACAO LTDA).
Com eles fixos no rodapé, **não** passe `RAZAO_SOCIAL`/`CNPJ` ao `publicar_landing.sh` (sairia
duplicado); `REGIAO_ATUACAO` continua opcional.

## 4. Na VPS `srv1351082` (fora desta rodada: sem deploy)

1. Publicar o pacote com o script (agora pede também `APP_ORIGIN`):
   ```bash
   SITE_ORIGIN=https://<vitrine> APP_ORIGIN=https://<app> WHATSAPP_NUMBER=55DDNNNNNNNNN \
     ALLOW_INDEX=false DEST_DIR=/caminho/servido --sync bash scripts/publicar_landing.sh --dry-run
   ```
   Conferir a lista e repetir sem `--dry-run`.
2. Aplicar o `marketing/caddy-snippet.Caddyfile` novo: **CSP estrita**, `X-Robots-Tag` fixo em
   `/exemplo.html` e o matcher de cache sem `simulador.js` (removido). Recarregar o Caddy e conferir:
   ```bash
   curl -sI https://<vitrine>/ | grep -i content-security-policy
   curl -sI https://<vitrine>/exemplo.html | grep -i x-robots-tag
   ```
3. Mapa de rotas no host da vitrine (nenhuma colide com o app; conferido por `grep` em `app/` e
   `deploy/Caddyfile`):

   | Rota | Destino |
   |---|---|
   | `/`, `/index.html` | home (7 blocos) · âncoras `#como-funciona`, `#para-quem-e`, `#veja-na-pratica`, `#garantias`, `#planos`, `#perguntas`, `#piloto` |
   | `/exemplo.html` | demonstração em 1 clique, `noindex` sempre (substitui o "Ver a demonstração" que apontava para `#veja-na-pratica`; **nunca** `/demo`, que é do app) |
   | `/guia.html`, `/dados-do-site.html`, `/seguranca.html` | páginas indexáveis (sitemap) |
   | `/painel`, `/operador`, `/demo`, `/privacidade`, `/login`, `/api/*` | `404` de propósito (rotas do app) |
   | Termos e Política do produto | links absolutos para `APP_ORIGIN/termos` e `APP_ORIGIN/politica-de-privacidade` (sem duplicar texto) |
   | `/assets/og-card-v3.png`, ativos `-v2` e sem sufixo | preservados (one-pager e cache `immutable`) |

## 5. Conferências depois do deploy

- [ ] **Prévia real no WhatsApp:** mandar o link da home para si mesmo; o cartão `og-card-v4.jpg`
      aparece sem corte. `curl -sI https://<vitrine>/assets/og-card-v4.jpg` → `200`,
      `content-type: image/jpeg`, sem `location:`. Cache velho: testar `/?v=4`.
- [ ] **LCP ≤ 2,5 s em 4G real** (celular comum, Chrome remoto ou WebPageTest com perfil 4G). O
      ambiente do agente não mede rede real.
- [ ] **Leitor de tela:** VoiceOver (iPhone) e TalkBack (Android) na home, nas abas "Para quem é", no
      formulário de piloto e na ficha de exemplo. O auditor (`node scripts/auditar_landing.mjs`)
      cobre teclado, foco, contraste e headings, mas não substitui o teste manual.
- [ ] **Formulário de piloto:** num celular, preencher os 3 campos e conferir que o WhatsApp abre
      com a mensagem montada para o número comercial.
- [ ] **Dossiê de exemplo:** o PDF `assets/demo-2026-12/dossie-lgpd-exemplo.pdf` ainda traz o
      carimbo antigo "Exemplo real". A página já diz "Exemplo ilustrativo". Regerar com
      `make marketing-dossie` numa pasta nova (`demo-AAAA-MM`, por causa do cache `immutable`)
      depois de trocar o texto do carimbo no gerador, e atualizar o link em
      `marketing/content/templates/seguranca.html.j2`.

## 6. Campo e revisão

- **Cartões do `/guia` para gráfica:** só imprimir depois do teste de campo
  (`docs/VALIDACAO-CAMPO.md`) e de a ficha com fotos e o `OK HOJE` estarem no ar.
- **Revisão em 30 dias** (até 20/01/2027). Estrela-guia: **pedidos de piloto qualificados por
  semana** (mensagens que chegam pelo formulário com tipo de operação e cidade de Bertioga ou
  região). Sem telemetria no site: contar pelas mensagens recebidas no WhatsApp comercial.
  Abaixo de 1 por semana, rever hero e planos com o resultado do Teste de 5 Segundos.

## 7. Balanço desta rodada

| Parte | Situação |
|---|---|
| Home 7 blocos, `/exemplo.html`, `/guia.html`, `/dados-do-site.html`, `seguranca.html` | Concluído (gerado por `make site`) |
| Fonte única (YAML + `comercial.json` + `guia.json`) e portão 1:1 | Concluído |
| `og-card-v4.jpg` | Concluído (58 KB, 1200×630, sem EXIF) |
| CSP no snippet | Concluído no repositório; **pendente na VPS** (item 4) |
| Auditor com navegador | Concluído (Chromium do ambiente, 5 páginas × 3 larguras, com a CSP) |
| LCP em 4G real, leitor de tela, prévia real no WhatsApp | **Bloqueado** (precisa de VPS e aparelho; item 5) |
| `planos_tabela` no catálogo do app | **Bloqueado** nesta rodada (`app/` somente leitura; PR separado, item 2) |
| Termo de Adesão, e-mail do titular, vagas de fundador | **Bloqueado** (sem lastro; item 3) |
| Impressão digital do atlas (`app/web/content/atlas_bpm.json` e HTML offline) | Regenerada só por `make atlas`: a D140 em `DECISIONS.md` muda o hash das fontes e, sem isso, `test_atlas_bpm.py` quebra. Única alteração em `app/`, mecânica (1 linha); revisar no PR |
