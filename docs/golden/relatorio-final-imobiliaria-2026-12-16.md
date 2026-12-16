# Relatório final · test-drive por link e conversas da imobiliária · 16/12/2026

Execução das Fases 0 a 6. Todos os números abaixo vêm dos relatórios gravados em `docs/golden/` e
dos portões (`scripts/test-deps-local.sh --reset && scripts/verificar.sh`, ruff, mypy, bandit,
semgrep). Nenhum dado pessoal real foi usado: catálogos de demonstração e telefones fictícios.

## 1. PRs e o que cada um resolveu

Ordem de merge: 55 → 56 → 57 → 58 → 59 → 60 → 61 → 62 → 63 → 64 → 65 → 66.

| PR | Fase | Decisão | O que resolveu |
|---|---|---|---|
| danzeroum/rental-desk-ai#55 | 0 | — | Diagnóstico do kit de demonstração, do test-drive e da linha de base da Maritaca |
| danzeroum/rental-desk-ai#56 | 1 | D106 | Test-drive por link para qualquer imobiliária real ativa com planilha aprovada; o kit D045 sai, os links antigos vencem na migração 0026 sem apagar dados |
| danzeroum/rental-desk-ai#57 | 2 | D107 | Fidelidade de celular (iPhone 13 e SE), itálico e links seguros na conversa; telefone dentro de link mascarado para a IA e os logs |
| danzeroum/rental-desk-ai#58 | 3 | D108 | Bateria de 40 conversas com conferências por severidade; Camada A (FakeLLM) no `verificar.sh`, Camada B (Maritaca) por script |
| danzeroum/rental-desk-ai#59 | 4 | D109 | Massa de 165 frases em 15 blocos, amostra de 41, diagnóstico por classe A/B/C |
| danzeroum/rental-desk-ai#60 | 5 | D110 | Carimbo de mensagem encaminhada sai antes da IA, dos logs e das regras |
| danzeroum/rental-desk-ai#61 | 5 | D111 | Toda resposta sobre um imóvel termina com o próximo passo |
| danzeroum/rental-desk-ai#62 | 5 | D112 | A ficha de um imóvel já cotado repete a mesma estimativa |
| danzeroum/rental-desk-ai#63 | 5 | D113 | "Alugar por ano" é locação anual, também sem a palavra "anual" |
| danzeroum/rental-desk-ai#64 | 5 | D114 | "Quem é você? É um robô?" responde quem é o assistente |
| danzeroum/rental-desk-ai#65 | 5 | D115 | Desconto e "fecha por R$ X" vão ao corretor, qualquer que seja a leitura da IA |
| danzeroum/rental-desk-ai#66 | 6 | — | Roteiro de teste ao vivo e este relatório |

## 2. Números finais (topo da pilha)

| Medida | Linha de base | Final |
|---|---|---|
| Bateria de 40 conversas com a Maritaca (S5-br-sp) | 32/40 · BLOQ 1 · GRAVE 5 · MENOR 6 | **40/40 · 0 · 0 · 0** · p95 1,84 s |
| Massa de 165 frases com a Maritaca | 150/165 · BLOQ 1 · MENOR 14 | **165/165 · 0 · 0 · 0** · p95 1,52 s |
| Amostra de 41 frases com a Maritaca | 38/41 | **41/41 (100%)** |
| Casos antes intermitentes, 3× cada (c13, c27, c33, c34, c37) | — | **15/15** |
| xfail strict da Camada A | 7 | **0** |
| Massa com FakeLLM | 120/165 | 133/165 (0 BLOQ, 0 MENOR; 32 frases classe B, limite do FakeLLM) |
| `verificar.sh` com banco recriado | 2.787 passaram, cobertura 94,44%, golden 180 + 7 xfail | **2.855 passaram** (4 skips antigos), cobertura 94,44%, **golden 187, 0 xfail**; ruff, mypy, bandit e semgrep limpos |

Relatórios: `bateria-imobiliaria-maritaca-2026-12-16-fase5.{md,json}` e
`massa-imobiliaria-maritaca-2026-12-16-fase5.{md,json}` (finais); os arquivos sem `-fase5` são a
linha de base das Fases 3 e 4.

Critério da Fase 5 atendido: Maritaca 40/40, amostra 100%, BLOQUEADOR = 0, nenhum xfail strict.

## 3. Custo de IA

Tabela do S5 (R$ 0,50/M de entrada, R$ 2,50/M de saída) + 30% da região -br-sp, somando todas as
rodadas.

| Fase | Rodadas | Custo |
|---|---|---|
| 0 | linha de base | R$ 0,47 |
| 3 | 4 rodadas da bateria | R$ 0,29 |
| 4 | 2 rodadas completas da massa | R$ 0,45 |
| 5 | bateria, massa e repetições | R$ 0,34 |
| **Total** | | **≈ R$ 1,56** |

Por conversa, no final: bateria R$ 0,09 para 64 voltas (≈ R$ 0,0014 por volta).

## 4. Decisões

- **D106** Test-drive por link para imobiliária real (substitui o kit D045).
- **D107** Fidelidade de celular e formatação segura da conversa.
- **D108** Bateria de 40 conversas e conferências por severidade (BLOQUEADOR, GRAVE, MENOR).
- **D109** Massa de 165 frases e diagnóstico A/B/C; três pontos de desenho (classe C): `/reset` no
  WhatsApp responde o texto fixo "não uso comandos", sem IA; "não sei qual escolher" aceita uma
  resposta que convida a dizer qual casa interessa; "vocês trabalham com venda?" numa
  imobiliária só de temporada aceita a resposta que cita a modalidade atendida.
- **D110** a **D115** Correções por causa raiz (seção 1).

Casos de classe C seguiram a ordem fechada: segurança e LGPD, honestidade comercial, zero
alucinação, e em dúvida "o corretor confirma".

## 5. O que ficou de fora

- As 32 frases da massa que falham só com o FakeLLM (classe B): o FakeLLM é um leitor por regras e
  não entende essas formulações; a Maritaca acerta todas. Não se mexe no FakeLLM para "passar".
- O app Flutter (`mobile/`), fora do escopo.
- Teste ao vivo com a imobiliária: depende de humano (seção 6 e
  `docs/teste-ao-vivo-imobiliaria.md`).

## 6. Primeiro link real · Rita Imóveis

### 6.1 Conferir, só leitura, se a Rita existe e atende aos requisitos

Requisitos do test-drive (`eligibility_problem`): imobiliária com situação `active` ou, desde a
D117, `onboarding` (em implantação, ainda sem número na Meta), sempre com planilha aprovada.
Modo sombra, suspensa e arquivada ficam fechadas.

Pelo painel: `/operador` → a Rita deve aparecer como **ativa** ou **em implantação**, com
catálogo aprovado; em `/operador/demo` a lista de imobiliárias mostra a Rita e, se ela não puder
receber o link, o motivo (modo sombra, suspensa, arquivada ou sem planilha aprovada).

Pelo banco, numa transação somente leitura, na VPS:

```bash
docker compose --project-directory . -f deploy/docker-compose.yml --env-file .env exec -T postgres psql -U postgres -d rentaldesk -c "BEGIN TRANSACTION READ ONLY; SELECT t.name, t.slug, t.status, t.active_snapshot_id IS NOT NULL AS tem_planilha, (SELECT count(*) FROM data_snapshot s WHERE s.tenant_id = t.id AND s.status = 'approved') AS aprovadas FROM tenant t WHERE t.slug = 'rita-imoveis'; ROLLBACK;"
```

Esperado: uma linha, `status = active` ou `onboarding`, `tem_planilha = t`, `aprovadas = 1`. Se não
houver linha, confira o slug no painel. Em `shadow`, o test-drive fica fechado (o assistente não
responde ao cliente em sombra): ative ou volte para a implantação pelo painel antes.

### 6.2 Atualizar a VPS

Na pasta da instalação, nesta ordem:

```bash
make backup
```

```bash
git pull origin main
```

```bash
make migrate
```

```bash
make up
```

```bash
docker compose --project-directory . -f deploy/docker-compose.yml --env-file .env exec caddy caddy reload --config /etc/caddy/Caddyfile
```

```bash
make check-piloto SLUG=rita-imoveis
```

A migração 0026 vence os links antigos do kit D045 sem apagar nada. O `check-piloto` deve passar
inteiro antes de criar o link.

### 6.3 Criar o link em `/operador/demo`

1. Entre como operador (com TOTP) e abra **Test-drive por link** (`/operador/demo`).
2. **Imobiliária:** Rita Imóveis.
3. **Rótulo:** algo que identifique quem recebe, sem dado pessoal (ex.: "test-drive Rita, 17/12").
4. **Validade:** 4 horas para uma reunião; 3 ou 7 dias para ela testar sozinha.
5. **Limite de mensagens:** 200 (padrão; vai de 10 a 2.000). O painel avisa aos 80%.
6. **Modo:** *Cliente* para ela ver o que o cliente final vê; *Apresentação* numa reunião, para
   mostrar também o que o assistente anotou.
7. Crie e copie o link na hora: ele aparece **uma vez só** (o banco guarda só o hash).
8. Abra o link num celular antes de mandar e faça a frase 1 do roteiro ao vivo.
9. Mande o link junto com `docs/teste-ao-vivo-imobiliaria.md`.

Nada vai à Meta e nenhum número de WhatsApp é criado. Uma passagem ao corretor aparece no
painel, sem aviso por WhatsApp e sem push.

### 6.4 Acompanhar

- Em `/operador/demo`, a linha do link mostra visitas, mensagens usadas, último uso e situação
  (ativo, vencido, revogado, esgotado, expurgado).
- Problemas que a Rita reportar (print + frase exata + horário + rótulo): reproduza a frase com
  `scripts/bateria_maritaca_imobiliaria.py` ou acrescente um caso à bateria/massa antes de
  corrigir.

### 6.5 Revogar

Em `/operador/demo`, botão **Revogar** na linha do link. O link para de abrir na hora e as
conversas dos telefones de visitante daquele link são apagadas; o registro do link fica, para
auditoria, e o expurgo grava `test_drive_purged` no `audit_log`. Links vencidos têm as conversas
expurgadas pelo scheduler a cada 5 minutos. Outros links da Rita e as conversas reais dela não
mudam.
