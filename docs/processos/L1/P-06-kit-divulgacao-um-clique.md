# P-06 · Kit de divulgação em 1 clique

## 1. Cabeçalho

**Status real:** `em_producao` · **Departamento:** produto (painel) · **Gatilho:** o corretor ou
o gestor abre "Divulgar imóveis" num imóvel do catálogo aprovado · **Saída:** post completo,
status curto, chamada de portal no Modo Número, links por origem, placa A4 e ficha oficial A4,
com valores e códigos saídos só do catálogo.

## 2. Atores

Corretor/gestor · Sistema (templates fixos, QR local) · Externo (grupos, Status, portais).

## 3. Fluxo

```mermaid
flowchart LR
  subgraph C["Corretor"]
    A(("Abre Divulgar<br/>imóveis")) --> K["[Humana]<br/>copia, imprime e publica"] --> F(("Divulgado"))
  end
  subgraph S["Sistema"]
    G["[Automática Síncrona]<br/>monta textos por template"] --> V{"[Regra DMN]<br/>DMN-05: conforme?"}
    V -->|sim| OUT["Formatos prontos<br/>+ QR em SVG"]
    V -->|não| BL(("Imóvel fora do kit<br/>placa/ficha: 409"))
  end
  A --> G
  OUT --> K
```

## 4. Orquestração e tolerância a falhas

Geração síncrona, sem IA. Endereço exato nunca no kit (D101); a trava é fail-closed. Cada link
leva à rota do P-05 com a origem marcada (`?src=placa`, `social`, `pdf`, `bio`, `portal`). O
portal recebe só a chamada sem link ("informe o cód."), porque a regra de URL muda por portal;
o painel não promete atribuição automática desses contatos. Imobiliária suspensa não gera
material novo.

## 5. Regras acionadas

[DMN-05](../L2/DMN-05-conformidade-kit-divulgacao.md) · D101 · C04.

## 6. KPIs

Visitas e cliques por origem do kit em `/painel/atividade` (só origens rastreáveis por `?src=`).

## 7. Exceções e rastreabilidade

- Código: `app/web/routes_divulgacao.py`, `app/workers/divulgacao.py`, `app/domain/divulgacao.py`,
  `app/web/templates/panel/divulgar.html`, `app/web/templates/panel/placa_a4.html`,
  `app/web/templates/panel/ficha_a4.html`, `app/core/security.py` (QR em SVG).
- Testes: `tests/unit/test_divulgacao.py`, `tests/integration/test_divulgacao_painel.py`.
- Decisão: D129.
