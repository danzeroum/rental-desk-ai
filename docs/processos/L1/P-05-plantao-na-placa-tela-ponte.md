# P-05 · Plantão na placa (link curto, tela-ponte e QR A4)

## 1. Cabeçalho

**Status real:** `em_producao` · **Departamento:** produto · **Gatilho:** o interessado escaneia
o QR da placa A4, da ficha PDF ou toca no link `/i/{slug}/{ref}` de um post · **Saída:** WhatsApp
aberto já com a referência do imóvel; o atendimento segue em P-02.

**Evolução (D131), Kit Físico em lote:** depois do pagamento do plano, a operação ativa a cota
(CLI `ativar-plano`). O gestor escolhe em **Meu Kit Físico** os imóveis aprovados (P-01), com
débito atômico da cota, informa a sede e confirma (trava). A operação baixa o PDF vetorial do lote
e o romaneio A4, sem rua, número ou CEP de imóvel, e o envelope segue a fila "Expedição Correios".
Cada adesivo `PREFIXO-NNN` aponta para `/a/{slug}/{código}`: pareado, vai à tela-ponte com
`?src=placa`; sem par, mostra o WhatsApp do atendimento.

**Evolução (D135), modo `unidade_quarto`:** além da fachada (D129), a imobiliária cadastra em
**QR do quarto** cada quarto ou apartamento com um token aleatório impresso no QR
(`/a/{slug}/{token}`). A página do quarto mostra Wi-Fi (copiar), horário de check-out, regras da
casa, a recepção no WhatsApp e até 3 parceiros curados, cada um com 3 travas (ativo, frescor de
24 h pela DMN-07 e pausa automática por SLA de passagens perdidas). Textos do parceiro passam pela
DMN-08 (fail-closed). A telemetria separa Utilidade (Wi-Fi, regras, recepção) de Descoberta
(parceiros), sem IP bruto nem cookie, com deduplicação de 30 min por sal diário.

**Evolução (D136), ponte com o turismo:** o frescor do parceiro chega sem atrito (iCal a cada
15 min ou `OK HOJE`/`AGENDA OK <n>` no WhatsApp, sem LLM). Ao tocar no cartão, o hóspede leva um
resumo travado com o link da ficha da indicação (`/o/{origem}`, sem endereço, porta ou Wi-Fi) para
o WhatsApp do parceiro (`whatsapp_externo`) ou para a linha do turismo (`painel_takeover`). O
`assistente-certo-turismo` devolve `partner_claimed`, `booking_confirmed`, `handoff_missed` e
`whatsapp_handoff_started` pelo webhook assinado `POST /api/webhooks/atribuicao-turismo`
(contrato em `docs/integracao/emissor-atribuicao-turismo.md`), que alimenta a 3ª trava (SLA) e o
resumo semanal de 4 linhas (escaneamentos, alívio na recepção, descoberta local, resultado
atribuído).

**Evolução (D137), Ficha Web com fotos:** com o modo da imobiliária em `galeria` (só a operação
liga, pela CLI `definir-ficha-web`), a Tela-Ponte ganha até 8 fotos enviadas pelo gestor no painel
(reduzidas e regravadas sem EXIF/GPS, servidas em `/m/...` com cache `immutable`), `og:image`
próprio em JPEG 1200 x 630 e o selo de agenda por anúncio (DMN-07: "Agenda conferida nas últimas
24 h" ou "Sob consulta — confirmar com a equipe", mantendo o preço de referência do catálogo, as
características e o botão de atendimento humano). Com o modo `off`, a página é a da D129.

**Evolução (D139), chat embutido:** com o modo `galeria_chat`, a ficha ganha a seção "Dúvidas
sobre este imóvel" (rotas `/i/{slug}/{ref}/chat/*`, mesma origem, sem CORS). Os chips respondem do
cadastro aprovado, sem IA e sem preço, data ou endereço. A pergunta livre entra no atendimento pelo
canal `web`, com o imóvel em foco, sob o `session_ref` assinado de 24 h. Após 12 mensagens
digitadas, ou com o teto de custo atingido, o chat convida para o WhatsApp; a ficha, as fotos e o
CTA nunca dependem dele. Em `off` ou `galeria`, toda rota do chat é 404.

## 2. Atores

Interessado (rua, grupo social) · Sistema (rota pública, tela-ponte, contador anônimo) · Gestor ou
corretor (gera a placa em P-06) · Externo (Meta Cloud API, prévia de link das redes).

## 3. Fluxo

```mermaid
flowchart LR
  subgraph I["Interessado"]
    Q(("Escaneia QR<br/>ou toca no link"))
  end
  subgraph S["Sistema"]
    L{"Limite por IP<br/>(60/min)"} -->|ok| R["[Automática Síncrona]<br/>resolve slug + ref"]
    L -->|estourou| X429(("429 + Retry-After"))
    R --> D{"[Regra DMN]<br/>DMN-04"}
    D -->|ativo| P["Tela-ponte sem formulário<br/>Open Graph do imóvel"] --> W(("WhatsApp com a REF"))
    D -->|retirado| FB["Fallback: até 3 semelhantes"] --> W
    D -->|"fora de serviço / inexistente"| N(("404 igual para todos"))
    P -.-> C["Contador anônimo por origem ?src="]
  end
  Q --> L
  W --> P02(("P-02 Atendimento"))
```

## 4. Orquestração e tolerância a falhas

Rota pública e síncrona; nenhum HTTP externo na renderização. Sem cookie, formulário ou script
(CSP `default-src 'none'`), `X-Robots-Tag: noindex, nofollow`. Contador e limite são fail-open
(Redis ou banco do contador fora do ar não derrubam a placa). O slug é imutável no banco porque o
link vai impresso. O link não é consentimento para mensagem ativa.

## 5. Regras acionadas

[DMN-04](../L2/DMN-04-roteamento-link-placa-fallback.md) · D101 (só bairro e atributos aprovados) ·
[DMN-07](../L2/DMN-07-frescor-disponibilidade-24h.md) e
[DMN-08](../L2/DMN-08-seguranca-perfil-sensivel-fail-closed.md) no modo `unidade_quarto` (D135);
fontes do frescor e SLA pela ponte assinada com o turismo (D136); DMN-07 por anúncio na Ficha Web
(D137); chips só do cadastro aprovado, teto de 12 turnos e alerta de custo a 70% no chat da ficha
(D139).

## 6. KPIs

Visitas de pessoas e cliques no WhatsApp e no site por origem (placa, redes sociais, ficha PDF,
bio, portal, direto), visitas de imóvel retirado e prévias de link à parte, em `/painel/atividade`.
Com o chat (D139): galeria deslizada, chips usados e cliques no WhatsApp a partir do chat, só de
gente e sem DNT/GPC.

## 7. Exceções e rastreabilidade

- Código: `app/web/routes_share.py`, `app/workers/sharing.py`, `app/domain/sharing.py`,
  `app/models/sharing.py`, `app/web/templates/public/tela_ponte.html`,
  `migrations/versions/20261220_0029_divulgacao_do_imovel.py`, `scripts/gerar_og_imovel.mjs`.
- Testes: `tests/unit/test_sharing.py`, `tests/integration/test_tela_ponte.py`.
- Kit Físico (D131): `app/domain/kit_fisico.py`, `app/domain/kit_pedido.py`,
  `app/workers/kit_fisico.py`, `app/models/kit_fisico.py`, `app/web/routes_kit.py`,
  `app/web/routes_adesivo.py`, `app/web/templates/panel/kit.html`,
  `migrations/versions/20261223_0032_kit_fisico.py`; testes `tests/unit/test_kit_fisico.py`,
  `tests/integration/test_kit_fisico.py`.
- Modo `unidade_quarto` (D135): `app/domain/unidade_quarto.py`, `app/domain/curadoria.py`,
  `app/domain/telemetria_qr.py`, `app/workers/unidade_quarto.py`, `app/web/routes_unidades.py`,
  `app/web/templates/public/unidade_quarto.html`,
  `migrations/versions/20261224_0033_unidade_quarto.py`; testes
  `tests/unit/test_unidade_quarto_dominio.py`, `tests/integration/test_unidade_quarto.py`.
- Ponte com o turismo (D136): `app/domain/atribuicao.py`, `app/domain/frescor_comando.py`,
  `app/domain/contexto_linha.py`, `app/domain/resumo_quarto.py`, `app/api/atribuicao_webhook.py`,
  `app/workers/atribuicao.py`, `app/workers/frescor_parceiro.py`, `app/workers/resumo_quarto.py`,
  `app/web/templates/public/ficha_origem.html`,
  `migrations/versions/20261225_0034_frescor_atribuicao.py`; testes
  `tests/unit/test_frescor_atribuicao_dominio.py`, `tests/integration/test_frescor_atribuicao.py`.
- Ficha Web com fotos (D137): `app/domain/ficha_midia.py`, `app/domain/ficha_frescor.py`,
  `app/domain/ficha_web.py`, `app/workers/ficha_web.py`, `app/adapters/ficha_storage.py`,
  `app/web/routes_ficha_fotos.py`, `app/web/templates/panel/ficha_fotos.html`,
  `migrations/versions/20261226_0035_ficha_web_fotos.py`; testes
  `tests/unit/test_ficha_web_dominio.py`, `tests/integration/test_ficha_web.py`.
- Chat embutido (D139): `app/domain/session_ref.py`, `app/domain/ficha_chips.py`,
  `app/domain/ficha_chat.py`, `app/workers/ficha_chat.py`, `app/web/routes_ficha_chat.py`,
  `app/web/static/divulgacao/ficha-chat.js`,
  `migrations/versions/20261227_0036_ficha_chat_telemetria.py`; testes
  `tests/unit/test_ficha_chat_dominio.py`, `tests/integration/test_ficha_chat.py`.
- Decisões: D129, D131, D135, D136, D137, D139.
