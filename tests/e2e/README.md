# Suíte E2E — Assistente Certo

Cenários ponta a ponta com **navegador real (Chromium via Playwright)** contra o
**back-end real** (FastAPI + PostgreSQL com RLS + Redis de teste). Tudo roda 100% local;
nenhum tráfego externo é disparado pelos testes.

## Como rodar

```bash
# suíte completa (marca @pytest.mark.e2e)
uv run pytest tests/e2e -q

# um cenário específico
uv run pytest tests/e2e/test_operador_saude.py -k contrato -v
```

Pré-requisitos do ambiente de teste já provisionados pela máquina:
Postgres migrado na porta `55432`, Redis na `56379`, binários do Chromium instalados
(`playwright install chromium`).

## Blocos cobertos

| Bloco | Arquivo | O que valida |
| ----- | ------- | ------------ |
| Formulários/auth | `test_formularios_autenticacao.py` | Login válido/vazios/inválido, senha, TOTP, proteção CSRF |
| Operador | `test_operador_saude.py` | Contrato `operador-saude/1`, telas sem exceções JS, filtros por semáforo |
| Feeds/painel CLI | `test_feeds_painel_cli.py` | Paridade CLI x painel: `check-vrsync`, `vrsync-convert`, ciclo completo, dry-run, idempotência (ETag/304) |
| Disjuntor S4 | `test_feeds_disjuntor_frescor.py` | Queda acima do limiar abre circuito; `--force` exige motivo+ator; override auditável libera; frescor calculado na leitura |
| Telas públicas | `test_telas_publicas.py` | Entrada carrega limpa (idioma, recursos internos, imagens marcadas), erro 404 sem vazamento |

## Decisões de projeto (para quem for mexer)

- **Transporte de feed fake, processo real.** Os comandos de produção rodam intactos;
  apenas o fetch do VRSync é interceptado no processo dedicado (`support/cli_feed.py`),
  apontando `http://127.0.0.1:59999/feed.xml` para XMLs fixos de `tests/fixtures`. O duplo
  honra `ConditionalGet` (ETag): quando o motor devolve o ponteiro salvo, responde 304,
  como qualquer servidor com cache HTTP correto faria.
- **Fixtures locais determinísticos.** `E2E_FEED_FIXTURE_DIR` escolhe a pasta com o XML a
  devolver (um único arquivo por pasta evita ambiguidade entre execuções).
- **Banco fora do laço do servidor.** Preparo de dados roda em helpers síncronos
  (`support/dbops.py`) que criam engine + **laço próprio em thread isolada**; toda sessão
  usa `scoped_session_factory` — é ela que instala `set_config('app.current_tenant_id')`
  e o RLS aceita as escritas do papel app.
- **Identidades novas por execução.** Usuários do navegador ganham sufixo aleatório para
  evitar colisão com TOTP/sessão de jornadas anteriores.
- **Usuário autenticado pela interface.** Login/TOTP acontecem clicando botões reais
(`button.largo`, agora com `type="submit"`); o teclado (Enter) também submete os formulários de autenticação.

## Limitações conhecidas (documentadas para triagem)

- Acessibilidade plena (contraste, navegação por teclado, leitor de tela) tem checagem
  parcial automática (idioma, alt/textos, ausência de stack trace); o restante é uma
  **lista manual** em `relatorios/e2e/RESUMO-E2E.md`.
- Os fixtures de `tests/fixtures/vrsync_n2/*.xml` aderem ao padrão canônico VRSync
  (`ListingDataFeed > Header + Listings > Listing`), incluindo o dialeto completo do
  conversor (`TransactionType`, `<Details>`, `<Location>`), e passam no validador
  independente (`app.importer check-vrsync`). Ao editar um fixture, mantenha sincronizados
  os dois dialetos: campos planos (motor de sincronização/streaming) e esquema canônico
  (`check-vrsync`). `feed_nulos.xml` (sem preço válido) e `feed_vazio.xml` (lote vazio) são
  negativos intencionais e devem continuar reprovando.
- Screenshots são gravados em `relatorios/e2e/screenshots/`; execuções anteriores deixam
  arquivos lá (limpeza manual ocasional).
