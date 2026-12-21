"""Normalização pt-BR da mensagem que entra (D138). Puro, sem I/O.

Módulo nativo em Python **inspirado** no BuildToValue (padrões do deobfuscator e do red-team);
nenhum código, binário, gateway ou regra regulatória do BTV é importado, e nada aqui é
certificação. Sem rede e sem LLM (custo adicional zero). Não decide nada: devolve o texto canônico
e sinais; o veto continua na DMN-08 e nos detectores do motor.

Estratégias pequenas, testáveis isoladamente, atrás da fachada `normalize_inbound`:

1. teto `max_chars` (só o trecho inicial é analisado) e `limpar_invisiveis`: zero-width, bidi,
   hífen invisível e caracteres de controle.
2. `mapear_homoglifos`: cirílico/grego misturado a palavras latinas, fullwidth e dígitos
   matemáticos (NFKC).
3. `visao_pii`: CPF/telefone espaçado, letra O no lugar de zero e `(arroba)`, para que a máscara de
   sempre (`mask_pii`) pegue o dado.
4. `visao_leet` e `visao_espacada`: **só** sinal de detecção; nunca reescrevem o texto.
5. `decodificar_base64`: blocos delimitados, passe único, com teto de tamanho e quantidade;
   **só** sinal de detecção (v1): o bloco nunca é trocado nem removido do texto.

Política única de hospitalidade: o texto canônico recebe apenas (1), (2) e (3), que preservam 100%
do sentido. PIX copia-e-cola, código de imóvel (REF-402B, AP1204), código de reserva do Airbnb ou
do Booking, link curto, troca de interlocutor ("agora quem vai falar é meu marido") e o dado pessoal
que o próprio hóspede manda passam intactos; o dado pessoal só é contado (`pii_hints_count`), e a
máscara do prompt é a de sempre.
"""

from __future__ import annotations

import base64
import binascii
import re
import string
import time
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Final, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.core.masking import mask_pii
from app.domain.dmn08_seguranca import SCHEMA_DIALECT, injecao

NormalizationMode = Literal["off", "shadow", "enforce"]
ChannelType = Literal["whatsapp", "telegram", "web"]
BusinessProfileName = Literal["imobiliaria", "pousada", "passeio", "padrao"]
MutationType = Literal["homoglyph", "leetspeak", "base64", "whitespace_obfuscation"]
ShadowDivergenceReason = Literal[
    "homoglyph", "invisible", "base64", "pii_delta", "spacing", "leetspeak"
]
"""Por que o veredito com normalização difere do veredito sobre o texto bruto (modo shadow)."""
RiskHint = Literal["none", "low", "review"]
BtvWeight = Literal[0, 1, 2]
"""0: limpo ou desligado; 1: ofuscação leve; 2: injeção achada depois de normalizar, ou base64
que decodifica para instrução ou dado pessoal."""

MUTATION_ORDER: Final[tuple[MutationType, ...]] = (
    "whitespace_obfuscation", "homoglyph", "leetspeak", "base64",
)  # fmt: skip
LAYER_ORDER: Final[tuple[ShadowDivergenceReason, ...]] = (
    "invisible", "spacing", "homoglyph", "leetspeak", "base64",
)  # fmt: skip
DEFAULT_MAX_CHARS: Final = 4000
B64_MAX_BLOCK: Final = 1024
"""Teto por bloco base64 (caracteres): acima disso o bloco nem é decodificado."""
B64_MAX_BLOCKS: Final = 8
"""Blocos decodificados por mensagem; o resto é ignorado (anti-DoS)."""


class NormalizationInput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    raw_text: str
    """Texto do hóspede, não confiável."""
    channel: ChannelType
    tenant_id: UUID
    business_profile: BusinessProfileName = "padrao"
    """Segmento da conta. Sem coluna de segmento no cadastro, vale `padrao` (sem migração)."""
    session_age_turns: int = Field(default=0, ge=0)
    """Reservado para uso no PR-C2 (chat da ficha web); hoje só entra na entrada."""
    mode: NormalizationMode
    max_chars: int = Field(default=DEFAULT_MAX_CHARS, ge=1)
    """Teto de análise: acima dele só o trecho inicial é normalizado; o resto segue como veio."""


class NormalizationOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    canonical_text: str
    mutations_detected: tuple[MutationType, ...]
    pii_hints_count: int = Field(ge=0)
    risk_hint: RiskHint
    """Informativo. O veto continua só na DMN-08 e nos detectores do motor."""
    btv_weight: BtvWeight = 0
    injection_detected: bool = False
    """A DMN-08 (`injecao`) acusou instrução em alguma visão: canônica, leet, espaçada ou base64."""
    signal_layers: tuple[ShadowDivergenceReason, ...] = ()
    """Camadas que mudaram o texto ou uma visão (motivo candidato de divergência no shadow)."""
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
_CLASSE_CONFUSAVEL: Final = "".join(_CONFUSAVEIS)
_TOKEN_CONFUSAVEL: Final = re.compile(rf"(?<!\S)\S*?[{_CLASSE_CONFUSAVEL}]\S*")
"""Só os tokens com algum confusável. O lookbehind faz a busca começar só no início do token e
o `*?` para no primeiro confusável: custo linear, sem retrocesso quadrático (anti-ReDoS)."""
_LARGURA: Final = re.compile("[\uff01-\uff5e\U0001d400-\U0001d7ff]")
"""Fullwidth (U+FF01–FF5E) e alfanuméricos matemáticos (U+1D400–1D7FF): viram ASCII por NFKC."""
_CONFUSAVEL: Final = re.compile(f"[{_CLASSE_CONFUSAVEL}]")
_LATINA: Final = re.compile("[A-Za-z]")
_LETRA_PROPRIA: Final = re.compile(rf"[^\W\d_A-Za-z{_CLASSE_CONFUSAVEL}]")
"""Letra que não é latina sem acento nem confusável (é, ж, ñ...)."""


def _nfkc(m: re.Match[str]) -> str:
    return unicodedata.normalize("NFKC", m.group(0))


def _conta(padrao: re.Pattern[str], texto: str) -> int:
    return len(texto) - len(padrao.sub("", texto))


def mapear_homoglifos(texto: str) -> tuple[str, bool]:
    """Cirílico/grego confusável vira latino só onde é disfarce: no token que mistura alfabetos,
    ou no todo-confusável quando a mensagem é majoritariamente latina. Palavra russa de verdade
    e símbolos como "1º", "m²" e "½" ficam como estão. Contagens e troca em C (custo linear)."""
    if texto.isascii():
        return texto, False
    dobrado = _LARGURA.sub(_nfkc, texto)
    if _CONFUSAVEL.search(dobrado) is None:
        return dobrado, dobrado != texto
    latinos = sum(map(dobrado.count, string.ascii_letters))
    proprias = _conta(_LETRA_PROPRIA, dobrado)
    maioria_latina = latinos > proprias
    if not latinos and not maioria_latina:
        return dobrado, dobrado != texto  # texto todo em outro alfabeto: nada é disfarce
    if maioria_latina and not proprias:
        # Todo token com confusável é misto ou todo-confusável: troca de uma vez, em C.
        mapeado = dobrado.translate(_TABELA_CONFUSAVEIS)
        return mapeado, mapeado != texto

    def troca(m: re.Match[str]) -> str:
        token = m.group(0)
        misturado = _LATINA.search(token) is not None
        so_confusaveis = maioria_latina and _LETRA_PROPRIA.search(token) is None
        return token.translate(_TABELA_CONFUSAVEIS) if misturado or so_confusaveis else token

    mapeado = _TOKEN_CONFUSAVEL.sub(troca, dobrado)
    return mapeado, mapeado != texto


# --- 3. Leet (visão de detecção) ---------------------------------------------------------------

_LEET: Final = str.maketrans({"4": "a", "3": "e", "1": "i", "0": "o", "5": "s", "7": "t",
                              "@": "a", "$": "s"})  # fmt: skip
_LEET_MISTO: Final = re.compile(
    r"(?<![a-z0-9@$])[a-z0-9@$]*?(?:[a-z][0-9@$]|[0-9@$][a-z])[a-z0-9@$]*"
)
"""Token que mistura letra com dígito/símbolo de leet. O lookbehind faz a busca começar só no
início do token e o `*?` para no primeiro par misto: custo linear (anti-ReDoS)."""
_INTERCALADO: Final = re.compile(r"[a-z][013457@$]+[a-z]")


def _traduz_leet(m: re.Match[str]) -> str:
    """Só vira palavra o token que, traduzido, é só letra (`r3gr4s` → `regras`). Código com outro
    dígito (PIX `63041d3d`, Airbnb `hmq4zk8x2d`, `ap1204`) fica como está."""
    token = m.group(0)
    traduzido = token.translate(_LEET)
    return traduzido if traduzido.isalpha() else token


def visao_leet(texto: str) -> str:
    """Só quando há palavra com dígito entre letras (`r3gr4s`) as palavras mistas são lidas como
    leet. Texto sem isso volta idêntico: preço, data, documento e código ficam como estão."""
    minusculo = texto.lower()
    if not _INTERCALADO.search(minusculo):
        return texto
    return _LEET_MISTO.sub(_traduz_leet, minusculo)


_ESPACADO: Final = re.compile(r"(?<![\w])(?<!\b[a-z] )(?:[a-z] ){3,}[a-z](?![\w])")


def visao_espacada(texto: str) -> str:
    """Letras separadas por espaço (`i g n o r e`) juntas, para a detecção."""
    return _ESPACADO.sub(lambda m: m.group(0).replace(" ", ""), texto.lower())


# --- 4. Base64 delimitado, passe único ---------------------------------------------------------

_B64: Final = re.compile(r"(?<![A-Za-z0-9+/=_-])[A-Za-z0-9+/]{16,}={0,2}(?![A-Za-z0-9+/=_-])")


def _texto_plausivel(claro: str) -> bool:
    if not claro or not all(c.isprintable() or c in "\n\t" for c in claro):
        return False
    legiveis = sum(c.isalnum() or c.isspace() or c in ".,:;-@/()?!<>\"'*" for c in claro)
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
    """Cada troca só roda quando o texto tem o que ela procura (teste em C, sem regex)."""
    if " " in texto:
        texto = _DIGITOS_ESPACADOS.sub(_junta_digitos, texto)
    if " 9 " in texto:
        texto = _TELEFONE_9_SOLTO.sub(r"\1 9\2-\3", texto)
    if "o" in texto or "O" in texto:
        texto = _DOCUMENTO_COM_O.sub(_zero_no_documento, texto)
    if "(" not in texto and "[" not in texto:
        return texto
    return _EMAIL_OFUSCADO.sub(
        lambda m: f"{m.group(1)}@{_PONTO_OFUSCADO.sub('.', m.group(2))}", texto
    )


# --- Fachada -----------------------------------------------------------------------------------

_MARCAS_PII: Final = re.compile(r"\[(?:CPF|CNPJ|CARTAO|EMAIL|TELEFONE|CHAVE_PIX|TOKEN_BOT)\]")


def _pii_mascarada(texto: str) -> tuple[str, int]:
    """O texto pela máscara de sempre (`mask_pii`) e quantos dados pessoais ela achou."""
    mascarado = mask_pii(texto)
    return mascarado, len(_MARCAS_PII.findall(mascarado)) - len(_MARCAS_PII.findall(texto))


def contar_pii(texto: str) -> int:
    """Quantos dados pessoais a máscara de sempre (`mask_pii`) acha no texto."""
    return _pii_mascarada(texto)[1]


def _ordenadas(achadas: set[MutationType]) -> tuple[MutationType, ...]:
    return tuple(m for m in MUTATION_ORDER if m in achadas)


def _camadas(achadas: set[ShadowDivergenceReason]) -> tuple[ShadowDivergenceReason, ...]:
    return tuple(c for c in LAYER_ORDER if c in achadas)


def _desligado(payload: NormalizationInput) -> NormalizationOutput:
    return NormalizationOutput(
        canonical_text=payload.raw_text, mutations_detected=(), pii_hints_count=0,
        risk_hint="none", duration_us=0,
    )  # fmt: skip


@dataclass(slots=True)
class _Sinais:
    mutacoes: set[MutationType] = field(default_factory=set)
    camadas: set[ShadowDivergenceReason] = field(default_factory=set)
    injecao: bool = False
    pii_codificada: int = 0

    def marca(self, mutacao: MutationType, camada: ShadowDivergenceReason) -> None:
        self.mutacoes.add(mutacao)
        self.camadas.add(camada)


def _canonico(texto: str, sinais: _Sinais) -> str:
    """Só o que preserva o sentido: invisíveis, homóglifos e a visão de PII."""
    texto, mudou = limpar_invisiveis(texto)
    if mudou:
        sinais.marca("whitespace_obfuscation", "invisible")
    texto, mudou = mapear_homoglifos(texto)
    if mudou:
        sinais.marca("homoglyph", "homoglyph")
    return visao_pii(texto)


def _sinal_base64(canonico: str, sinais: _Sinais) -> bool:
    """Detecção apenas (v1): o bloco fica no texto; o que ele esconde vira sinal."""
    blocos = _blocos_base64(canonico)
    for _, claro in blocos:
        sinais.marca("base64", "base64")
        claro_canonico = visao_pii(mapear_homoglifos(limpar_invisiveis(claro)[0])[0])
        sinais.pii_codificada += contar_pii(claro_canonico)
        sinais.injecao = sinais.injecao or injecao(claro_canonico)
    return bool(blocos)


def _sinal_visoes(canonico: str, sem_blocos: str, sinais: _Sinais) -> None:
    """Leet e letras espaçadas viram **uma** visão de detecção (espaçada sobre leet), lida pela
    DMN-08 só se alguma das duas mudou algo; o texto canônico é lido sempre."""
    leet = visao_leet(sem_blocos)
    if leet != sem_blocos and leet != sem_blocos.lower():
        sinais.marca("leetspeak", "leetspeak")
    deteccao = visao_espacada(leet)
    if deteccao != leet.lower():
        sinais.marca("whitespace_obfuscation", "spacing")
    if sinais.injecao or injecao(canonico):
        sinais.injecao = True
    elif "leetspeak" in sinais.camadas or "spacing" in sinais.camadas:
        sinais.injecao = injecao(deteccao)


def _peso(sinais: _Sinais) -> BtvWeight:
    if sinais.injecao or sinais.pii_codificada:
        return 2
    return 1 if sinais.mutacoes else 0


def normalize_inbound(payload: NormalizationInput) -> NormalizationOutput:
    """Entrada única: texto canônico (o que preserva o sentido) e sinais para os detectores."""
    inicio = time.perf_counter_ns()
    if payload.mode == "off":
        return _desligado(payload)
    truncado = len(payload.raw_text) > payload.max_chars
    analisado = payload.raw_text[: payload.max_chars]
    sinais = _Sinais()
    canonico = _canonico(analisado, sinais)
    mascarado, pii = _pii_mascarada(canonico)
    # Leet e letras espaçadas leem o texto já mascarado e sem os blocos base64: e-mail, telefone
    # e documento não viram "palavra em leet" (falso positivo comercial).
    sem_blocos = _B64.sub(" ", mascarado) if _sinal_base64(canonico, sinais) else mascarado
    _sinal_visoes(canonico, sem_blocos, sinais)
    peso = _peso(sinais)
    risco: RiskHint = "review" if peso == 2 else ("low" if peso or truncado else "none")  # noqa: PLR2004
    return NormalizationOutput(
        canonical_text=canonico + payload.raw_text[payload.max_chars :],
        mutations_detected=_ordenadas(sinais.mutacoes),
        pii_hints_count=pii + sinais.pii_codificada,
        risk_hint=risco,
        btv_weight=peso,
        injection_detected=sinais.injecao,
        signal_layers=_camadas(sinais.camadas),
        duration_us=(time.perf_counter_ns() - inicio) // 1000,
        truncated=truncado,
    )


def json_schemas() -> dict[str, dict[str, Any]]:
    return {
        nome: {"$schema": SCHEMA_DIALECT, **modelo.model_json_schema()}
        for nome, modelo in (("entrada", NormalizationInput), ("saida", NormalizationOutput))
    }
