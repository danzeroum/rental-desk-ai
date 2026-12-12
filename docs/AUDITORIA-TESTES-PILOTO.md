# Auditoria de testes antes do piloto (PR #51)

Data: 12/12/2026. Base: `main` depois de danzeroum/rental-desk-ai#50 (imagem recebida, D102).
Escopo: entregas de #44 a #50 (app móvel e API `/api/v1/app/*`, push FCM, chat nas Passagens
com SSE, imagem enviada e recebida, endereço privado do imóvel).

O objetivo é dizer, com prova executável, se o sistema está pronto para o piloto. Isso cobre
três frentes:
- o isolamento entre imobiliárias;
- os papéis;
- as regras do WhatsApp e a LGPD.

Cada pilar tem testes deterministas. Nenhum teste chama rede, LLM real ou relógio de parede.

**Regra seguida:** teste que revelou bug virou correção em commit separado. Nenhum teste foi
enfraquecido, pulado ou adaptado para esconder um problema.

## 1. Mapa entregas × testes (antes da bateria)

| Entrega | Já coberto | Lacuna encontrada |
|---|---|---|
| #44–#45 · API do app (D098): login 3 etapas, refresh rotativo, revogação | `test_app_auth.py`, `test_app_contrato.py` | Sair só com o refresh (access vencido) sem teste. Refresh forjado de outra imobiliária sem teste. Remoção levando aparelhos só pelo painel. |
| #46 · Push FCM (D099) | `test_push_delivery.py`, `test_fcm_push.py` | Nenhuma prova de que o payload do push não leva PII numa jornada real. |
| #47 · Chat nas Passagens com SSE (D100) | `test_app_passagens.py`, testes do painel | Corrida entre app e painel ao assumir a mesma passagem não testada. Isolamento das rotas do painel novas só por amostra. |
| #48–#49 · Imagem enviada, endereço (D101) | `test_chat_midia_e_endereco.py`, domínio `media` | `Cache-Control` e PII nos eventos SSE sem prova de ponta a ponta. |
| #50 · Imagem recebida (D102) | `test_midia_recebida.py` (unit e integração) | Queda do canal (5xx, timeout) só no envio de imagem, não no texto. |
| Transversal | `test_tenant_isolation.py`, `test_app_isolamento.py`, `test_check_isolation.py` | Matriz completa de rotas × outra imobiliária. Entradas hostis (byte nulo, JSON quebrado). Escada de migrações até 0022 com FORCE RLS. Paridade das rotas do cliente Flutter com a API. |

## 2. Matriz dos 7 pilares

| Pilar | Arquivo | O que prova |
|---|---|---|
| 1 · Segurança, RLS, RBAC, CSRF | `test_bateria_seguranca.py` (4) | **Isolamento:** toda rota do app e do painel com id da imobiliária B, chamada por A, responde 403/404 (ou 303 para fora da conversa). O estado de B segue intacto: passagem, mensagens, bloqueios, equipe, mídia, aparelhos, contato. **Credenciais:** Bearer não abre o painel e o cookie do painel não abre a API. **Papéis:** corretor recebe 403 `FORBIDDEN` nas rotas de gestor. |
| 2 · Jornadas ponta a ponta | `test_bateria_jornadas.py` (2) | **Corrida:** app e painel assumem ao mesmo tempo, em 3 rodadas; só um vence (200 + 409) e há um único evento de auditoria. **Janela:** depois de 24 h, 422 `WHATSAPP_WINDOW_EXPIRED`. **PARAR:** depois dele, 409 no app, o painel sem campo de texto e o template recusado. |
| 3 · Estados, sessão e aparelho | `test_bateria_sessoes.py` (8) + `test_app_passagens.py` (estados do tenant, já existia) | Sair só com o refresh revoga a família. Refresh desconhecido ou malformado: 204 silencioso, sem efeito. Refresh forjado com o segredo de B e o prefixo de A não derruba B. Logout com access válido ignora o refresh do corpo. Removido da equipe perde sessões e aparelhos (sem push). |
| 4 · LGPD | `test_bateria_lgpd.py` (1) | Jornada inteira com nome, telefone e CPF reais: nenhum aparece em logs, eventos SSE (chaves numa lista permitida), payload de push ou `audit_log`. A imagem é servida com `private, no-store`. (O EXIF já é provado em `test_chat_midia_e_endereco.py` e `test_midia_recebida.py`.) |
| 5 · Resiliência | `test_bateria_resiliencia.py` (5) | **Canal fora do ar** (5xx, timeout, recusa): nunca 500; uma linha de saída com status `failed`, sem o telefone no erro. **Entradas hostis** recebem 4xx, nunca 500: texto de 100 mil caracteres, byte nulo, tipos errados, JSON quebrado, bytes inválidos, injeção na busca. **Migrações:** descer até 0022 e voltar mantém RLS + FORCE + política em toda tabela com `tenant_id` e preserva os dados. O único papel com BYPASSRLS é `rentaldesk_ops`. |
| 6 · Contrato e paridade | `test_app_contrato.py` (+2), `flutter test`, `make app-smoke` | Cada chamada do `HttpAppApi` (Flutter) existe na API com o mesmo verbo; o parser é conferido contra genéricos e atalhos. O contrato documentado já era conferido nos dois sentidos. |
| 7 · Portões estáticos | `make lint`, bandit, semgrep, `pip-audit --strict`, `make mapa --check` | ruff + mypy limpos. Sem achados de SAST. Nenhuma vulnerabilidade conhecida nas dependências de produção. |

## 3. Números

**Testes do backend** (`tests/unit`, `tests/integration` e `tests/system`; o conjunto de ouro
roda à parte):

| Momento | Testes |
|---|---|
| Antes, `main` depois de #50 | 2602 passando, 2 pulados |
| Depois | 2626 (+24), 2 pulados, 0 falhas |

Os 24 novos vêm desta bateria:
- 12 dos pilares 1, 2, 4 e 5;
- 8 do pilar 3 (sessões);
- 2 do pilar 6 (paridade Flutter);
- 2 do byte nulo.

**Testes do Flutter:** 252, inalterados (o PR não mexe no app). `flutter test --coverage` dá
90,2% (4044 de 4483 linhas).

**Cobertura do backend** (linhas, `pytest --cov`):

| Medição | Total |
|---|---|
| Antes: sem `greenlet` e sem a bateria | 92,3% de 19.583 instruções |
| Depois: com `greenlet` e com a bateria | 94,3% de 19.590 instruções |

A maior parte do ganho vem de medir certo (bug 2 abaixo). A bateria acrescenta a cobertura das
rotas e dos caminhos de erro.

**Módulos das entregas #44–#50:**

| Módulo | Antes | Depois | Linhas ainda descobertas (amostra) |
|---|---|---|---|
| `api/app/sessions.py` | 72,4% | 86,7%¹ | rotação com corrida e família já revogada |
| `api/app/auth.py` | 90,8% | 93,0% | troca de dono do aparelho |
| `api/app/catalogo.py` | 92,7% | 99,2% | — |
| `api/app/gestao.py` | 98,2% | 100% | — |
| `api/app/passagens.py` | 97,6% | 99,2% | — |
| `api/app/agenda.py` | 93,1% | 97,2% | — |
| `api/app/stream.py` | 100% | 100% | — |
| `workers/app_push.py` | 89,4% | 94,1% | erro de credencial do FCM |
| `workers/conversation_desk.py` | 89,2% | 90,9% | ramos de corrida em reatribuir |
| `workers/inbound_media.py` | 91,1% | 91,1% | falha de armazenamento no meio do download |
| `workers/media_purge.py` | 77,8% | 77,8% → **98,9%**² | só o ramo "rodada sem nada expurgado" do log final |
| `adapters/media_storage.py` | 83,3% | 83,3% → **100%**² | — |
| `api/webchat.py` | 93,2% | 96,2% | — |
| `web/routes_conversa.py` | 96,2% | 96,7% | — |

¹ Medido antes dos 8 testes de sessão. `logout_refresh` (linhas 154–169) passou a ser coberto
por `test_bateria_sessoes.py`. Depois do PR de fechamento (seção 7), `api/app/sessions.py` está
em **100%**.

² Depois do PR de fechamento (seção 7). Os testes de disco que falha revelaram três bugs reais
(seção 7), que foram corrigidos.

## 4. Bugs encontrados

1. **Byte nulo no texto derrubava a requisição (500).**
   - Um texto com `\x00` enviado pelo app ou pelo painel chegava ao Postgres, que recusa NUL em
     `text`. O resultado era um 500 sem mensagem.
   - O mesmo valia para a legenda da imagem e para o texto do cliente vindo do WhatsApp e do
     Telegram. Esse caso derrubaria o processamento da mensagem no worker.
   - Correção em commit próprio:
     - a equipe recebe 422 com "A mensagem tem um caractere inválido. Apague e escreva de
       novo.";
     - no texto do cliente, o caractere é removido.
   - Testes: `tests/unit/test_entrada_nul.py` e a entrada hostil do pilar 5.
2. **A cobertura medida era menor que a real.**
   - O SQLAlchemy assíncrono troca de greenlet a cada consulta. Sem
     `concurrency = ["greenlet", "thread"]`, o coverage perdia as linhas depois de cada
     `await session...`.
   - Exemplo: `api/app/sessions.py` aparecia com 66% e, com os mesmos testes, tem 84%.
   - Corrigido no `pyproject.toml`. Isso não muda o comportamento do produto, mas mudava a
     leitura de risco.
3. **Colisão de telefone no auxiliar de teste** (achado na preparação, em #50).
   - O `create_chat` sorteava 3 dígitos. Numa suíte longa, dois contatos podiam receber o mesmo
     telefone, o que gerava um `UniqueViolation` intermitente.
   - Trocado por um contador. Não era bug do produto, mas gerava falhas intermitentes que
     escondem falhas reais.

## 5. Riscos residuais

- ~~**Revogar sessões pelo gestor mantém os aparelhos.**~~ **Resolvido (D103, seção 7).**
  Encerrar as sessões (app ou painel) apaga os aparelhos de push da pessoa naquela imobiliária.
  O replay do refresh e a saída da última sessão apagam os que sobram.
- ~~**Ramos de erro de disco de `media_purge`/`media_storage` sem teste.**~~ **Resolvido
  (D103, seção 7)**, com três bugs corrigidos.
- **Envio de imagem pela equipe com disco cheio** responde com erro genérico. O contrato do app
  não tem um código "armazenamento indisponível". Nada fica gravado pela metade (sem `.tmp`, sem
  mensagem), então a equipe pode tentar de novo. Recomendação: código próprio num PR de contrato.
- **iOS sem execução no CI desta conta.** O workflow do macOS depende de permissão e
  assinatura. O app foi validado em Android (JDK 21), em testes de widget e no `app-smoke`
  contra a API real.
- **FCM real e Cloud API real** só com as contas do piloto. Aqui os testes usam fakes com o
  mesmo contrato, e o `check-piloto` confere a configuração no servidor do piloto.
- **Cobertura do Flutter (90,2%).**
  - Abaixo da média ficam os adaptadores de plataforma: `photo_picker.dart` (0%),
    `secure_store.dart` (46%) e `push_fcm.dart` (61%).
  - Eles dependem de plugins nativos e são exercitados no aparelho, não em `flutter test`.
  - As rotas do `HttpAppApi` (58% de linhas) passam a ter paridade garantida pelo pilar 6.
- **Carga:** fora do escopo desta bateria (veja `docs/carga.md`).

## 6. Veredito

**PRONTO para o piloto.**

O isolamento entre imobiliárias, os papéis, as regras do WhatsApp (janela, PARAR) e a ausência
de PII foram provados em todas as rotas das entregas #44–#50.

O único bug de produto achado (byte nulo → 500) está corrigido e coberto.

Os riscos residuais acima dependem de contas externas (FCM, Cloud API, Apple) ou são decisões de
produto já registradas, não defeitos.

## 7. Fechamento dos riscos de código (PR de fechamento, D103)

Base: `main` em `870cc39` (depois de danzeroum/rental-desk-ai#52). Sem migração nova.

**Revogação com aparelhos.**
- Um serviço único, `AppSessionService.revoke_user`, atende o app e o painel. Ele revoga as
  sessões e apaga os `app_device` de `(tenant_id, user_id)` sob FORCE RLS, com filtro explícito
  de `tenant_id`.
- O painel ganhou o botão "Encerrar sessões do app…". O "Remover" do painel passou a fazer o
  mesmo que o do app.
- Prova em `tests/integration/test_revogacao_aparelhos.py` (11 testes):
  - o push não sai mais para quem foi encerrado;
  - a pessoa em duas imobiliárias mantém B intacta;
  - o replay com e sem outra sessão viva;
  - a última saída limpa os órfãos;
  - o novo login registra o aparelho e volta a receber push;
  - trilha e logs só com a contagem, sem token, hash ou PII.

**Bugs reais achados e corrigidos.**
1. **Remover pelo painel não encerrava as sessões do app.** Pelo app, encerrava.
2. **Renovar o token de quem saiu da equipe desfazia a revogação.** O `raise` acontecia dentro
   da transação.
3. **`media_purge`: um `PermissionError` ou `OSError` num arquivo derrubava a rodada.**
   - Caía a transação da imobiliária inteira e o laço de todas as imobiliárias.
   - Agora a imagem que falhou não recebe `purged_at` e volta na próxima rodada.
   - As demais imagens e imobiliárias seguem.
4. **`media_storage`: escrita com disco cheio ou sem permissão deixava `.tmp` órfão.** E um erro
   de E/S na leitura virava 500.
   - Agora vira `MediaStorageIOError`, com mensagem e log sem caminho.
   - A imagem pedida responde 404.

**Testes do disco que falha:**
- `tests/unit/test_media_storage_resiliencia.py` (24);
- `tests/integration/test_media_purge_resiliencia.py` (10).

Esses 34 testes cobrem `ENOSPC`, `EACCES` e `EIO` na escrita, no rename e no mkdir, além da
leitura, da exclusão idempotente, das chaves hostis, do lote com falha no meio, de uma
imobiliária com erro, do caso vazio, do prazo de 90 dias, do RLS e da remoção do titular.
Dezesseis deles falham no código anterior. Na revogação, 10 dos 11 falham.

**Números depois do fechamento:**

| Medição | Antes (#52) | Depois |
|---|---|---|
| Testes do backend | 2626 | 2671 (+45), 2 pulados, 0 falhas |
| Testes do Flutter | 281 | 286 (+5) |
| Cobertura do backend | 94,3% | 94,6% (19.660 instruções) |
| `api/app/sessions.py` | 86,7% | 100% |
| `adapters/media_storage.py` | 83,3% | 100% |
| `workers/media_purge.py` | 77,8% | 98,9% |

**Portões:** `make lint`, pip-audit, bandit, semgrep, `make mapa`, `flutter analyze`,
`flutter test` e `make app-smoke` verdes.

**Veredito mantido: PRONTO para o piloto.** Os riscos que restam dependem de contas externas
(FCM, Cloud API, Apple) ou são de contrato (código para "armazenamento indisponível").
