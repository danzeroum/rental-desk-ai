# Atlas BPM do operador (D134)

`atlas-bpm-assistente-certo.html` é a versão **offline e autocontida** do Atlas servido em
`/operador/bpm` (só para o operador da plataforma). Abre direto no navegador, sem rede.

- **Não edite à mão.** É gerado por `make atlas` (`scripts/gerar_atlas_bpm.py`), junto com
  `app/web/content/atlas_bpm.json`. O teste `tests/unit/test_atlas_bpm.py` falha se os dois não
  baterem com as fontes.
- Esta cópia versionada **não tem o Pulso** (telemetria viva): o bloco aparece como estado vazio.
  A cópia baixada pelo botão "Exportar HTML" no cockpit leva o Pulso agregado do momento,
  apenas contagens, sem dado pessoal.
- Fontes lidas: `docs/processos/` (L0, L1, L2, `CATALOGO.md`, painel), `app/web/static/fluxo/`,
  `app/domain/comercial/`, `deploy/docker-compose.yml`, `migrations/versions/` e
  `docs/DECISIONS.md`. Mudou uma delas? Rode `make atlas` e faça commit dos dois arquivos.
