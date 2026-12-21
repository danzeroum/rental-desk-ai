# Emissor HTTP assinado: `assistente-certo-turismo` → `rental-desk-ai` (D136)

Contrato curto para quem implementa o envio no `assistente-certo-turismo`. Os dois produtos
continuam em repositórios e contêineres separados: esta ponte é só HTTP assinado, sem banco
compartilhado e sem dado pessoal.

## 1. De onde vêm os identificadores

O hóspede toca no cartão do parceiro na página do quarto e chega ao WhatsApp com um resumo
travado que termina em `Origem: <placement>.<vínculo>.<assinatura>`:

- `placement`: 12 hex (a unidade/quarto), vai em `placement_id`;
- `vínculo`: 8 hex (o parceiro curado), vai em `partner_link_id`;
- `assinatura`: 16 hex, HMAC do `rental-desk-ai`. O emissor **não** precisa conferir; a ficha
  `https://<painel>/o/<origem>` só abre com a origem íntegra.

Sem `Origem:` válida na conversa, **não** emita nada: o evento não é atribuível.

## 2. Requisição

```
POST https://<painel>/api/webhooks/atribuicao-turismo
Content-Type: application/json
X-Atribuicao-Timestamp: <segundos Unix do envio>
X-Atribuicao-Assinatura: sha256=<hex do HMAC-SHA256 de "<timestamp>." + corpo bruto>
```

O segredo é `ATRIBUICAO_TURISMO_WEBHOOK_SECRET`, o mesmo valor nos dois lados, entregue fora do
repositório (gerado com `openssl rand -hex 32`). Assine **o corpo exato** que vai no fio. O
timestamp vale por 5 minutos para os dois lados (anti-replay): relógio com NTP.

Corpo (`AtribuicaoTurismoV1`, campos extras são recusados):

| Campo | Tipo | Regra |
|---|---|---|
| `event_id` | texto | `^[A-Za-z0-9_-]{8,64}$`, único por evento, **estável nos reenvios** |
| `placement_id` | texto | `^[0-9a-f]{12}$` |
| `partner_link_id` | texto | `^[0-9a-f]{8}$` |
| `event_type` | texto | `whatsapp_handoff_started` \| `partner_claimed` \| `booking_confirmed` \| `handoff_missed` |
| `occurred_at` | data e hora | ISO 8601 **com fuso**; até 5 min no futuro |
| `trace_id` | texto | `^[A-Za-z0-9_-]{8,64}$`, para cruzar logs |
| `origin_tenant_id` | UUID ou ausente | se mandar, precisa ser a imobiliária do placement |
| `estimated_value_cents` | inteiro ou ausente | centavos (`int`), 0 a 100.000.000; só em `booking_confirmed` faz sentido |

Nunca mande nome, telefone, e-mail, CPF, texto da conversa ou valor em reais com vírgula. O
esquema JSON (Draft 2020-12) sai de `app.domain.atribuicao.json_schema()`.

Exemplo:

```json
{"event_id": "evt_01JH8Z3K9Q", "placement_id": "0123456789ab", "partner_link_id": "89abcdef",
 "event_type": "booking_confirmed", "occurred_at": "2026-12-21T14:59:00-03:00",
 "trace_id": "trc_7f2c9a1e44", "estimated_value_cents": 45000}
```

## 3. Respostas e reenvio

| HTTP | Corpo | O que fazer |
|---|---|---|
| 200 | `{"status": "aplicado"}` | pronto |
| 200 | `{"status": "ja_processado"}` | pronto (reenvio do mesmo `event_id`, sem efeito) |
| 400 | corpo fora do contrato ou `occurred_at` no futuro | corrigir; **não** reenviar igual |
| 401 | assinatura, segredo ou janela de tempo | conferir segredo e relógio; reenviar com timestamp novo |
| 404 | placement ou vínculo desconhecido | descartar (unidade ou parceiro não existem mais) |
| 413 | corpo acima de 8 KB | corrigir |
| 5xx / rede | — | reenviar com espera crescente (1 min, 5 min, 30 min), **mesmo** `event_id` |

## 4. Quando emitir cada evento

- `whatsapp_handoff_started`: a primeira mensagem do hóspede com `Origem:` chegou na linha. Fica
  só no livro (o `rental-desk-ai` já contou o toque no cartão).
- `partner_claimed`: o parceiro assumiu a conversa. Zera a sequência de falhas do vínculo.
- `booking_confirmed`: o parceiro confirmou a reserva; mande `estimated_value_cents` se souber.
- `handoff_missed`: o parceiro não assumiu dentro do SLA combinado. Cada um soma 1 falha seguida;
  no limite do vínculo (padrão 3) o cartão sai da página do quarto até o gestor retomar.

## 5. Obrigações na linha compartilhada (Bug do Mesmo Turista)

A linha do turismo recebe hóspedes de várias hospedagens. A regra de referência, testada no
`rental-desk-ai`, está em `app/domain/contexto_linha.py`:

1. **Origem primeiro:** o contexto ativo (últimas 24 h) do contato vale até ele trocar.
2. Chegou outra `Origem:` com contexto ativo de outra: **uma linha** pedindo a troca explícita
   (`contexto_linha.PERGUNTA`, responder `TROCAR`), sem nome, preço ou data. Sem a confirmação,
   nenhuma tarifa ou regra do novo parceiro é aplicada.
3. Nada de oferta de outra hospedagem ou parceiro que o hóspede não pediu.
4. **Sem disparo frio:** quem abre a janela de 24 h da Meta é o hóspede; fora dela, só modelo
   aprovado e com consentimento. Nada promocional na linha compartilhada.

## 6. Ficha da indicação e modos de passagem

O resumo travado traz `Ficha: https://<painel>/o/<origem>`: hospedagem, parceiro, perfis, faixa
oficial e selo de frescor. Não traz endereço exato, porta ou quarto (D101), Wi-Fi, senha, token
do QR nem dado do hóspede. Por vínculo, o gestor escolhe:

- `whatsapp_externo`: o hóspede vai ao WhatsApp do próprio parceiro (o turismo não participa);
- `painel_takeover`: o hóspede vai à linha do turismo (`ATRIBUICAO_TURISMO_WHATSAPP`), onde o
  parceiro assume pelo painel de lá e o turismo emite os eventos acima.

## 7. Teste local do emissor

```python
import json, time
from app.core.webhook_hmac import assinar

corpo = json.dumps({...}).encode()
ts = str(int(time.time()))
headers = {"X-Atribuicao-Timestamp": ts, "X-Atribuicao-Assinatura": assinar(SEGREDO, ts, corpo)}
```

Cobertura do lado receptor: `tests/integration/test_frescor_atribuicao.py`.
