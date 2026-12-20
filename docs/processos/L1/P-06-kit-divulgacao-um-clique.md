# P-06 · Kit de divulgação em 1 clique

## 1. Cabeçalho

**Status real:** `planejado_ciclo_2` · **Departamento:** produto (painel) · **Gatilho:** o corretor
pede o kit de um imóvel do catálogo aprovado · **Saída:** post completo, status curto, texto para
portal em modo número e ficha A4, com preço e dados saídos só do catálogo.

> Ficha de intenção: nada disto existe na `main`. Mesmo princípio do atendimento (regra 2 do
> `CLAUDE.md`): valores, códigos e o aviso "sujeito à confirmação do corretor" só por template.

## 2. Atores

Corretor/gestor · Sistema (templates) · Externo (grupos, Status, portais).

## 3. Fluxo

```mermaid
flowchart LR
  subgraph C["Corretor"]
    A(("Escolhe o imóvel")) --> K["[Humana]<br/>copia e publica"] --> F(("Divulgado"))
  end
  subgraph S["Sistema"]
    G["[Automática Síncrona]<br/>monta textos por template"] --> V{"[Regra DMN]<br/>DMN-05: conforme?"}
    V -->|sim| OUT["4 formatos prontos"]
    V -->|não| BL(("Bloqueia o formato<br/>e diz o motivo"))
  end
  A --> G
  OUT --> K
```

## 4. Orquestração e tolerância a falhas

Geração síncrona, sem IA para valores; endereço exato nunca no kit (D101); link do kit leva à
rota do P-05 com origem marcada.

## 5. Regras acionadas

[DMN-05](../L2/DMN-05-conformidade-kit-divulgacao.md) (a definir).

## 6. KPIs

Kits gerados por semana; conversas com origem de kit.

## 7. Exceções e rastreabilidade

- [Alvo Ciclo 2] Rota do kit no painel, templates dos 4 formatos e testes de conformidade.
- Base existente: `app/domain/render.py` (`LEGAL_NOTICE` e cards por template),
  `app/domain/listing.py`, `app/domain/validator.py`.
- INCOMPLETE_PLAN: o que é "modo número" em cada portal e quando a URL é permitida; exigência de
  CRECI no texto (fonte jurídica a citar no SPEC).
