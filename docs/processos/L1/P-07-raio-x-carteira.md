# P-07 · Raio-X da carteira

## 1. Cabeçalho

**Status real:** `backlog` · **Departamento:** produto · **Gatilho:** o gestor abre o Raio-X ou um
rascunho é aprovado · **Saída:** lista de fichas com campo faltante ou antigas, por prioridade.

## 2. Atores

Gestor · Sistema (leitura do catálogo aprovado).

## 3. Fluxo

```mermaid
flowchart LR
  A(("Abre o Raio-X")) --> L["[Automática Síncrona]<br/>lê o catálogo aprovado"] --> D{"[Regra DMN]<br/>DMN-06: saúde da ficha"} --> R["Lista por prioridade"] --> H["[Humana]<br/>corrige na planilha"] --> P01(("P-01 nova versão"))
```

## 4. Orquestração e tolerância a falhas

Só leitura; a correção volta pelo P-01 (nada é editado fora da aprovação humana).

## 5. Regras acionadas

[DMN-06](../L2/DMN-06-saude-ficha-raio-x.md) (a definir).

## 6. KPIs

Fichas com campo faltante; imóveis com trava recorrente no livro (P-02).

## 7. Exceções e rastreabilidade

- [Backlog] Tela, regra e testes.
- Sinais que já existem: avisos por linha da importação em `app/importer/validate.py` e
  `property_codes` com trava no livro (`app/domain/activity.py`).
