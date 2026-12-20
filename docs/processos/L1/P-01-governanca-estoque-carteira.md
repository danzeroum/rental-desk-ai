# P-01 · Governança de estoque e carteira

## 1. Cabeçalho

**Status real:** `em_producao` · **Departamento:** produto (painel do gestor)
· **Gatilho:** o gestor envia a planilha `.xlsx`, o arquivo ou link do feed XML VRSync/CanalPro, ou
a planilha Google sincronizada muda · **Saída:** nova versão do catálogo no ar, com quem aprovou,
quando e o hash; ou rascunho recusado. Nada vai ao ar sem aprovação humana (RF15, C12, C17).

## 2. Atores

Gestor (painel `/painel/dados`) · Sistema (validação síncrona, sincronização agendada) · Externo
(CRM que publica o feed, Planilha Google).

## 3. Fluxo

```mermaid
flowchart LR
  subgraph G["Gestor"]
    A(("Envia planilha,<br/>XML ou link")) --> R{"Confere o rascunho:<br/>aprova?"}
  end
  subgraph S["Sistema"]
    V["[Automática Síncrona]<br/>valida linhas e links"] --> E{"[Regra DMN]<br/>DMN-01: tem erro?"}
    E -->|sim| X(("Relatório de erros<br/>por linha"))
    E -->|não| D["[Automática Síncrona]<br/>grava rascunho + trilha"]
    OK["[Automática Síncrona]<br/>troca a versão ativa"] --> F(("Catálogo no ar"))
    NO["[Automática Síncrona]<br/>marca recusado"] --> F2(("Rascunho recusado"))
    GS["[Automática Assíncrona]<br/>Planilha Google a cada 15 min"] --> V
  end
  A --> V
  D --> R
  R -->|"aprovar"| OK
  R -->|"recusar"| NO
```

## 4. Orquestração e tolerância a falhas

- Validação síncrona e sem banco (`prepare_import`); link de fotos fora do ar é aviso, não erro.
- Gravação e aprovação travam a imobiliária (`_lock_tenant`, `with_for_update`): duas aprovações
  simultâneas não deixam duas versões ativas. Aprovar só vale para versão em rascunho.
- Planilha Google: 3 falhas seguidas viram alerta; só bloqueios mudaram entram direto; casa,
  tarifa ou regra mudou vira rascunho e e-mail ao gestor (RF27).
- Feed XML: o que não cabe (sem preço, temporada, sem código…) fica de fora e aparece como aviso
  no rascunho, com a contagem conferida (lidos = válidos + excluídos).

## 5. Regras acionadas

[DMN-01](../L2/DMN-01-elegibilidade-ficha.md) · elegibilidade de um imóvel para o catálogo.

## 6. KPIs

Rascunhos aprovados / enviados; tempo entre envio e aprovação; imóveis excluídos do feed por
motivo. Hipótese: quanto menor o tempo até a aprovação, mais cedo a imobiliária atende (P-12).

## 7. Exceções e rastreabilidade

- Exceções: arquivo com erro (recusado inteiro, com a linha); versão que já não é rascunho
  ("não está aguardando aprovação"); catálogo acima de `IMPORTER_MAX_PROPERTIES` (D116).
- Código: `app/importer/service.py` (`prepare_import`, `save_draft`, `approve_snapshot`,
  `reject_snapshot`), `app/importer/validate.py`, `app/importer/vrsync.py`,
  `app/importer/vrsync_service.py`, `app/workers/sheets.py`, `app/web/routes_data.py`.
- Testes: `tests/integration/test_import_service.py`, `tests/unit/importer/test_validate.py`,
  `tests/unit/importer/test_vrsync_importer.py`, `tests/unit/importer/test_max_properties.py`.
- Decisões: D116, D118 em `docs/DECISIONS.md`; catálogo: `docs/carga.md`.
- Modelo técnico: AC-01 está na cadeia de valor (`docs/processos/CATALOGO.md`) sem desenho próprio.
