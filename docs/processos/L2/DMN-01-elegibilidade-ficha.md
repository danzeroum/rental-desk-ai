# DMN-01 · Elegibilidade de um imóvel para o catálogo no ar (P-01)

**Status real:** `em_producao` · **Hit policy:** `FIRST` · Resume o código; a fonte da verdade é o código.

**Entradas:** origem (planilha ou feed XML) · relatório da planilha tem erro · motivo de exclusão
do item no feed · decisão do gestor. **Saída:** destino do imóvel.

| # | Origem | Planilha com erro | Exclusão no feed | Gestor | **Destino** |
|---|---|---|---|---|---|
| 1 | planilha | sim | — | — | arquivo recusado inteiro, erros por linha; nada é gravado |
| 2 | feed XML | — | sem código, tipo ou título | — | fica de fora (aviso no rascunho) |
| 3 | feed XML | — | código inválido ou repetido | — | fica de fora (no repetido, vale a primeira ocorrência) |
| 4 | feed XML | — | sem preço de venda/locação anual | — | fica de fora |
| 5 | feed XML | — | temporada ou diária | — | fica de fora (temporada só pela planilha, C16) |
| 6 | feed XML | — | sem link do anúncio ou das fotos | — | fica de fora |
| 7 | qualquer | não | nenhuma | recusa | rascunho recusado; versão anterior continua no ar |
| 8 | qualquer | não | nenhuma | aprova | **no ar**: versão ativa trocada, a anterior vira substituída |

Link de fotos fora do ar é **aviso**, não exclusão. Acima de `IMPORTER_MAX_PROPERTIES` a importação é recusada (D116).

## Rastreabilidade

- Código: `app/importer/vrsync.py` (`Reason`, `REASON_LABELS`), `app/importer/validate.py`
  (`validate_workbook`), `app/importer/service.py` (`prepare_import`, `save_draft`, `approve_snapshot`).
- Testes: `tests/unit/importer/test_vrsync_importer.py`, `tests/unit/importer/test_validate.py`,
  `tests/integration/test_import_service.py`.
