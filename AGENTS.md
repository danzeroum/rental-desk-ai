# AGENTS.md — rental-desk-ai

Ponto de entrada para **qualquer agente de código** (Claude Code, Codex, OpenCode e similares).
As regras do projeto estão em `CLAUDE.md` e valem para todos; a fonte da verdade do produto é
`docs/SPEC.md`. Este arquivo diz **em que ordem ler, onde mexer e como provar que está pronto**,
para que dois agentes diferentes, com o mesmo pedido, mexam nos mesmos arquivos.

## 1. Ordem de leitura (sempre esta)

1. `CLAUDE.md` — regras inegociáveis (IA não decide fatos, RLS, LGPD, só API oficial…).
2. `docs/agentes/03-onde-mexer.md` — **tabela de decisão**: pedido → arquivos → testes → docs.
3. `docs/agentes/02-fluxos.md` — o caminho de uma mensagem, função por função.
4. `docs/agentes/01-mapa.md` — o que cada pasta faz e os nomes parecidos que confundem.
5. `docs/agentes/05-glossario.md` — vocabulário (português do produto ↔ nomes no código).
6. `docs/agentes/04-testes.md` — subir dependências, rodar, escrever testes, armadilhas.
7. `docs/agentes/MAPA-GERADO.md` — inventário gerado do código (módulos, rotas, migrações,
   testes, alvos do Makefile). É a referência para "existe arquivo/rota para isso?".
8. Só então `docs/SPEC.md` (requisito RFxx citado) e `docs/DECISIONS.md` (Dxxx citado).

## 2. Regras de trabalho (determinísticas)

- **Não adivinhe.** Se o pedido couber em duas linhas da tabela de `03-onde-mexer.md`, ou em
  nenhuma, pare e pergunte escrevendo `INCOMPLETE_PLAN: <dúvida>` (regra do `CLAUDE.md`).
- **Mexa só no que a linha da tabela manda.** Não renomeie, não reorganize, não "melhore" código
  vizinho. Refatoração só quando o pedido for refatoração.
- **Teste primeiro** nos módulos de domínio (`app/domain/` é puro: sem banco, rede, relógio do
  sistema nem `import` de `app/workers`, `app/web`, `app/models`, `app/adapters`).
- **Texto que o cliente lê** vem de `app/domain/render.py`, `app/domain/notices.py` ou
  `app/domain/messages.py` (template/código). A IA só escreve as duas frases curtas de abertura e
  fechamento da lista, conferidas por `app/domain/validator.py`.
- **Tabela nova de negócio** = coluna `tenant_id` + RLS na migração + o teste genérico
  `tests/integration/test_tenant_isolation.py` passando sem mudar o teste.
- **Coluna nova em `tenant`** precisa de `GRANT UPDATE (<coluna>) ON tenant TO rentaldesk_app` na
  migração (o app só altera colunas liberadas uma a uma).
- **Decisão que não está no SPEC** → nova entrada em `docs/DECISIONS.md` (regra de numeração em
  `03-onde-mexer.md`, seção "Documentação").

## 3. Pronto = verde nesta sequência

```bash
bash scripts/test-deps-local.sh --reset   # banco limpo, como no CI (ou: make test-deps-up)
bash scripts/verificar.sh                 # mesma sequência do CI; para no primeiro erro
```

Sem banco disponível: `bash scripts/verificar.sh --rapido` (lint, mapa, unidade, ouro) — e diga
no relatório que a parte com banco não rodou. Criou/apagou/renomeou módulo, rota, migração ou
teste? Rode `make mapa` e inclua `docs/agentes/MAPA-GERADO.md` no commit.

Depois: `docs/PROGRESS.md` (nova seção no topo), `docs/CHANGELOG.md` (seção "Não lançado") e,
se houve decisão, `docs/DECISIONS.md`.

## 4. Git

- Mensagem de commit em português, no imperativo descritivo do histórico (`git log --oneline`).
- Não faça merge nem push na `main` sem pedido explícito; o padrão é branch própria.
- Nunca commitar `.env`, `ACESSO-LOCAL.md`, `teste-local.log`, `dump.rdb` nem segredos.

## 5. Testar no computador do dono do projeto

O dono quer ver o sistema rodando e entender o que foi construído. Siga `docs/teste-local.md`:

1. Na raiz do repositório: `bash scripts/teste-local.sh` (acrescente `--testes` se o `uv` estiver
   instalado). O script é idempotente: pode rodar de novo.
2. Se um passo falhar, leia `teste-local.log`, explique a causa em português simples e proponha a
   correção. Não altere código do produto para "fazer funcionar" sem perguntar.
3. Ao terminar, mostre o conteúdo de `ACESSO-LOCAL.md` e conduza o roteiro da seção 4 do guia,
   explicando cada tela com as referências de código indicadas.

## Nunca

- Commitar `.env`, `ACESSO-LOCAL.md` ou `teste-local.log` (têm segredos e links de acesso).
- Desativar RLS, a validação de assinatura do webhook ou o validador de respostas.
- Usar WhatsApp Web, QR code, Baileys, Evolution, WAHA ou similares (só a API oficial).
- Mandar dados pessoais (nome, telefone, chat id) para a IA ou para os logs.
- Pular, desligar ou "afrouxar" um teste para ficar verde.
