# DMN-04 · Roteamento do link/QR da placa e imóvel retirado (P-05)

**Status real:** `em_producao` · **Hit policy:** `FIRST` · Não confundir com a tabela gerada
DMN-04.1 (retenção, AC-04): sem ponto = regra de negócio desta camada.

**Entradas:** imobiliária em serviço (não suspensa nem arquivada) · código no catálogo aprovado
em uso · código já publicado num catálogo aprovado anterior. **Saída:** o que a rota mostra.

| # | Imobiliária em serviço | Código no catálogo em uso | Já publicado antes | **Saída** |
|---|---|---|---|---|
| 1 | não (ou slug desconhecido) | — | — | 404 em texto puro, igual ao de código inexistente |
| 2 | sim | sim | — | tela-ponte → WhatsApp com a REF |
| 3 | sim | não | sim (retirado) | "Este imóvel não consta mais neste plantão — veja opções semelhantes": até 3 aprovados do mesmo bairro ou faixa de ±30%, mesmo tipo de negócio, e o WhatsApp |
| 4 | sim | não | não (rascunho ou inexistente) | 404 em texto puro |

O destino `/go/{destino}` aceita só `whatsapp` (número da conta oficial da imobiliária) e `site`
(o link aprovado do imóvel ativo); qualquer outro destino é 404 e nenhum parâmetro da requisição
entra na URL de saída.

## Rastreabilidade

- Código: `app/domain/sharing.py` (`decide_listing`, `similar`, `parse_destination`, `site_url`),
  `app/workers/sharing.py` (`load_listing_page`), `app/web/routes_share.py`.
- Testes: `tests/unit/test_sharing.py`, `tests/integration/test_tela_ponte.py`.
- Base: `app/domain/lifecycle.py` (situação da imobiliária), `app/domain/catalog.py`.
