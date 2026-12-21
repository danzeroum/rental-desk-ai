#!/usr/bin/env bash
# Publica a landing (marketing/site/) num diretório servido pelo Caddy, à prova de acidente.
#
# Monta o pacote numa pasta temporária, troca os marcadores do repositório pelos valores reais
# (que só existem no ambiente da VPS, nunca no Git) em todos os .html da raiz, no config.js e no
# sitemap.xml, gera o robots.txt, confere que nenhum marcador sobrou nos arquivos de texto
# (binários como .pdf, .mp4, .webp e .png ficam de fora da troca e da conferência) e só então
# copia para o destino.
#
# Uso (variáveis de ambiente e/ou opções; a opção vence a variável):
#   SITE_ORIGIN=https://<seu-subdominio> APP_ORIGIN=https://<dominio-do-app> WHATSAPP_NUMBER=55DDNNNNNNNNN \
#   ALLOW_INDEX=false DEST_DIR=/srv/marketing/site bash scripts/publicar_landing.sh [opções]
#
#   --origem URL        SITE_ORIGIN: https:// obrigatório; a barra final é removida
#   --app URL           APP_ORIGIN: domínio do produto (links de Termos e Política), mesmas regras
#   --whatsapp NÚMERO   WHATSAPP_NUMBER: só dígitos, 55 + DDD (sem 0) + número (12 ou 13 dígitos)
#   --indexar true|false  ALLOW_INDEX: true tira o noindex marcado com "REMOVER NO LANÇAMENTO"
#                       e libera o robots.txt (padrão: false). Página com "NOINDEX FIXO"
#                       (exemplo.html, demonstração) mantém o noindex sempre.
#   --destino DIR       DEST_DIR: pasta servida (recusa /, /opt, /opt/btv, $HOME e afins)
#   --sync              ALLOW_SYNC=true: espelha o destino, apagando o que não está no pacote
#                       (rsync --delete). Sem isso, destino não vazio é recusado.
#   --dry-run           monta e confere tudo, mostra o que faria e não grava no destino
#   --razao-social TXT  RAZAO_SOCIAL   (opcionais: linha de identificação no rodapé; cada uma
#   --cnpj NÚMERO       CNPJ            vazia some com o próprio trecho e, se todas faltarem,
#   --regiao TXT        REGIAO_ATUACAO  a linha inteira sai do pacote; o texto é escapado em HTML)
#
# Saída: 0 ok · 2 entrada inválida · 3 destino recusado · 4 sobrou marcador no pacote.
# Lembrete: com ALLOW_INDEX=true, tire também o X-Robots-Tag do caddy-snippet.Caddyfile.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SRC="${LANDING_SRC:-${ROOT}/marketing/site}"
MARKER_ORIGIN="https://SEU-SUBDOMINIO.example.com"
MARKER_APP="https://SEU-APP.example.com"
MARKER_PHONE="5500000000000"

SITE_ORIGIN="${SITE_ORIGIN:-}"
APP_ORIGIN="${APP_ORIGIN:-}"
WHATSAPP_NUMBER="${WHATSAPP_NUMBER:-}"
ALLOW_INDEX="${ALLOW_INDEX:-false}"
DEST_DIR="${DEST_DIR:-}"
ALLOW_SYNC="${ALLOW_SYNC:-false}"
DRY_RUN=false
RAZAO_SOCIAL="${RAZAO_SOCIAL:-}"
CNPJ="${CNPJ:-}"
REGIAO_ATUACAO="${REGIAO_ATUACAO:-}"

fail() { local code="$1"; shift; echo "ERRO: $*" >&2; exit "${code}"; }

while [[ $# -gt 0 ]]; do
  case "$1" in
    --origem) SITE_ORIGIN="${2:-}"; shift 2 ;;
    --app) APP_ORIGIN="${2:-}"; shift 2 ;;
    --whatsapp) WHATSAPP_NUMBER="${2:-}"; shift 2 ;;
    --indexar) ALLOW_INDEX="${2:-}"; shift 2 ;;
    --destino) DEST_DIR="${2:-}"; shift 2 ;;
    --sync) ALLOW_SYNC=true; shift ;;
    --dry-run) DRY_RUN=true; shift ;;
    --razao-social) RAZAO_SOCIAL="${2:-}"; shift 2 ;;
    --cnpj) CNPJ="${2:-}"; shift 2 ;;
    --regiao) REGIAO_ATUACAO="${2:-}"; shift 2 ;;
    -h|--help) sed -n '2,29p' "${BASH_SOURCE[0]}"; exit 0 ;;
    *) fail 2 "opção desconhecida: $1 (veja --help)" ;;
  esac
done

# --- Entradas ---------------------------------------------------------------------------
normalize_origin() {
  local origin="$1"
  while [[ "${origin}" == */ ]]; do origin="${origin%/}"; done
  printf '%s' "${origin}"
}
ORIGIN_RE='^https://[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?(\.[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?)+(:[0-9]{1,5})?$'
check_origin() {  # nome, valor: https://dominio, sem caminho e sem marcador do repositório
  local name="$1" value="$2"
  [[ "${value}" =~ ${ORIGIN_RE} ]] \
    || fail 2 "${name} precisa ser https://dominio (sem caminho), recebido: '${value}'"
  [[ "${value,,}" != *seu-subdominio* && "${value,,}" != *seu-app* && "${value,,}" != *example.* ]] \
    || fail 2 "${name} ainda é o marcador do repositório"
}
SITE_ORIGIN="$(normalize_origin "${SITE_ORIGIN}")"
check_origin SITE_ORIGIN "${SITE_ORIGIN}"
APP_ORIGIN="$(normalize_origin "${APP_ORIGIN}")"
check_origin APP_ORIGIN "${APP_ORIGIN}"
[[ "${WHATSAPP_NUMBER}" =~ ^55[1-9][0-9]{9,10}$ ]] \
  || fail 2 "WHATSAPP_NUMBER precisa ser só dígitos: 55 + DDD (sem 0) + número, 12 ou 13 dígitos"
[[ "${ALLOW_INDEX}" == true || "${ALLOW_INDEX}" == false ]] \
  || fail 2 "ALLOW_INDEX precisa ser true ou false"
[[ "${ALLOW_SYNC}" == true || "${ALLOW_SYNC}" == false ]] \
  || fail 2 "ALLOW_SYNC precisa ser true ou false"
[[ -f "${SRC}/index.html" ]] || fail 2 "landing não encontrada em ${SRC}"
check_text() {  # nome, valor, tamanho máximo: uma linha, sem controle e sem chaves de marcador
  local name="$1" value="$2" max="$3"
  [[ -z "${value}" ]] && return 0
  [[ "${value}" != *[[:cntrl:]]* && "${value}" != *"{{"* && "${value}" != *"}}"* ]] \
    || fail 2 "${name} precisa ser uma linha de texto, sem caracteres de controle nem {{ }}"
  [[ "${#value}" -le "${max}" ]] || fail 2 "${name} passa de ${max} caracteres"
}
check_text RAZAO_SOCIAL "${RAZAO_SOCIAL}" 120
check_text REGIAO_ATUACAO "${REGIAO_ATUACAO}" 80
[[ -z "${CNPJ}" || "${CNPJ}" =~ ^[0-9]{2}\.?[0-9]{3}\.?[0-9]{3}/?[0-9]{4}-?[0-9]{2}$ ]] \
  || fail 2 "CNPJ precisa ter 14 dígitos (com ou sem pontuação: 00.000.000/0000-00)"

# --- Destino ----------------------------------------------------------------------------
[[ -n "${DEST_DIR}" ]] || fail 3 "DEST_DIR vazio: diga a pasta servida pelo Caddy"
DEST="$(realpath -m -- "${DEST_DIR}")"
home_real="$(realpath -m -- "${HOME:-/root}")"
src_real="$(realpath -m -- "${SRC}")"
depth="$(tr -cd '/' <<<"${DEST}" | wc -c)"
case "${DEST}" in
  /|/opt|/opt/btv|"${home_real}"|/root|/home|/etc|/usr|/var|/srv|/tmp|/bin|/boot|/lib)
    fail 3 "DEST_DIR perigoso: ${DEST}" ;;
esac
[[ "${depth}" -ge 2 ]] || fail 3 "DEST_DIR perigoso (raso demais): ${DEST}"
[[ "${DEST}" != "${ROOT}" && "${DEST}" != "${ROOT}"/* && "${src_real}" != "${DEST}"/* ]] \
  || fail 3 "DEST_DIR não pode ficar dentro do repositório nem conter a landing de origem"
if [[ -e "${DEST}" && ! -d "${DEST}" ]]; then
  fail 3 "DEST_DIR existe e não é pasta: ${DEST}"
fi
if [[ -d "${DEST}" ]] && [[ -n "$(ls -A -- "${DEST}")" ]] && [[ "${ALLOW_SYNC}" != true ]]; then
  fail 3 "DEST_DIR ${DEST} já tem arquivos; para espelhar (apagando o que sobrar) use --sync ou ALLOW_SYNC=true"
fi

# --- Montagem isolada ---------------------------------------------------------------------
WORK="$(mktemp -d "${TMPDIR:-/tmp}/publicar-landing.XXXXXX")"
trap 'rm -rf "${WORK}"' EXIT
BUNDLE="${WORK}/site"
cp -a -- "${SRC}/." "${BUNDLE}/"

replace_in() {
  local file="$1"
  [[ -f "${file}" ]] || return 0
  local tmp="${file}.novo"
  ORIGIN="${SITE_ORIGIN}" APP="${APP_ORIGIN}" PHONE="${WHATSAPP_NUMBER}" MO="${MARKER_ORIGIN}" \
    MA="${MARKER_APP}" MP="${MARKER_PHONE}" \
    perl -pe 's/\Q$ENV{MO}\E/$ENV{ORIGIN}/g; s/\Q$ENV{MA}\E/$ENV{APP}/g; s/\Q$ENV{MP}\E/$ENV{PHONE}/g' \
    "${file}" > "${tmp}"
  mv -- "${tmp}" "${file}"
}
shopt -s nullglob
pages=("${BUNDLE}"/*.html)
shopt -u nullglob
for file in "${pages[@]}" "${BUNDLE}/config.js" "${BUNDLE}/sitemap.xml"; do replace_in "${file}"; done

# Rodapé institucional: cada <span data-institucional="VAR"> recebe o valor escapado em HTML ou
# some inteiro (o separador " · " vem do CSS, então não sobra ponto solto); sem nenhuma das três
# variáveis, o bloco entre INSTITUCIONAL_START e INSTITUCIONAL_END sai da página.
for page in "${pages[@]}"; do
  RS="${RAZAO_SOCIAL}" CN="${CNPJ}" RG="${REGIAO_ATUACAO}" perl -0pi -e '
    sub esc { my $s = shift; $s =~ s/&/&amp;/g; $s =~ s/</&lt;/g; $s =~ s/>/&gt;/g;
              $s =~ s/"/&quot;/g; $s =~ s/\x27/&#39;/g; return $s }
    my %v = (RAZAO_SOCIAL => $ENV{RS}, CNPJ => $ENV{CN}, REGIAO_ATUACAO => $ENV{RG});
    if (!grep { length } values %v) {
      s/[ \t]*<!-- INSTITUCIONAL_START.*?<!-- INSTITUCIONAL_END -->\n?//sg;
    } else {
      s{<span data-institucional="(\w+)"([^>]*)>(.*?)</span>}{
        my ($k, $attrs, $body) = ($1, $2, $3);
        if (length($v{$k} // "")) { my $e = esc($v{$k}); $body =~ s/\{\{\Q$k\E\}\}/$e/g; "<span$attrs>$body</span>" }
        else { "" }
      }sge;
      s/(<p class="rodape-empresa") hidden>/$1>/g;
      s/[ \t]*<!-- INSTITUCIONAL_(?:START|END)[^\n]*-->\n?//g;
    }' "${page}"
done

if [[ "${ALLOW_INDEX}" == true ]]; then
  # Tira só a meta robots marcada com "REMOVER NO LANÇAMENTO PÚBLICO" (e o comentário). A página
  # com "NOINDEX FIXO" (exemplo.html, demonstração) não tem essa marca e continua noindex.
  for page in "${pages[@]}"; do
    perl -0pi -e 's/[ \t]*<!-- REMOVER NO LANÇAMENTO PÚBLICO[^\n]*-->\n[ \t]*<meta name="robots"[^>]*noindex[^>]*>\n?//g' \
      "${page}"
  done
  printf 'User-agent: *\nAllow: /\n\nSitemap: %s/sitemap.xml\n' "${SITE_ORIGIN}" > "${BUNDLE}/robots.txt"
else
  printf 'User-agent: *\nDisallow: /\n' > "${BUNDLE}/robots.txt"
fi
chmod -R a+rX "${BUNDLE}"

# --- Portão anti-marcador (antes de qualquer cópia) ----------------------------------------
patterns=(-e "SEU-SUBDOMINIO" -e "SEU-APP" -e "example\.com" -e "${MARKER_PHONE}" -e "{{[A-Z_]*}}")
# Binários não levam marcador de texto (e um PDF pode ter bytes que lembrem um): fora da conferência.
binaries=()
for ext in pdf mp4 webm webp png jpg jpeg gif ico woff woff2; do binaries+=("--exclude=*.${ext}"); done
if leftovers="$(grep -rIn -i "${binaries[@]}" "${patterns[@]}" "${BUNDLE}")"; then
  echo "${leftovers//${BUNDLE}\//}" >&2
  fail 4 "sobrou marcador no pacote (acima); nada foi copiado para ${DEST}"
fi
if [[ "${ALLOW_INDEX}" == true ]]; then
  # Com indexação liberada, noindex só pode sobrar na página marcada "NOINDEX FIXO".
  for file in "${pages[@]}"; do
    if grep -qi "noindex" "${file}" && ! grep -q "NOINDEX FIXO" "${file}"; then
      echo "${file#"${BUNDLE}"/}: noindex com ALLOW_INDEX=true" >&2
      fail 4 "sobrou noindex no pacote (acima); nada foi copiado para ${DEST}"
    fi
  done
fi

files="$(find "${BUNDLE}" -type f | wc -l)"
summary="pacote: ${files} arquivos · origem ${SITE_ORIGIN} · indexar=${ALLOW_INDEX} · destino ${DEST}"
if [[ "${DRY_RUN}" == true ]]; then
  echo "SIMULAÇÃO (--dry-run): nada gravado. ${summary} · sync=${ALLOW_SYNC}"
  (cd "${BUNDLE}" && find . -type f | sort)
  exit 0
fi

# --- Cópia ----------------------------------------------------------------------------------
mkdir -p -- "${DEST}"
if command -v rsync >/dev/null 2>&1 && [[ "${PUBLICAR_SEM_RSYNC:-}" != 1 ]]; then
  flags=(-a --chmod=a+rX)
  [[ "${ALLOW_SYNC}" == true ]] && flags+=(--delete)
  rsync "${flags[@]}" -- "${BUNDLE}/" "${DEST}/"
else
  # Sem rsync: --sync esvazia o destino (já validado acima) antes de copiar.
  [[ "${ALLOW_SYNC}" == true ]] && find "${DEST}" -mindepth 1 -delete
  cp -a -- "${BUNDLE}/." "${DEST}/"
fi
echo "publicado: ${summary} · sync=${ALLOW_SYNC}"
