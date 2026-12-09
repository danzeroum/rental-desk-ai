# Agenda de visitas (V1.1) — especificação técnica

Decisão: **D085** (`docs/DECISIONS.md`). Decisões do produto de 09/12/2026. Este documento
complementa o `docs/SPEC.md`, que continua a fonte da verdade para o resto do produto.

## 1. Objetivo e escopo

Tirar do corretor o vaivém de horários. O assistente oferece horários livres reais e segura o
escolhido com validade (**pré-agendamento**). Só confirma depois que o corretor aprova.

**Entra na V1.1:**
- Agenda interna por corretor e bloqueio por imóvel.
- Pré-agendamento com validade, passagem ao corretor e confirmação dele por "1" no WhatsApp ou
  pelo painel.
- Confirmação ao cliente, quando a regra do canal permite (seção 6).
- Link de assinatura iCal, só leitura, por corretor.
- Visitas confirmadas do dia no lembrete das 9h da equipe.

**Fica fora da V1.1:**
- Lembrete automático ao cliente: fica para a 1.2, com a D081, porque exige modelo aprovado pela
  Meta e consentimento.
- Sincronia nos dois sentidos com Google e Outlook (OAuth).
- Sinal e Pix.
- Estoque por data (pousada, turismo).
- O assistente confirmar visita sozinho.

## 2. Princípios (CLAUDE.md)

1. **Horário é fato:** vem do banco e do cálculo (`app/domain/agenda.py`), nunca da IA. A IA só
   extrai a intenção ("quero visitar", "pode ser a segunda opção", "quinta de manhã").
2. **Texto com horário só por template**, com data e hora formatadas pelo código.
3. **Multi-tenant:** `resource`, `availability_rule` e `booking` têm `tenant_id` e RLS
   (`tenant_isolation`), cobertos pelos testes de isolamento.
4. **Sem dado pessoal do cliente na agenda.** O agendamento aponta para a conversa e a passagem.
   O iCal mostra imóvel e horário, nunca nome nem telefone.
5. **Toda resposta enviada grava `audit_log`.** Cada mudança de agendamento também gera um evento.

## 3. Modelo de dados (migração 0020, `app/models/agenda.py`)

| Tabela | Para quê | Campos principais |
|---|---|---|
| `resource` | Quem tem agenda (hoje: corretor) | `kind` (`broker`), `member_id` → `tenant_member`, `name`, `active`, `ical_token_hash` |
| `availability_rule` | Turno semanal (`weekly`) ou bloqueio (`block`) | `resource_id` **ou** `property_code` (bloqueio do imóvel), `weekday`/`start_time`/`end_time`, `starts_at`/`ends_at`, `note` curta |
| `booking` | Pré-agendamento e visita | `resource_id`, `property_code`, `conversation_id`, `handoff_id`, `starts_at`/`ends_at`, `status` (`hold` → `confirmed` / `cancelled` / `expired`), `hold_expires_at`, `confirmed_at`/`confirmed_by`, `cancelled_at` |
| `tenant.agenda_config` | Padrões ajustáveis | ver seção 4 |
| `tenant_route` canal `ical` | O link de assinatura acha a imobiliária sem RLS global | `external_id` = hash do token |

**Grade semanal de cada corretor:**
1. linhas `weekly` dele, se existirem;
2. senão, a escala de plantão (`tenant_member.duty_hours`, RF29);
3. senão, o horário dos corretores (`tenant.broker_hours`).

A grade nova não duplica o que já existe.

**Concorrência:** o banco não tem `btree_gist` e o papel dono das migrações não cria extensões.
Por isso não há restrição de exclusão no banco. A gravação do pré-agendamento faz, numa
transação:
1. trava o imóvel primeiro (`pg_advisory_xact_lock(hashtext(tenant || código))`), para todos os
   pedidos do mesmo imóvel entrarem em fila;
2. trava as linhas de todos os corretores candidatos de uma vez, em ordem de id
   (`SELECT … ORDER BY id FOR UPDATE`). Dois pedidos travam na mesma ordem, então não há
   deadlock;
3. relê o ocupado já com as travas; um `hold` vencido não ocupa, mesmo antes de o job passar;
4. grava no primeiro corretor livre na ordem do rodízio, ou devolve "ninguém livre".

Os testes provam isso com pedidos simultâneos: 10 pedidos para o mesmo horário e imóvel geram um
pré-agendamento só; 6 pedidos sem imóvel em comum com 3 corretores geram um por corretor, sem
sobreposição.

## 4. Cálculo de horários livres (`app/domain/agenda.py`, puro)

`free_slots(janelas, ocupado, now, settings)` devolve os horários livres. Para entrar na lista, o
horário:
- começa alinhado ao passo, contado do início do turno, e **estritamente depois** de "agora +
  antecedência". Com o pré-agendamento valendo até "início − antecedência", isso garante ao
  corretor pelo menos um passo (30 min) para confirmar;
- cabe inteiro num turno;
- respeita a antecedência mínima e o horizonte;
- não encosta em nada ocupado, contando a folga de deslocamento antes e depois.

O **ocupado** junta:
- bloqueios do corretor;
- bloqueios do imóvel;
- agendamentos `confirmed`;
- agendamentos `hold` ainda válidos. Um `hold` vencido não ocupa, mesmo antes do job de
  expiração passar.

`offer(slots, 3)` escolhe os horários para o cliente: o primeiro de cada dia, em dias diferentes,
e completa com os seguintes se faltarem dias.

`hold_expiry` define a validade do pré-agendamento: `hold_for` a partir de agora, mas nunca depois
de `início − antecedência`.

**Padrões iniciais** (`agenda.Settings`, ajustáveis em `tenant.agenda_config`; números a
confirmar com a primeira imobiliária):

| Chave | Padrão | Faixa aceita |
|---|---|---|
| `duration_minutes` (duração da visita) | 60 | 15–480 |
| `step_minutes` (passo entre inícios) | 30 | 5–240 |
| `buffer_minutes` (folga de deslocamento) | 0 | 0–240 |
| `min_notice_minutes` (antecedência mínima) | 120 | 0–10080 |
| `horizon_days` (até quantos dias à frente) | 14 | 1–60 |
| `hold_minutes` (validade do pré-agendamento) | 1440 | 10–10080 |

**Corretor do horário:** a oferta junta os horários livres de todos os corretores ativos. Quando
o cliente escolhe, o pré-agendamento vai para um corretor livre naquele horário, na ordem do
rodízio do plantão (`app/domain/rotation.py`). Assim quem confirma é quem vai.

## 5. Fluxo da conversa

1. **Pedido de visita** (`visit`, intenção que já existe). Sem imóvel definido, pergunta qual,
   como hoje. Com imóvel, consulta a agenda.
2. **Oferta** (template): "Tenho estes horários para visitar o LT02: 1) qui 12/12 às 10h,
   2) sex 13/12 às 15h, 3) seg 16/12 às 9h. Qual prefere?". Os horários ficam no estado da
   conversa (`offered_slots`), para "o segundo", "2" ou "sexta" serem lidos pelo código.
3. **Escolha:** grava o `hold` (seção 3) e abre a passagem `visit` ligada ao agendamento.
   - Resposta: "Pré-agendei sua visita para sex 13/12 às 15h. Um corretor confirma em seguida; só
     vale depois dessa confirmação."
   - Se o horário foi ocupado no meio do caminho, oferece de novo.
4. **Sem horário livre no horizonte:** passagem `visit` comum, com o texto atual.
5. **Corretor confirma:**
   - pelo WhatsApp: "1" assume a passagem e, quando ela tem pré-agendamento, também confirma
     (mesmo comando de hoje);
   - pelo painel: botão "Confirmar visita".
   O agendamento vira `confirmed` e o cliente recebe a confirmação (seção 6).
6. **Corretor recusa o horário** (painel, "Outro horário"): o agendamento vira `cancelled` e o
   cliente recebe "O corretor não pode nesse horário" com uma nova oferta.
7. **Pré-agendamento vence sem confirmação** (job de expiração): `expired`. A passagem continua
   aberta e o cliente é avisado, se o canal permitir, de que um corretor vai falar com ele.
8. **Cliente desmarca** ("não vou poder"): `cancelled`, e o corretor vê na passagem.

Todo texto desses passos sai por template, sem IA, e grava `audit_log`.

**Como a escolha é lida (`app/domain/visit_chat.py`, antes da IA):**
- **Posição:** "2", "opção 3", "a 1", "pode ser a segunda", "a terceira opção".
- **Pistas do horário:** dia da semana ("sexta", "na quinta"), "hoje", "amanhã", "dia 11",
  "14/12", hora ("às 15h"), "de manhã" ou "à tarde". Vale quando apontam um horário só.
- **"Segunda" e "quinta" ambíguas:** "a segunda" (com artigo) ou "segunda opção" é a posição;
  "segunda" sozinha, "na segunda" ou "segunda-feira" é o dia, quando há horário oferecido nele.
- **Outro horário:** "nenhum desses", "outro horário" ou "mais tarde" oferecem horários depois
  do último oferecido. Sem mais nenhum, segue a passagem com o texto de "sem horários".
- **Resposta que parece escolha, mas não aponta um horário** (ex.: "sábado" sem horário no
  sábado): pede o número.
- **Qualquer outra mensagem:** o atendimento segue normal e a oferta é descartada. Assim "a
  segunda" volta a ser a segunda casa da busca.
- **Desmarcar:** "desmarcar", "cancelar a visita", "não vou poder ir" ou "não posso ir", com
  pré-agendamento na conversa. "Cancelar minha reserva" continua sendo passagem de cancelamento.

**Quando a agenda vale:**
- **`tenant.agenda_config.enabled`**, desligado por padrão. Quem já atende segue com a passagem
  de sempre até o gestor ligar (o liga e desliga no painel entra na etapa 4).
- **Modo sombra:** nunca segura horário. Responde como passagem, porque o cliente é atendido pela
  equipe nesse modo.
- **Simuladores do painel e do operador:** sem agenda. Conversa simulada não cria
  pré-agendamento de verdade.
- **No ouro:** a interface do motor (`VisitAgenda`) tem implementação em memória (`MemoryAgenda`)
  com a mesma regra de cálculo.

## 6. Confirmação ao cliente, por canal

| Canal | Regra |
|---|---|
| WhatsApp | Dentro da janela de 24 h desde a última mensagem do cliente: o bot envia. Fora dela não pode enviar texto livre (Cloud API); o painel avisa "fora da janela: confirme com o cliente" com o botão do WhatsApp. |
| Telegram | O bot envia (a Bot API não tem janela). |
| Chat do site | A confirmação fica na conversa e aparece se o visitante voltar à página. O corretor fala pelo contato de retorno (D083). |

## 7. Corretor e painel

- **Agenda:** semana por corretor (pré-agendadas e confirmadas). Bloqueios do corretor (folga,
  compromisso) e do imóvel (chave única, inquilino no local), com nota curta.
- **Passagem com visita:** mostra o horário e os botões "Confirmar visita" e "Outro horário".
- **Configurações → Agenda:** os padrões da seção 4.
- **Link de assinatura iCal por corretor:** `GET /agenda/{token}.ics`.
  - O token é aleatório; no banco ficam só o hash e a rota `ical`.
  - O feed traz as visitas confirmadas e as pré-agendadas, estas marcadas como "pré-agendada",
    com imóvel e horário e o link da passagem no painel. Sem nome nem telefone do cliente.
  - "Trocar link" invalida o anterior.
- **Lembrete das 9h:** passa a listar as visitas confirmadas do dia de cada corretor.

## 8. Auditoria e LGPD

- **Eventos:** `booking_held`, `booking_confirmed` (por quem), `booking_cancelled` (por quem:
  cliente ou corretor), `booking_expired`. Levam id do agendamento, imóvel e horário; nada pessoal.
- **Retenção e titular:** o agendamento não guarda dado pessoal. Apagar o titular apaga a
  conversa; o agendamento fica com `conversation_id` nulo, para a agenda do corretor não ganhar
  buracos.
- **iCal:** quem tem o link vê imóvel e horário. Por isso o token é tratado como senha, pode ser
  trocado e nunca aparece em log.

## 9. Interface do motor (preparada para outros segmentos)

O motor conversa com a agenda por três operações:
- `offer_slots(conversa, imóvel) → [Slot]`
- `hold(slot, conversa, imóvel) → booking`
- `release(booking)`

A implementação da V1.1 é por **horário** (visita de N minutos). Barbearia e clínica usam a mesma:
o recurso é o profissional e a duração vem do serviço. Estoque por data (quartos de pousada,
vagas de passeio) é outro formato e terá implementação própria quando houver cliente desse
segmento. A interface só ganha uma segunda implementação quando existir o segundo usuário real (o
candidato natural é o tenant da BuildToValue, M12 do SPEC).

## 10. Etapas de implementação

| Etapa | Entrega | Testes |
|---|---|---|
| 1 ✅ | Modelo de dados (migração 0020, RLS) e cálculo puro | `tests/unit/domain/test_agenda.py`, isolamento em `test_tenant_isolation.py` |
| 2 ✅ | Serviço (`app/workers/agenda.py`): oferecer, segurar (com travas), confirmar, recusar, desmarcar, expirar (job `pre_agendamentos` a cada 5 min) | `tests/integration/test_agenda_service.py`, com pedidos simultâneos |
| 3 ✅ | Conversa: oferta, escolha, desmarcar; templates; estado `offered_slots` (`app/domain/visit_chat.py`, motor) | `tests/unit/domain/test_visit_chat.py`, ouro V01–V07, suíte E2E A27–A28, pipeline em `test_agenda_service.py` |
| 4 | Corretor: "1" confirma, painel (passagem, agenda, bloqueios, configurações), regra da janela de 24 h | integração do painel |
| 5 | Link iCal por corretor | integração (formato, token, sem dado pessoal) |
| 6 | Lembrete das 9h com as visitas | integração |
| 7 | Bateria com IA real (Maritaca) e `verificar.sh` | E2E |

## 11. Pontos a confirmar com a primeira imobiliária

- Os números da seção 4: duração, folga de deslocamento, antecedência e validade do pré-agendamento.
- Se a visita em feriado segue a grade normal (hoje segue; o gestor bloqueia o dia, se quiser).
