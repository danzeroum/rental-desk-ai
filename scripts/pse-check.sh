#!/usr/bin/env bash
# Régua da pse-suite (privacidade/LGPD, segurança e ética) sobre o código — D104.
#
# Roda a camada estática da pse-suite fixada (PSE_SUITE_VERSION) e confronta o laudo com a triagem
# versionada em docs/pse/triagem.yaml (scripts/pse_gate.py): achado novo, triagem velha,
# indeterminado sem justificativa ou laudo fora do schema reprovam. Nada é suprimido: o laudo sai
# inteiro e cada aceite tem motivo e prova na triagem.
#
# A pse-suite é um repositório irmão (danzeroum/pse-suite) e NÃO é dependência do app. Sem ela
# instalada o portão é pulado com aviso (exit 0), para não quebrar quem não a tem montada:
#   make pse-install PSE_SUITE_DIR=../pse-suite   instala em .pse-venv (ignorado) a partir do clone irmão
#   make pse-check                                roda a régua
# Variáveis: PSE (binário; padrão .pse-venv/bin/pse), PSE_STRICT=1 (falta da suíte reprova).
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
expected_version="${PSE_SUITE_VERSION:-0.24.0}"
pse="${PSE:-${root}/.pse-venv/bin/pse}"
cd "${root}"

if [[ ! -x "${pse}" ]]; then
  echo "pse-check: pse-suite não instalada em ${pse} — pulado (make pse-install para instalar)."
  [[ "${PSE_STRICT:-0}" == "1" ]] && exit 1
  exit 0
fi

python="$(dirname "${pse}")/python"
version="$("${python}" -c 'import json,sys; print(json.load(sys.stdin)["suite_version"])' \
  < <("${pse}" --manifesto))"
if [[ "${version}" != "${expected_version}" ]]; then
  echo "pse-check: pse-suite ${version} instalada, mas a régua está fixada em ${expected_version}." >&2
  echo "           Reinstale no commit fixado (PSE_SUITE_REF no Makefile) ou atualize a fixação." >&2
  exit 1
fi

work="$(mktemp -d)"
trap 'rm -rf "${work}"' EXIT
# A suíte varre tudo o que está sob --path (só ignora .venv, node_modules, build...). Para o laudo
# depender só do que vai para o git — e não de .pse-venv, .dart_tool ou relatórios locais — a
# varredura roda numa cópia com os arquivos versionados e os novos não ignorados.
mkdir -p "${work}/arvore"
git ls-files -z --cached --others --exclude-standard \
  | tar -c --null -T - --ignore-failed-read 2>/dev/null | tar -x -C "${work}/arvore"
status=0
"${pse}" --path "${work}/arvore" --config "${work}/arvore/tests/qa/pse-config.yaml" \
  --output "${work}/laudo.json" > "${work}/saida.txt" 2>&1 || status=$?
# 0 conforme, 10/11 achados (a triagem decide), 20 indeterminado (idem); 30 = entrada inválida.
if [[ ! -s "${work}/laudo.json" ]]; then
  cat "${work}/saida.txt" >&2
  echo "pse-check: a pse-suite não gerou laudo (exit ${status})." >&2
  exit 1
fi
schema="$("${python}" -c 'import pathlib, pse; print(pathlib.Path(pse.__file__).parent / "schemas" / "laudo-pse-1.0.json")')"
"${python}" -m scripts.pse_gate "${work}/laudo.json" docs/pse/triagem.yaml "${schema}"
