# Matriz de capacidades — Kit Comercial do Assistente Certo

Toda frase comercial da landing (`site/index.html`), do one-pager (`one-pager/`) e do playbook
(`playbooks/`) precisa estar nesta tabela, com a fonte no SPEC, no DECISIONS ou no código.
**Se não está aqui, não vai para o material.** Conferido contra `main` em `b43cdec` (D118).

Legenda de onde aparece: **L** = landing · **O** = one-pager · **P** = playbook.
Legenda de status: **Disponível agora** · **[DEPENDE DO MERGE/DEPLOY DO DIA 2 / D119]**.

## Matriz `Promessa → Fonte`

| # | Promessa comercial (como aparece no material) | Onde | Fonte real (arquivo:linha) | Status |
|---|---|---|---|---|
| C01 | Atende no WhatsApp da imobiliária em segundos, 24 h | L, O, P | `docs/SPEC.md:51` (objetivo); `docs/SPEC.md:53` (1ª resposta < 1 min) | Disponível agora |
| C02 | Usa só o catálogo aprovado pela imobiliária | L, O, P | `docs/SPEC.md:51`; `docs/SPEC.md:125` (RF15, nada vai ao ar sem aprovação) | Disponível agora |
| C03 | Nunca inventa preço nem disponibilidade (a IA não decide fatos) | L, O, P | `docs/SPEC.md:236-237` (guardrails 1 e 2); `docs/SPEC.md:101` (cards por template); `docs/SPEC.md:154` (zero fatos fora da base) | Disponível agora |
| C04 | Valores e datas saem de um modelo fixo, sempre com o aviso "sujeito à confirmação do corretor" | L, O | `app/domain/render.py:27` (`LEGAL_NOTICE`); `docs/SPEC.md:116` (RF08) | Disponível agora |
| C05 | Texto livre da IA é conferido por um validador (sem números, datas, "confirmado", "garantido", "desconto") | L, O | `app/domain/validator.py:19` (`FORBIDDEN_WORDS`), `app/domain/validator.py:75` (`validate_phrase`); `docs/SPEC.md:238` | Disponível agora |
| C06 | Informação que falta no catálogo vira "vou confirmar com o corretor" | L, O | `docs/SPEC.md:119` (RF09); `docs/SPEC.md:239` | Disponível agora |
| C07 | Calendário desatualizado (> 24 h) → não afirma disponibilidade | L | `docs/SPEC.md:123` (RF13); `docs/SPEC.md:240` | Disponível agora |
| C08 | Passa o cliente qualificado ao corretor de plantão, com resumo do pedido | L, O, P | `docs/SPEC.md:118` (RF10); `docs/SPEC.md:139` (RF29, plantão e rodízio) | Disponível agora |
| C09 | Negociação, pagamento, reclamação e pedido de humano vão sempre ao corretor | L, O | `docs/SPEC.md:241` (gatilhos de passagem); `docs/DECISIONS.md:3260` (D115) | Disponível agora |
| C10 | Fechar reserva e cobrar continuam com a equipe (o assistente não fecha negócio) | L, O, P | `docs/SPEC.md:59` (fora da 1.0 por decisão de produto) | Disponível agora |
| C11 | Pausar o atendimento em 1 clique, sem deploy | L, O, P | `docs/SPEC.md:129` (RF19); `app/web/routes_panel.py:210` (`POST /painel/pausa`); `app/workers/processor.py:264` | Disponível agora |
| C12 | Aprovação humana obrigatória da planilha/catálogo (quem, quando, hash) | L, O, P | `docs/SPEC.md:125` (RF15); `app/importer/service.py:146,163-164` (`approve_snapshot`) | Disponível agora |
| C13 | Conferência com erros e avisos por linha antes de aprovar | L, O | `docs/SPEC.md:124` (RF14); `docs/SPEC.md:264-265` (resumo do que ficou de fora do XML) | Disponível agora |
| C14 | Catálogo por planilha modelo `.xlsx` (painel gera o modelo) | L, O, P | `docs/SPEC.md:249-258`; `app/web/routes_data.py:75` (download `planilha-modelo.xlsx`) | Disponível agora |
| C15 | Aceita o XML VRSync/CanalPro que o CRM já publica para ZAP, VivaReal e OLX, **por arquivo `.xml` ou link do feed** | L, O, P | `docs/SPEC.md:260-265`; `docs/DECISIONS.md:3325-3336` (D118); `app/web/routes_data.py:155` (`POST /dados/feed-xml`) | Disponível agora |
| C16 | Pelo XML entram **venda e locação anual**; temporada vai pela planilha | L, O, P | `docs/SPEC.md:263-264`; `docs/DECISIONS.md:3350-3353`; `app/importer/vrsync.py:9` | Disponível agora |
| C17 | O XML vira rascunho; nada é aprovado sozinho | L, P | `docs/DECISIONS.md:3329-3333` (D118) | Disponível agora |
| C18 | Catálogos grandes: até 3.000 imóveis por padrão | P | `docs/DECISIONS.md:3282` (D116); `app/core/config.py:55` | Disponível agora |
| C19 | "Funciona com meu CRM?" → **via arquivo (`.xlsx`/`.xml`) ou link do feed XML VRSync/CanalPro**; não é integração nativa com o CRM | L, O, P | `docs/SPEC.md:260-265`; `docs/SPEC.md:61` (integração por API com sistemas de gestão só na 1.1) | Disponível agora |
| C20 | Test-drive por link privado, no celular, com os imóveis reais da imobiliária | L, O, P | `docs/DECISIONS.md:3036-3046` (D106); `docs/DECISIONS.md:3305` (D117: também em implantação com planilha aprovada) | Disponível agora |
| C21 | No test-drive nada vai ao WhatsApp oficial e ninguém da equipe é acionado | L, O, P | `docs/DECISIONS.md:3054-3058` (resposta `simulated`, nunca vai à Meta; passagem só na tela, sem WhatsApp nem push) | Disponível agora |
| C22 | Link com validade de 4 h, 3 dias ou 7 dias e limite de mensagens | L, P | `app/domain/test_drive.py:62-66`; `docs/DECISIONS.md:3046-3047` | Disponível agora |
| C23 | Conversas do test-drive são apagadas ao vencer ou revogar o link | L, O, P | `docs/DECISIONS.md:3064-3068`; `app/workers/test_drive.py:206,248`; `app/scheduler/app.py:177,211` | Disponível agora |
| C24 | Aviso de privacidade próprio da imobiliária, com versão gravada em cada conversa | L, O | `docs/SPEC.md:112` (RF02); `docs/SPEC.md:278`; `app/workers/ingest.py:142` | Disponível agora |
| C25 | Trilha de auditoria de cada resposta enviada (encadeada por hash) | L, O | `docs/SPEC.md:244`; `app/core/audit.py:1-4`; `app/workers/responder.py:1` | Disponível agora |
| C26 | Sem nome e telefone na IA; CPF, cartão, e-mail e Pix mascarados | L, O | `docs/SPEC.md:243`; `app/core/masking.py:65` (`mask_pii`) | Disponível agora |
| C27 | Prazos de guarda por tipo de dado (ex.: anonimização após 180 dias) | L | `docs/SPEC.md:274` | Disponível agora |
| C28 | Usa o número de WhatsApp que a imobiliária já tem, pela API oficial (parceiro oficial, coexistência) | L, O, P | `docs/SPEC.md:55`; `docs/SPEC.md:85`; `docs/SPEC.md:89` (proibido QR/WhatsApp Web) | Disponível agora (ativação depende da conta no parceiro: `docs/SPEC.md:346`) |
| C29 | Identifica-se como assistente virtual da imobiliária | L | `docs/SPEC.md:112` (RF02) | Disponível agora |
| C30 | Antes de ir ao ar, roda 2 dias em modo sombra para conferir os dados do cliente | P | `docs/SPEC.md:138` (RF28, passo 6); `docs/SPEC.md:308` | Disponível agora |
| C31 | Painel com resultados (contatos fora do horário, passagens, desfechos) | P | `docs/SPEC.md:140` (RF30) | Disponível agora |
| C33 | Atende imobiliárias de temporada, locação anual e venda | L | `docs/SPEC.md:221-229` (modalidades, D052) | Disponível agora |
| C34 | A equipe continua atendendo pelo app quando assume a conversa | L, P | `docs/SPEC.md:70` (corretor assume e fecha pelo app WhatsApp Business); `docs/SPEC.md:121` (RF11) | Disponível agora |
| C35 | Test-drive em modo Cliente ou Apresentação (conversa + o que o assistente anotou) | P | `app/domain/test_drive.py:50`; `docs/DECISIONS.md:3047` | Disponível agora |
| C36 | "Demonstração real — catálogo fictício": vídeo e prints são telas do produto com imobiliária, imóveis e cliente inventados | L | `scripts/gerar_midia_marketing.sh` (ambiente descartável, FakeLLM); `scripts/marketing_demo_seed.py` (catálogo MA-…); `docs/DECISIONS.md` (D125) | Disponível agora |
| C32 | Ativação no WhatsApp oficial **com resumo objetivo do test-drive** (relatório / resumo executivo pós-test-drive) | L, O, P | `docs/DECISIONS.md:3396` (D119, na `main` desde o PR 71); `app/web/routes_demo.py:209` (`/operador/demo/{link_id}/resumo`); `app/domain/demo_summary.py` | Disponível no código; **confirme o deploy na VPS** antes de divulgar (veja abaixo) |

### Como C32 está marcado no material

- **Landing:** o trecho fica dentro de `<span data-depende="D119">` com o comentário
  `<!-- [DEPENDE DO DIA 2 / D119] -->`, nos 3 passos e no bloco "Veja na prática".
- **One-pager:** mesmo atributo `data-depende="D119"` no passo 3 e no espaço do resumo.
- **Playbook:** os trechos vêm com a etiqueta **[DEPENDE DO DIA 2 / D119]** e a alternativa para
  usar enquanto o resumo não estiver no ar.
- **Os marcadores ficam como portão de deploy:** o D119 já está na `main`, mas a VPS só tem o
  resumo depois do deploy dessa versão. Se a VPS ainda estiver numa versão anterior, retire os
  trechos marcados: `grep -rn 'D119' marketing/site marketing/one-pager marketing/playbooks`.

## O que o material **não** diz (fora da SPEC ou fora deste kit)

| Não dizer | Motivo |
|---|---|
| Que o assistente fecha reserva, cobra sinal ou negocia | `docs/SPEC.md:59` |
| Integração nativa com CRM ou sistema de gestão | `docs/SPEC.md:61` (1.1); só arquivo ou feed (C19) |
| Que o XML traz casas de temporada | `docs/DECISIONS.md:3350-3353` (C16) |
| Atendimento em inglês e espanhol | `docs/SPEC.md:61` (1.1); hoje há resposta fixa bilíngue + passagem (`docs/SPEC.md:132`) |
| Atualização automática de calendário e de planilha Google | Existe na SPEC (RF26, RF27), mas está **fora do escopo deste kit** por decisão do briefing (termo proibido abaixo) |
| Preço do produto | Sem lastro na SPEC (só meta de custo, `docs/SPEC.md:159`) |

## Termos proibidos (Portão 3)

Verificados por `grep -rniE` em `marketing/site/`, `marketing/one-pager/` e `marketing/playbooks/`,
com resultado esperado **0 ocorrências**:

```
widget | sincroniza | pagamento autom | stripe | asaas | bidirecional | conex[aã]o direta | temporada via xml
```

Comando do portão:

```bash
grep -rniE 'widget|sincroniza|pagamento autom|stripe|asaas|bidirecional|conex[aã]o direta|temporada via xml' marketing/site marketing/one-pager marketing/playbooks
```

Também proibido no tom: "IA revolucionária", "garantido", "sem erro", "100% automático".
