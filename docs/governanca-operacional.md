# Governança operacional (Fase 1, D121–D124)

Como o operador mantém o serviço confiável, rastreável e restaurável. É o manual de rotina.
Os comandos detalhados ficam no [runbook](runbook.md). Nada aqui sobe serviço novo: Prometheus,
Grafana, Loki, PgBouncer, Stripe, Kubernetes e a separação física das verticais estão **fora**
desta fase. Eles só aparecem na matriz de gatilhos do fim deste documento.

## 1. Monitoramento externo do `/health`

- **O que:** `GET https://<DOMAIN>/health` (Postgres e Redis; 200 = ok, 503 = algum falhou)
  e `GET https://<DOMAIN>/health/live` (só o processo). Código em `app/api/health.py`.
- **De onde:** de um serviço **fora da VPS** (UptimeRobot, Better Stack, Healthchecks.io,
  Uptime Kuma noutra máquina). Monitor dentro da VPS cai junto com ela e não avisa ninguém.
- **Frequência:** a cada 1 a 3 minutos, com tempo limite de 10 s.
- **Alerta:** depois de 2 falhas seguidas, por e-mail e por um canal de celular (push, SMS ou
  Telegram) do operador. O alerta **não** pode depender do SMTP da própria VPS.
- **Conferir o alerta:** no Game Day (seção 4), pause o `app` e veja o aviso chegar.
- Painel por dentro: `/operador/saude` (D122) mostra Postgres, Redis, versão (`APP_GIT_SHA`)
  e o semáforo por imobiliária. Ele complementa o monitor externo e não o substitui.

## 2. Custódia e rotação de chaves

Todas as chaves e segredos do `.env.example`. "Onde fica" é o `.env` da VPS (modo 600, fora do
Git), salvo quando a linha diz outra coisa. **Guarda fora da VPS** é uma cópia num cofre de
senhas do operador (Bitwarden, 1Password ou similar). Sem essa cópia, perder a VPS significa
perder a chave.

| Chave | Para que serve | Guarda fora da VPS | Rotação | Como rodar |
|---|---|---|---|---|
| `SECRET_KEY` | sessões e tokens do painel | sim | anual ou no incidente | trocar e reiniciar; todos entram de novo |
| `POSTGRES_PASSWORD` | superusuário (só backup) | sim | anual | `ALTER ROLE postgres PASSWORD` + `.env` + `make up` |
| `DB_OWNER_PASSWORD` | migrações | sim | anual | `ALTER ROLE rentaldesk_owner` + `.env` |
| `DB_APP_PASSWORD` | caminho de requisição (sem BYPASSRLS) | sim | anual | `ALTER ROLE rentaldesk_app` + `.env` + `make up` |
| `DB_OPS_PASSWORD` | tarefas globais do operador | sim | anual | `ALTER ROLE rentaldesk_ops` + `.env` + `make up` |
| `REDIS_PASSWORD` | fila e limites | sim | anual | `.env` + `make up` (a fila esvazia em segundos) |
| `DATA_ENCRYPTION_KEYS` | segredos cifrados no banco (D022) | **sim, obrigatório** | anual | `k2:<nova>,k1:<antiga>`; reiniciar; manter a antiga até recifrar |
| `WHATSAPP_APP_SECRET` | assinatura do webhook | no painel da Meta | quando a Meta pedir ou no incidente | gerar na Meta, `.env`, reiniciar |
| `WHATSAPP_VERIFY_TOKEN` | desafio do webhook | sim | no incidente | `.env` + reconfigurar o webhook na Meta |
| `DEMO_WHATSAPP_TOKEN` | `make seed-demo` (só no shell) | não guardar | a cada uso | variável do shell, nunca no `.env` |
| `TRANSCRIBER_API_KEY` | transcrição de áudio | no painel do provedor | semestral | gerar nova, `.env`, reiniciar, revogar a velha |
| `LLM_API_KEY` | extração e frases | no painel do provedor | semestral | idem |
| `APP_JWT_SECRET` | tokens do app móvel (D098) | sim | anual | trocar e reiniciar; o app pede login de novo |
| `FCM_CREDENTIALS_FILE` | push (D099); arquivo em `PUSH_SECRETS_DIR` | no console do Firebase | anual | nova chave da conta de serviço, trocar o arquivo, revogar a velha |
| `SMTP_PASSWORD` | e-mails do sistema | no painel do provedor | anual | idem |
| `BACKUP_PASSPHRASE` | cifra dos backups (gpg) | **sim, obrigatório** | anual | nova frase vale para os próximos; **guarde as antigas** enquanto houver backup cifrado com elas |
| `BACKUP_S3_ACCESS_KEY` / `BACKUP_S3_SECRET_KEY` | cópia externa | no painel do S3 | anual | chave nova só com escrita no bucket; revogar a velha |
| `GOOGLE_SERVICE_ACCOUNT_JSON` | planilha Google (RF27) | no Google Cloud | anual | nova chave da conta de serviço; revogar a velha |
| `GOOGLE_OAUTH_CLIENT_SECRET` | Google Agenda (D089) | no Google Cloud | anual | gerar segredo novo no cliente OAuth; `.env`; reiniciar |
| *(futura)* chave do checkpoint Merkle | assinatura dos checkpoints e do arquivo frio do `audit_log` | **sim, fora da VPS** | anual, com sobreposição | ainda não existe; quando existir, a pública vai junto com cada arquivo frio |

Segredos por imobiliária (token do bot do Telegram, token de feed, credenciais de calendário)
ficam cifrados no banco com `DATA_ENCRYPTION_KEYS`. Nenhuma tela, JSON, log ou comando mostra
segredo, hash de senha ou URL de feed com `?token=`.

## 3. Retenção: dois relógios

Corrente longa não quer dizer nome circulando. A trilha guarda o fato (evento, hash, papel),
não a pessoa.

| Registro | Relógio começa em | Quente (no banco) | Frio | Depois |
|---|---|---|---|---|
| `audit_log` (hash encadeado, append-only) | `created_at` do evento | 12 meses | arquivo assinado até 5 anos | descarte do arquivo frio |
| `decision_ledger` (D123: uma linha por turno respondido) | `created_at` da linha | `DECISION_LEDGER_RETENTION_DAYS` (padrão 180; aceita 30 a 365; recomendado 90 a 180) | não tem | expurgo automático em lotes |

- O `audit_log` não guarda telefone, nome nem texto de cliente nas chaves da trilha. A
  eliminação de titular apaga a pessoa nas tabelas de negócio e a corrente continua íntegra.
- O `decision_ledger` só tem categorias, números, códigos de imóvel do catálogo e hash do
  catálogo. Nunca tem telefone, nome, e-mail, CPF, Pix, IP, texto livre, endereço ou CEP
  privado (D101).
- `.env.example` traz `DECISION_LEDGER_ENABLED=false`. **Produção liga com `true`.**
- O arquivo frio do `audit_log` e a assinatura por checkpoint Merkle são da Fase 2. Hoje os
  12 meses quentes valem como piso: nada é apagado do `audit_log` (append-only por gatilho).

## 4. Game Day trimestral

Um sábado de manhã por trimestre, cerca de 45 minutos, com o registro numa planilha (data,
quem, tempo de cada passo, o que falhou).

1. **Pausa e contingência (10 min):**
   - pause uma imobiliária de teste (Saúde → pausar);
   - confira que o assistente para e que a mensagem de contingência sai;
   - retome e confira que volta a responder.
2. **Revogação de emergência (10 min):**
   - revogue um link de test-drive ativo (`/operador/test-drive`) e confira que ele para;
   - troque o `WHATSAPP_VERIFY_TOKEN` de uma instância de homologação (ou só simule) e
     cronometre;
   - confira que o monitor externo da seção 1 alertou quando o `app` foi parado.
3. **Restauração isolada (20 min):** rode `make test-restore` com o backup real mais recente.
   Anote o **RPO observado** (idade do backup) e o **RTO observado** (tempo da restauração)
   que o comando imprime. Meta: RPO ≤ 24 h e RTO ≤ 30 min.
4. **Corrente de auditoria (5 min):** rode
   `docker compose ... exec -T scheduler python -m app.cli verify-audit-chain --json`.
   O resultado esperado é `ok: true` (saída 0).

O que falhar vira item no `docs/PROGRESS.md`, com dono e data.

## 5. Matriz de gatilhos para as Fases 2 e 3

Medir antes de mudar. Cada linha diz quando agir e qual é o passo seguinte. Nada disso entra
na Fase 1.

| Sinal (média de 15 min, pico em dia útil) | Amarelo: planejar | Vermelho: agir |
|---|---|---|
| RAM da VPS | > 70% | > 85% |
| CPU da VPS | > 70% | > 85% |
| Disco | > 65% | > 80% |
| Conexões do Postgres / `max_connections` | > 60% | > 80% |
| P95 da resposta do painel e do webhook | > 200 ms | > 500 ms |
| Espera na fila do Redis (debounce → início do turno) | > 5 s | > 15 s |
| Taxa de erro do LLM (timeout, indisponível, JSON inválido) | > 3% | > 10% |

**Pré-separação (primeiro passo, ainda na mesma VPS):**
- cotas por contêiner (`mem_limit` e `cpus` no compose) para `rental-desk-ai` e
  `assistente-certo-turismo`;
- `WORKER_CONCURRENCY` e `DB_POOL_SIZE` ajustados;
- PgBouncer **só** se a linha de conexões ficar vermelha.

**Separação física das verticais** (VPS ou banco próprio para cada uma) só quando houver pelo
menos um destes:
1. disputa de recurso medida: uma vertical leva a outra ao amarelo nesta matriz;
2. incidente cruzado real: falha ou deploy de uma derrubou a outra;
3. pipelines divergentes: versões, migrações ou janelas de deploy que não convivem mais;
4. SLA diferenciado vendido a um cliente de uma das verticais.

Métricas de consumo (turnos, fallback, handoff, tokens) saem do `decision_ledger` no Cockpit
(D124). Não há uma segunda instrumentação.
