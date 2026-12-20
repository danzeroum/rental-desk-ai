# P-05 · Plantão na placa (link curto, tela-ponte e QR A4)

## 1. Cabeçalho

**Status real:** `planejado_ciclo_2` · **Departamento:** produto · **Gatilho:** o interessado
escaneia o QR da placa A4 ou toca no link `/i/{slug}/{ref}` · **Saída:** WhatsApp aberto já com a
referência do imóvel; atendimento segue em P-02.

> Ficha de intenção, não de comportamento: nada disto existe no código da `main`. As regras finas
> (o que mostrar com imóvel retirado, prazos, textos) ficam para o SPEC do Ciclo 2; aqui só o que
> o plano do produto já fixou. Ao entregar, troque o status e os itens `[Alvo Ciclo 2]` por
> caminhos reais (o teste `tests/unit/test_processos_bpm.py` passa a conferir).

## 2. Atores

Interessado (rua, grupo social) · Sistema (rota pública, tela-ponte) · Gestor (gera a placa) ·
Externo (Meta Cloud API, prévia de link das redes).

## 3. Fluxo

```mermaid
flowchart LR
  subgraph I["Interessado"]
    Q(("Escaneia QR<br/>ou toca no link"))
  end
  subgraph S["Sistema"]
    R["[Automática Síncrona]<br/>resolve slug + ref"] --> D{"[Regra DMN]<br/>DMN-04: imóvel no<br/>catálogo aprovado?"}
    D -->|sim| P["Tela-ponte sem formulário"] --> W(("WhatsApp com a REF"))
    D -->|"não / retirado"| FB["Fallback definido no SPEC"] --> W2(("WhatsApp sem a REF"))
  end
  subgraph G["Gestor"]
    GP["[Humana]<br/>gera e imprime a placa A4"]
  end
  Q --> R
  W --> P02(("P-02 Atendimento"))
```

## 4. Orquestração e tolerância a falhas

Rota pública e síncrona, sem banco de terceiros; a prévia de link (Open Graph) só com dados que
já são públicos no anúncio. Sem formulário e sem pedir dado pessoal na tela-ponte (D101).

## 5. Regras acionadas

[DMN-04](../L2/DMN-04-roteamento-link-placa-fallback.md) (a definir).

## 6. KPIs

Conversas iniciadas por placa, por imóvel e por semana (depende da origem `?src=` no livro).

## 7. Exceções e rastreabilidade

- [Alvo Ciclo 2] Rota `/i/{slug}/{ref}`, tela-ponte, imagem de prévia dinâmica e gerador do QR A4.
- [Alvo Ciclo 2] Testes de rota pública, de imóvel retirado e de ausência de dado pessoal.
- Base existente que a rota reaproveita: `app/web/routes_public.py` (páginas públicas e CSP),
  `app/domain/catalog.py` (catálogo aprovado).
- INCOMPLETE_PLAN: o que a tela-ponte mostra com imóvel retirado, suspenso ou de outra
  imobiliária, e se o link conta como consentimento para mensagem ativa (não conta, salvo SPEC).
