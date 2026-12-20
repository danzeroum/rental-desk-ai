#!/usr/bin/env bash
# Baixa as fontes da vitrine (marketing/site/) para marketing/site/assets/fonts/, sem CDN em runtime.
#
# Uso: bash scripts/baixar_fontes_landing.sh [destino]
#
# Origem: pacotes @fontsource do registro npm, com versão e integridade (SHA-512) pinadas. Nada
# é instalado: o tarball é baixado para uma pasta temporária, conferido e só os .woff2 do
# subconjunto `latin` são copiados (cobre todo o português: á é í ó ú â ê ô ã õ ç, travessão,
# aspas e "·"; `latin-ext` não traz nenhuma letra do português e ficaria só pesando).
# Licença: SIL Open Font License 1.1 (o LICENSE de cada pacote vai junto, em OFL-<família>.txt).
set -euo pipefail

DEST="${1:-marketing/site/assets/fonts}"
REGISTRY="https://registry.npmjs.org/@fontsource"

# pacote|versão|sha512 (campo "integrity" do registro, base64)|arquivos .woff2 a manter
FONTS=(
  "newsreader|5.3.1|J5p6/1kMOBRwz09Jg+7S2TI3nIe/zYrIIW9ZK1LA4Xm2onRR2vd5BYMoisQ3/jeu/i9bzbTuf6i8b6BJCrdRdw==|newsreader-latin-400-normal.woff2 newsreader-latin-600-normal.woff2 newsreader-latin-400-italic.woff2"
  "dm-sans|5.3.1|qe5M3z4+aqz7XsfqUCCNnLDnjb1K/NbejQMdgtEECgT2skQLzFpStZrJFPkNRUoNhZaejt6xba57uA+FRyEzJg==|dm-sans-latin-400-normal.woff2 dm-sans-latin-500-normal.woff2 dm-sans-latin-600-normal.woff2"
  "ibm-plex-mono|5.3.2|FTiS2Eikv25AeMo5qslJhEAV4VWzREQE37VzgXCd3ekccNCGaegEhJdj+rPTvAIxNbshImF1GzOcLFQR9d6T/w==|ibm-plex-mono-latin-400-normal.woff2 ibm-plex-mono-latin-500-normal.woff2"
)

for tool in curl tar openssl base64; do
  command -v "${tool}" >/dev/null 2>&1 || { echo "erro: falta '${tool}'" >&2; exit 2; }
done

work="$(mktemp -d)"
trap 'rm -rf -- "${work}"' EXIT
mkdir -p -- "${DEST}"

for entry in "${FONTS[@]}"; do
  IFS='|' read -r pkg version integrity files <<<"${entry}"
  tgz="${work}/${pkg}.tgz"
  echo "baixando @fontsource/${pkg}@${version}"
  curl -fsSL --retry 3 -o "${tgz}" "${REGISTRY}/${pkg}/-/${pkg}-${version}.tgz"
  got="$(openssl dgst -sha512 -binary "${tgz}" | base64 -w0)"
  if [[ "${got}" != "${integrity}" ]]; then
    echo "erro: integridade de ${pkg}@${version} não confere" >&2
    exit 3
  fi
  mkdir -p -- "${work}/${pkg}"
  tar -xzf "${tgz}" -C "${work}/${pkg}"
  for file in ${files}; do
    install -m 0644 -- "${work}/${pkg}/package/files/${file}" "${DEST}/${file}"
  done
  install -m 0644 -- "${work}/${pkg}/package/LICENSE" "${DEST}/OFL-${pkg}.txt"
done

echo "fontes em ${DEST}:"
ls -l -- "${DEST}"
