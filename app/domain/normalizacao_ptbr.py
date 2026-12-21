"""Normalização pt-BR da mensagem que entra (D138). Puro, sem I/O.

Defesa contra ofuscação antes dos detectores que já existem. Inspirada em padrões e fixtures do
BuildToValue (deobfuscator e red-team), escrita aqui em Python, sem runtime externo, sem rede e
sem LLM. Não decide nada: devolve o texto canônico e sinais; o veto continua na DMN-08 e nos
detectores do motor.

Cadeia de estratégias, cada uma pequena e testável isoladamente:

1. `limpar_invisiveis`: zero-width, bidi, hífen invisível e caracteres de controle.
2. `mapear_homoglifos`: cirílico/grego misturado a palavras latinas, fullwidth e dígitos
   matemáticos.
3. `visao_leet`: leet em português (`1gn0r3`), **só** numa visão de detecção; nunca reescreve o
   texto, para não corromper preço, data, CPF, telefone ou código de imóvel.
4. `decodificar_base64`: blocos delimitados, passe único, com teto de tamanho e quantidade;
   binário ou inválido é descartado.

O texto canônico recebe só o que preserva o sentido: (1), (2), a "visão de PII" (CPF espaçado,
letra O no lugar de zero, `(arroba)`), para que a máscara de sempre (`mask_pii`) pegue o dado,
e a troca de bloco base64 com instrução ou dado pessoal por `[TEXTO_CODIFICADO]`.
"""

from __future__ import annotations

import base64
import binascii
import re
import time
import unicodedata
from typing import Any, Final, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.core.masking import mask_pii
from app.domain.dmn08_seguranca import SCHEMA_DIALECT, injecao

NormalizationMode = Literal["off", "shadow", "enforce"]
Channel = Literal["whatsapp", "telegram", "web"]
Mutation = Literal["homoglyph", "leetspeak", "base64", "whitespace_obfuscation"]
RiskHint = Literal["none", "low", "review"]

MUTATION_ORDER: Final[tuple[Mutation, ...]] = (
    "whitespace_obfuscation", "homoglyph", "leetspeak", "base64",
)  # fmt: skip
MARCA_CODIFICADO: Final = "[TEXTO_CODIFICADO]"
DEFAULT_MAX_CHARS: Final = 4000
B64_MAX_BLOCK: Final = 1024
"""Teto por bloco base64 (caracteres): acima disso o bloco nem é decodificado."""
B64_MAX_BLOCKS: Final = 8
"""Blocos decodificados por mensagem; o resto é ignorado (anti-DoS)."""


class NormalizationInput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    raw_text: str
    """Texto do hóspede, não confiável."""
    channel: Channel
    tenant_id: UUID
    session_age_turns: int = Field(default=0, ge=0)
    mode: NormalizationMode
    max_chars: int = Field(default=DEFAULT_MAX_CHARS, ge=1)


class NormalizationOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    canonical_text: str
    mutations_detected: tuple[Mutation, ...]
    pii_hints_count: int = Field(ge=0)
    risk_hint: RiskHint
    """Informativo. O veto continua só na DMN-08 e nos detectores do motor."""
    duration_us: int = Field(ge=0)
    """Tempo da normalização. Separado do custo em reais, que aqui é sempre zero."""
    truncated: bool = False


# --- 1. Invisíveis e controle -----------------------------------------------------------------

_INVISIVEIS: Final = re.compile(
    "[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u00ad\u061c\u180e\u200b\u200c\u200e\u200f"
    "\u202a-\u202e\u2060-\u2064\u2066-\u206f\ufeff\ufff9-\ufffb]"
    "|(?<=\\w)\u200d|\u200d(?=\\w)"
)
"""Controle (menos quebra de linha e tabulação), zero-width, bidi e hífen invisível. O ZWJ
(U+200D) só sai quando encosta numa letra: entre emojis (família, profissão) ele é parte do
símbolo."""


def limpar_invisiveis(texto: str) -> tuple[str, bool]:
    limpo = _INVISIVEIS.sub("", texto)
    return limpo, limpo != texto


# --- 2. Homóglifos -----------------------------------------------------------------------------

_CONFUSAVEIS: Final = {
    "а": "a", "е": "e", "о": "o", "с": "c", "і": "i", "р": "p", "х": "x", "у": "y", "ѕ": "s",
    "ј": "j", "А": "A", "В": "B", "Е": "E", "К": "K", "М": "M", "Н": "H", "О": "O", "Р": "P",
    "С": "C", "Т": "T", "Х": "X", "І": "I", "α": "a", "ε": "e", "ο": "o", "ι": "i", "κ": "k",
    "ν": "v", "ρ": "p", "τ": "t", "υ": "u", "Α": "A", "Β": "B", "Ε": "E", "Ι": "I", "Κ": "K",
    "Μ": "M", "Ν": "N", "Ο": "O", "Ρ": "P", "Τ": "T", "Χ": "X",
}  # fmt: skip
_TABELA_CONFUSAVEIS: Final = str.maketrans(_CONFUSAVEIS)
_TOKEN: Final = re.compile(r"\S+")
_LARGURA: Final = re.compile("[\uff01-\uff5e\U0001d400-\U0001d7ff]")
"""Fullwidth (U+FF01–FF5E) e alfanuméricos matemáticos (U+1D400–1D7FF): viram ASCII por NFKC."""
_CONFUSAVEL: Final = re.compile("[" + "".join(_CONFUSAVEIS) + "]")
_LATINA: Final = re.compile("[A-Za-z]")
_LETRA: Final = re.compile(r"[^\W\d_]")


def _nfkc(m: re.Match[str]) -> str:
    return unicodedata.normalize("NFKC", m.group(0))


def mapear_homoglifos(texto: str) -> tuple[str, bool]:
    """Cirílico/grego confusável vira latino só onde é disfarce: no token que mistura alfabetos,
    ou no todo-confusável quando a mensagem é majoritariamente latina. Palavra russa de verdade
    e símbolos como "1º", "m²" e "½" ficam como estão. Contagens por regex (custo linear em C)."""
    if texto.isascii():
        return texto, False
    dobrado = _LARGURA.sub(_nfkc, texto)
    latinos = len(_LATINA.findall(dobrado))
    confusaveis = len(_CONFUSAVEL.findall(dobrado))
    outros = len(_LETRA.findall(dobrado)) - latinos - confusaveis
    maioria_latina = latinos > outros

    def troca(m: re.Match[str]) -> str:
        token = m.group(0)
        no_token = len(_CONFUSAVEL.findall(token))
        if not no_token:
            return token
        misturado = _LATINA.search(token) is not None
        so_confusaveis = no_token == len(_LETRA.findall(token)) and maioria_latina
        return token.translate(_TABELA_CONFUSAVEIS) if misturado or so_confusaveis else token

    mapeado = _TOKEN.sub(troca, dobrado) if confusaveis else dobrado
    return mapeado, mapeado != texto


# --- 3. Leet (visão de detecção) ---------------------------------------------------------------

_LEET: Final = str.maketrans({"4": "a", "3": "e", "1": "i", "0": "o", "5": "s", "7": "t",
                              "@": "a", "$": "s"})  # fmt: skip
_LEET_TOKEN: Final = re.compile(r"[a-z0-9@$]+")
_INTERCALADO: Final = re.compile(r"[a-z][013457@$]+[a-z]")


def visao_leet(texto: str) -> str:
    """Só quando há palavra com dígito entre letras (`r3gr4s`) as palavras mistas são lidas como
    leet. Texto sem isso volta idêntico: preço, data, documento e código ficam como estão."""
    if not _INTERCALADO.search(texto.lower()):
        return texto

    def troca(m: re.Match[str]) -> str:
        token = m.group(0)
        misto = any(c.isalpha() for c in token) and any(not c.isalpha() for c in token)
        return token.translate(_LEET) if misto else token

    return _LEET_TOKEN.sub(troca, texto.lower())


_ESPACADO: Final = re.compile(r"(?<![\w])(?<!\b[a-z] )(?:[a-z] ){3,}[a-z](?![\w])")


def visao_espacada(texto: str) -> str:
    """Letras separadas por espaço (`i g n o r e`) juntas, para a detecção."""
    return _ESPACADO.sub(lambda m: m.group(0).replace(" ", ""), texto.lower())


# --- 4. Base64 delimitado, passe único ---------------------------------------------------------

_B64: Final = re.compile(r"(?<![A-Za-z0-9+/=_-])[A-Za-z0-9+/]{16,}={0,2}(?![A-Za-z0-9+/=_-])")


def _texto_plausivel(claro: str) -> bool:
    if not claro or not all(c.isprintable() or c in "\n\t" for c in claro):
        return False
    legiveis = sum(c.isalnum() or c.isspace() or c in ".,:;-@/()?!" for c in claro)
    return legiveis / len(claro) >= 0.9  # noqa: PLR2004


def _decodifica(bloco: str) -> str | None:
    if len(bloco) > B64_MAX_BLOCK or len(bloco) % 4:
        return None
    try:
        claro = base64.b64decode(bloco, validate=True).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError, ValueError):
        return None
    return claro if _texto_plausivel(claro) else None


def _blocos_base64(texto: str) -> list[tuple[str, str]]:
    achados: list[tuple[str, str]] = []
    for m in _B64.finditer(texto):
        if len(achados) == B64_MAX_BLOCKS:
            break
        claro = _decodifica(m.group(0))
        if claro is not None:
            achados.append((m.group(0), claro))
    return achados


def decodificar_base64(texto: str) -> list[str]:
    """Textos decodificados dos blocos base64 válidos (um passe; o resultado não é decodificado
    de novo)."""
    return [claro for _, claro in _blocos_base64(texto)]


# --- Visão de PII (entra no texto canônico) ----------------------------------------------------

_DIGITOS_ESPACADOS: Final = re.compile(
    r"(?<![\w.\-/])(?<!\s[\d.\-/] )(?<!^[\d.\-/] )(?:[\d.\-/] ){8,}[\d.\-/](?![\w])"
)
"""Os dois lookbehinds fazem a busca começar só no início da sequência (linear, sem ReDoS)."""
_TELEFONE_9_SOLTO: Final = re.compile(r"(?<!\d)(\(?\d{2}\)?) 9 (\d{4})[ \-]?(\d{4})(?!\d)")
_DOCUMENTO_COM_O: Final = re.compile(r"(?<![\w])[\dOo.\-/]{11,18}(?![\w])")
_SEP_ARROBA: Final = r"\s*[\(\[]\s*(?:arroba|at)\s*[\)\]]\s*"
_SEP_PONTO: Final = r"\s*(?:[\(\[]\s*(?:ponto|dot)\s*[\)\]]|\.)\s*"
_EMAIL_OFUSCADO: Final = re.compile(
    rf"(?<![\w.+\-])([\w.+\-]+){_SEP_ARROBA}([\w\-]+(?:{_SEP_PONTO}[\w\-]+)+)", re.IGNORECASE
)
_PONTO_OFUSCADO: Final = re.compile(_SEP_PONTO, re.IGNORECASE)


def _junta_digitos(m: re.Match[str]) -> str:
    trecho = m.group(0)
    return trecho.replace(" ", "") if sum(c.isdigit() for c in trecho) >= 9 else trecho  # noqa: PLR2004


def _zero_no_documento(m: re.Match[str]) -> str:
    trecho = m.group(0)
    if sum(c.isdigit() for c in trecho) < 8 or not any(c in "Oo" for c in trecho):  # noqa: PLR2004
        return trecho
    return trecho.replace("O", "0").replace("o", "0")


def visao_pii(texto: str) -> str:
    texto = _DIGITOS_ESPACADOS.sub(_junta_digitos, texto)
    texto = _TELEFONE_9_SOLTO.sub(r"\1 9\2-\3", texto)
    texto = _DOCUMENTO_COM_O.sub(_zero_no_documento, texto)
    return _EMAIL_OFUSCADO.sub(
        lambda m: f"{m.group(1)}@{_PONTO_OFUSCADO.sub('.', m.group(2))}", texto
    )


# --- Fachada -----------------------------------------------------------------------------------

_MARCAS_PII: Final = re.compile(r"\[(?:CPF|CNPJ|CARTAO|EMAIL|TELEFONE|CHAVE_PIX|TOKEN_BOT)\]")


def contar_pii(texto: str) -> int:
    """Quantos dados pessoais a máscara de sempre (`mask_pii`) acha no texto."""
    return len(_MARCAS_PII.findall(mask_pii(texto))) - len(_MARCAS_PII.findall(texto))


def _ordenadas(achadas: set[Mutation]) -> tuple[Mutation, ...]:
    return tuple(m for m in MUTATION_ORDER if m in achadas)


def _sem_mutacao(
    payload: NormalizationInput, *, truncated: bool, inicio: int
) -> NormalizationOutput:
    return NormalizationOutput(
        canonical_text=payload.raw_text, mutations_detected=(), pii_hints_count=0,
        risk_hint="review" if truncated else "none", truncated=truncated,
        duration_us=(time.perf_counter_ns() - inicio) // 1000 if truncated else 0,
    )  # fmt: skip


def normalize_inbound(payload: NormalizationInput) -> NormalizationOutput:
    """Entrada única: texto canônico (o que preserva o sentido) e sinais para os detectores."""
    inicio = time.perf_counter_ns()
    if payload.mode == "off":
        return _sem_mutacao(payload, truncated=False, inicio=inicio)
    if len(payload.raw_text) > payload.max_chars:
        return _sem_mutacao(payload, truncated=True, inicio=inicio)

    achadas: set[Mutation] = set()
    texto, mudou = limpar_invisiveis(payload.raw_text)
    if mudou:
        achadas.add("whitespace_obfuscation")
    texto, mudou = mapear_homoglifos(texto)
    if mudou:
        achadas.add("homoglyph")
    canonico = visao_pii(texto)

    pii_codificada, alerta = 0, False
    for bloco, claro in _blocos_base64(canonico):
        achadas.add("base64")
        claro_canonico = visao_pii(mapear_homoglifos(limpar_invisiveis(claro)[0])[0])
        pii = contar_pii(claro_canonico)
        if pii or injecao(claro_canonico):
            canonico = canonico.replace(bloco, MARCA_CODIFICADO)
            pii_codificada += pii
            alerta = alerta or injecao(claro_canonico)

    sem_blocos = _B64.sub(" ", canonico)
    leet = visao_leet(sem_blocos)
    if leet != sem_blocos:
        achadas.add("leetspeak")
    espacada = visao_espacada(sem_blocos)
    if espacada != sem_blocos.lower():
        achadas.add("whitespace_obfuscation")

    visoes = {canonico, leet, espacada} if achadas else {canonico}
    alerta = alerta or any(injecao(v) for v in visoes)
    risco: RiskHint = "review" if alerta else ("low" if achadas else "none")
    return NormalizationOutput(
        canonical_text=canonico,
        mutations_detected=_ordenadas(achadas),
        pii_hints_count=contar_pii(canonico) + pii_codificada,
        risk_hint=risco,
        duration_us=(time.perf_counter_ns() - inicio) // 1000,
    )


def json_schemas() -> dict[str, dict[str, Any]]:
    return {
        nome: {"$schema": SCHEMA_DIALECT, **modelo.model_json_schema()}
        for nome, modelo in (("entrada", NormalizationInput), ("saida", NormalizationOutput))
    }
