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

[DMN-04](../L2/DMN-04-roteamento-link-placa-fallback.md) · D101 (só bairro e atributos aprovados).

## 6. KPIs

Visitas de pessoas e cliques no WhatsApp e no site por origem (placa, redes sociais, ficha PDF,
bio, portal, direto), visitas de imóvel retirado e prévias de link à parte, em `/painel/atividade`.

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
- Decisões: D129, D131.
