# Matriz de capacidades — Kit Comercial do Assistente Certo

Toda frase comercial da landing (`site/index.html`), do one-pager (`one-pager/`) e do playbook
(`playbooks/`) precisa estar nesta tabela, com a fonte no SPEC, no DECISIONS ou no código.
**Se não está aqui, não vai para o material.** Conferido contra `main` em `b43cdec` (D118); as
linhas C37–C42 (página `site/seguranca.html`) foram conferidas contra `4bf07fb` (D126) e a C43
(Atividade do Atendimento, D127) contra o branch `claude/seguranca-atividade`; C44 e C45
(redesenho editorial da vitrine) contra `e2eb946`; C52–C60 (redesenho territorial da vitrine,
D140) contra `50b543b`.

Legenda de onde aparece: **L** = landing · **O** = one-pager · **P** = playbook.
Legenda de status: **Disponível agora** · **[DEPENDE DO MERGE/DEPLOY DO DIA 2 / D119]**.
Na vitrine (D140), cada promessa que não é "Disponível agora" sai com selo: **Em implantação
controlada** (código pronto, ligado só em piloto ou atrás de chave) ou **Disponível na próxima
versão** (código pronto, desligado por padrão ou aguardando teste na VPS).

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
| C37 | Endereço exato e CEP do imóvel ficam só com a equipe; o cliente recebe o bairro, e quem pede o endereço exato ouve a regra fixa ("a visita é marcada com um corretor") | L (`seguranca.html`) | `docs/SPEC.md:281`; `docs/DECISIONS.md:2709` (D101); `app/domain/catalog.py:141` (`PRIVATE_FIELDS`); `app/domain/render.py:963` (`ADDRESS_POLICY`) | Disponível agora |
| C38 | O validador lê a frase como o cliente a vê: letras invisíveis, letras de outros alfabetos parecidas com as nossas e formas "esticadas" não escondem "desconto", "confirmado" ou um link | L (`seguranca.html`) | `docs/DECISIONS.md:3780` (D126); `app/domain/validator.py:74` (`_fold`), `app/domain/validator.py:48` (`_CONFUSABLES`) | Disponível agora |
| C39 | Cada imobiliária só enxerga os próprios dados: isolamento no banco (RLS) e filtro na aplicação | L (`seguranca.html`) | `docs/SPEC.md:82`; `docs/SPEC.md:172`; `app/core/rls.py:72` (`tenant_session`) | Disponível agora |
| C40 | Livro de decisões: por resposta, só categorias, códigos de imóvel e contagens, sem o texto da conversa nem dado pessoal | L (`seguranca.html`) | `docs/DECISIONS.md:3631` (D123); `app/domain/decision_ledger.py:95` (`_safe`), `app/domain/decision_ledger.py:176` (`build_record`) | Disponível agora (gravação ligada por `DECISION_LEDGER_ENABLED`) |
| C41 | Dossiê LGPD & Governança da imobiliária, em A4 (até 2 páginas) e JSON, montado do estado real e sem dado pessoal; não é parecer jurídico | L (`seguranca.html`, PDF de exemplo) | `docs/SPEC.md:282`; `docs/DECISIONS.md:3472` (D120); `app/web/routes_dossier.py:64` (`/painel/dossie-lgpd`) | Disponível agora |
| C42 | Fim do contrato: o atendimento para, o painel fica só para consulta e os dados seguem as regras de retenção; a imobiliária não é apagada porque a trilha de auditoria tem guarda legal | L (`seguranca.html`) | `docs/DECISIONS.md:2501` (D097); `app/domain/lifecycle.py:16` (`OUT_OF_SERVICE`); `docs/SPEC.md:274` (retenção) | Disponível agora |
| C43 | Página "Atividade do Atendimento" no painel do gestor: atendimentos reais, quantos fora do horário comercial (absoluto e percentual), passagens ao corretor, 5 imóveis mais citados e travas acionadas, em 7 ou 30 dias | — (lastro pronto; ainda não usado no material) | `docs/DECISIONS.md` (D127); `app/web/routes_activity.py` (`/painel/atividade`); `app/domain/activity.py` (régua de horário) | Disponível no código; os números dependem de `DECISION_LEDGER_ENABLED=true` na instalação |
| C44 | Autoria e suporte do fundador: "Se algo travar, quem responde sou eu" · "Sem call center · Acompanhamento direto na implantação" | L (`site/index.html`, seção Autoria) | Compromisso comercial do fundador, pedido no briefing do redesenho (não é função do software); `marketing/DESIGN.md` (seção Autoria) | Compromisso comercial; retire a frase se o suporte deixar de ser direto |
| C45 | "Simulação com respostas reais do sistema — catálogo fictício (Imobiliária Maré Alta)": as 3 respostas do micro-teste saem do motor do produto (`ConversationEngine`) com o simulador de testes da IA (FakeLLM), o catálogo fictício MA-… e o registro do livro de decisões (com rótulos de balcão); a ficha `REF. MA-101` ao lado sai do mesmo catálogo (`scripts/marketing_demo_seed.py`), sem endereço nem CEP | L (`site/index.html`, `#simulacao`) | `scripts/gerar_simulacao_vitrine.py` (`--conferir` falha se o HTML divergir do motor); `scripts/marketing_demo_seed.py`; `app/domain/decision_ledger.py:176` (`build_record`); `app/domain/render.py:963` (`ADDRESS_POLICY`) | Disponível agora |
| C46 | "Plantão na placa": link curto `/i/{slug}/{ref}` e QR da placa abrem uma página leve do imóvel aprovado (sem formulário, sem cookie, só bairro e atributos aprovados) com o botão do WhatsApp já com o código; imóvel retirado mostra até 3 semelhantes | — (lastro pronto; ainda não usado no material) | `docs/DECISIONS.md` (D129); `app/web/routes_share.py`; `app/domain/sharing.py` (`decide_listing`, `public_listing`) | Disponível no código; depende do deploy da migração 0029 |
| C47 | Kit "Divulgar este imóvel" no painel: placa A4 com QR, post para grupos, status curto, chamada para portal no Modo Número (sem link), links por origem e ficha oficial A4, todos por modelo fixo, sem endereço e com "sujeito à confirmação do corretor" onde há valor | — (lastro pronto; o roteiro de demo presencial usa) | `docs/DECISIONS.md` (D129); `app/domain/divulgacao.py`; `app/web/routes_divulgacao.py` (`/painel/imoveis`) | Disponível no código |
| C48 | Lance ou proposta no WhatsApp vira ficha na fila do corretor ("Propostas / Lances pendentes"), com o valor citado pelo cliente, selo "Intenção não vinculante" e "Marcar como retornado"; o assistente responde com uma frase fixa e **não negocia, não aceita nem recusa** valor | — (lastro pronto; o roteiro de demo presencial usa) | `docs/DECISIONS.md` (D129); `app/domain/proposal.py` (`detect_offer`, `reply`); `app/web/routes_proposals.py` (`/painel/propostas`) | Disponível no código; depende do deploy da migração 0030 |
| C49 | Atividade do Atendimento mostra propostas (pendentes × retornadas) e visitas/cliques por origem rastreável (placa, redes, ficha PDF, bio, portal com link, direto); contatos dos portais pelo número **não** têm atribuição automática | — (lastro pronto) | `docs/DECISIONS.md` (D129); `app/workers/proposals.py` (`proposal_stats`, `share_stats`) | Disponível no código |
| C50 | Kit Físico: adesivos UV numerados com QR para as placas dos imóveis aprovados, cota por plano liberada só depois do pagamento, PDF em lote para a gráfica e romaneio, envio pelos Correios com frete e prazo que dependem do CEP | — (não vai para o material até o deploy) | `app/domain/kit_fisico.py`, `app/workers/kit_fisico.py`, `docs/DECISIONS.md` (D131) | Disponível no código; depende do deploy da migração 0032 e da ativação do plano pela operação |
| C51 | Mensalidade fixa por plano: o Assistente Certo não cobra por conversa, por contato atendido nem por curioso que só pergunta (o valor de cada plano é dado pelo responsável comercial ou pela tabela configurada) | — (atendimento comercial do Tenant Zero; ainda não usado no material) | Compromisso comercial do fundador sobre o modelo de cobrança, pedido no briefing do PR de fechamento do Ciclo 3 (não é função do software); `docs/DECISIONS.md` (D132); `app/domain/comercial/catalogo_comercial.yaml` (`mensalidade_fixa`) | Compromisso comercial |
| C52 | Ficha Web com até 8 fotos enviadas pelo gestor (sem EXIF/GPS, sem número da casa na legenda), regras e características do catálogo aprovado; nunca endereço, porta ou senha | L (`site/index.html`, `site/exemplo.html`, `site/guia.html`), com selo "Disponível na próxima versão" | `docs/DECISIONS.md` (D137); `app/domain/ficha_web.py`; `app/web/routes_share.py` | Disponível no código; desligado por padrão (`tenant.ficha_web=off`) e aguardando teste na VPS |
| C53 | Agenda conferida por anúncio ou parceiro: `OK HOJE`, `AGENDA OK` e `AGENDA OK 2` no WhatsApp cadastrado ou iCal; passou de 24 h, "Sob consulta — confirmar com a equipe" e nada de cotação por data | L (`index.html`, `exemplo.html`, `guia.html`), selo "Disponível na próxima versão" | `docs/DECISIONS.md` (D136, D137); `app/domain/ficha_frescor.py` (`EstadoAgenda`); `app/domain/dmn07_frescor.py` | Disponível no código; aguardando deploy e teste na VPS |
| C54 | QR do quarto da pousada: Wi-Fi para copiar, check-out e regras, até 3 passeios locais como indicação explícita; senha de fechadura, porta e CEP recusados no cadastro | L (`index.html`, aba Pousada), selo "Disponível na próxima versão" | `docs/DECISIONS.md` (D135); `app/domain/unidade_quarto.py`; `app/domain/curadoria.py` | Disponível no código; depende do deploy da migração 0033 |
| C55 | Resumo semanal em 4 linhas, sem dado pessoal e com estado zero honesto (escaneamentos, alívio na recepção, descoberta local, resultado atribuído) | L (`index.html`, bloco 5 como **Exemplo ilustrativo**; `guia.html`) | `docs/DECISIONS.md` (D136); `app/domain/resumo_quarto.py` (`linhas`) | Disponível no código; depende do deploy da migração 0034 |
| C56 | Chat dentro da ficha, com perguntas prontas montadas só do cadastro aprovado e teto de turnos | L (`exemplo.html`, "chat dentro da ficha em implantação controlada") | `docs/DECISIONS.md` (D139); `app/domain/ficha_chat.py`; `app/web/static/divulgacao/ficha-chat.js` | Disponível no código; em implantação controlada (chave por imobiliária, padrão desligado) |
| C57 | Camada de proteção de dados e textos na entrada (normalização pt-BR e conferência de texto) | L (`index.html`, "Para TI / DPO"), sem alegar certificação | `docs/DECISIONS.md` (D138); `app/domain/normalizacao_ptbr.py`; modo em `app/core/config.py` | Disponível no código; em implantação controlada (modo de observação antes de bloquear) |
| C58 | Planos Básico, Carro-Chefe e Escala com mensalidade fixa de R$ 297, R$ 497 e R$ 897; faixa de carteira indicativa, confirmada na conversa | L (`index.html`, `#planos`) | `docs/DECISIONS.md` (D140, preços aprovados pelo dono); `marketing/content/comercial.json`; nomes em `app/domain/comercial/catalogo_comercial.yaml` (`kit_fisico_politica.planos`) | Compromisso comercial; faixa e espelho em `planos_tabela` pendentes (`docs/PENDENCIAS-HUMANAS.md`) |
| C59 | Passagem consolidada: o cliente fica com o resumo oficial e o link da ficha salvos no WhatsApp; a equipe responde pelo painel ou recebe o resumo pronto no próprio WhatsApp | L (`index.html`, `exemplo.html`), selo "Disponível na próxima versão" para o resumo no WhatsApp da equipe | `docs/DECISIONS.md` (D136, consolidação em dois modos); `app/domain/contexto_linha.py` | Disponível no código; aguardando teste na VPS (o painel, C08/C34, já funciona) |
| C60 | Degradação graciosa: se o chat automático pausar (teto de custo ou falha da IA), fotos, regras e botão do WhatsApp continuam no ar | L (`index.html`, pilar 04; `exemplo.html`) | `docs/DECISIONS.md` (D135, teto com degradação graciosa; D139, "sem JS, a ficha é a mesma"); `app/adapters/llm_orcamento.py` | Disponível no código; em implantação controlada junto com C52/C56 |
| C32 | Ativação no WhatsApp oficial **com resumo objetivo do test-drive** (relatório / resumo executivo pós-test-drive) | L, O, P | `docs/DECISIONS.md:3396` (D119, na `main` desde o PR 71); `app/web/routes_demo.py:209` (`/operador/demo/{link_id}/resumo`); `app/domain/demo_summary.py` | Disponível no código; **confirme o deploy na VPS** antes de divulgar (veja abaixo) |

### Como C32 está marcado no material

- **Vitrine:** desde a D140, só o print 3 do bloco "Veja na prática" de `exemplo.html` leva
  `data-depende="D119"` com o comentário `<!-- [DEPENDE DO DIA 2 / D119] -->` (template
  `content/templates/exemplo.html.j2`); a home não cita mais o resumo do test-drive.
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
| Preço do produto fora da tabela da D140 | Desde a D140 a vitrine mostra só os 3 planos de C58 (R$ 297 / R$ 497 / R$ 897), lidos de `marketing/content/comercial.json`; desconto, condição de fundador sem `condicao_fundador_ativa`, vagas ou preço por conversa continuam fora |
| Que Ficha Web com fotos, QR do quarto, `OK HOJE`, chat na ficha ou resumo semanal "já estão no ar" | C52–C60: código pronto, mas desligado por padrão ou aguardando a VPS; sempre com selo de maturidade (D140) |
| Códigos internos (`D1xx`, `PR-C2`, `DMN-07`, nomes de modo e de chave) no texto visível | Só em comentários, JSON e `docs/`; o portão é `tests/unit/test_site_gerado.py` |
| Que o painel atribui automaticamente os contatos vindos de OLX/ZAP pelo número | Modo Número não carrega origem; só `?src=` e eventos reais do livro contam (D129, C49) |
| Que o assistente "recebe e analisa propostas" ou "negocia lances" | Ele só anota a intenção não vinculante e passa ao corretor (D129, C48) |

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

Também proibido no tom: "IA revolucionária", "garantido", "sem erro", "100% automático",
"blindagem", "100% à prova de falhas", "site acessível" e prazo ou tramitação de projeto de lei
apresentado como obrigação vigente.
