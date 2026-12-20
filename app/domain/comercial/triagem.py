"""Triagem suave do interessado (D128): no máximo 3 perguntas, só o que falta. Puro.

Extrai do diálogo natural `cidade_regiao`, `porte_carteira` e `perfil_operacao`; na primeira
mensagem, a `origem` (lista fechada, fallback `outro`). Quando a última pergunta foi sobre um
campo, uma resposta curta vale para ele ("Florianópolis/SC", "uns 80").
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from app.domain.comercial.catalogo import Triagem
from app.domain.validator import fold

MAX_PERGUNTAS: Final = 3
CIDADE_MAX: Final = 80


class Porte(StrEnum):
    PEQUENA = "pequena"
    MEDIA = "media"
    GRANDE = "grande"


class Perfil(StrEnum):
    A_XML_SITE = "A"
    B_MANUAL_REDES = "B"
    INDEFINIDO = "indefinido"


class Origem(StrEnum):
    LANDING = "landing"
    INDICACAO = "indicacao"
    GRUPO_SOCIAL = "grupo_social"
    PROSPECCAO_DIRETA = "prospeccao_direta"
    OUTRO = "outro"


class Dor(StrEnum):
    FORA_DO_HORARIO = "fora_do_horario"
    DEMORA_NA_RESPOSTA = "demora_na_resposta"
    VOLUME_DE_MENSAGENS = "volume_de_mensagens"
    CURIOSOS = "curiosos_sem_qualificacao"
    CATALOGO_DESATUALIZADO = "catalogo_desatualizado"


class Campo(StrEnum):
    CIDADE = "cidade_regiao"
    PORTE = "porte_carteira"
    PERFIL = "perfil_operacao"


ORDEM_PERGUNTAS: Final = (Campo.CIDADE, Campo.PORTE, Campo.PERFIL)
PERGUNTAS: Final = {
    Campo.CIDADE: "Em qual cidade ou região a imobiliária atua?",
    Campo.PORTE: "Quantos imóveis vocês têm hoje na carteira, mais ou menos?",
    Campo.PERFIL: (
        "Hoje os imóveis ficam num site ou sistema que gera XML para os portais, ou o controle é "
        "mais manual, por planilha e redes sociais?"
    ),
}

_LETRA: Final = r"A-ZÁÉÍÓÚÂÊÔÃÕÇ"
_NOME_LUGAR: Final = (
    rf"[{_LETRA}][\wÀ-ÿ'-]+(?:\s+(?:de|do|da|dos|das)?\s*[{_LETRA}][\wÀ-ÿ'-]+){{0,3}}"
    r"(?:\s*[/-]\s*[A-Z]{2})?"
)
_CIDADE: Final = re.compile(
    r"\b(?:somos|sou|ficamos|fica|estamos|atuamos|atuo|trabalhamos|trabalho|imobili[aá]ria|"
    r"aqui)\s+(?:de|em|no|na|do|da|nos|nas|pela|pelo)\s+(?:regi[aã]o\s+(?:de|do|da)\s+)?"
    rf"({_NOME_LUGAR})"
)
_CIDADE_CURTA: Final = re.compile(rf"^\s*(?:em|de|no|na)?\s*({_NOME_LUGAR})\s*[.!]?\s*$")
_NUM_IMOVEIS: Final = re.compile(
    r"\b(\d{1,3}(?:\.\d{3})*|\d+)\s*(mil\s+)?(imoveis|casas|unidades|apartamentos|aptos|"
    r"contratos|propriedades|anuncios)\b"
)
_NUM_SOLTO: Final = re.compile(r"\b(\d{1,3}(?:\.\d{3})*|\d+)\s*(mil)?\b")
_PORTE_PALAVRA: Final = re.compile(
    r"\b(carteira|imobiliaria|operacao|empresa)\s+(e\s+)?(bem\s+)?(pequena|media|grande)\b"
)
_PERFIL_A: Final = re.compile(
    r"\b(xml|feed|portal|portais|zap|vivareal|viva real|olx|crm|site|sistema|software|vrsync)\b"
)
_PERFIL_B: Final = re.compile(
    r"\b(instagram|facebook|redes sociais|rede social|planilha|manual|manualmente|caderno|papel|"
    r"whatsapp mesmo|no braco)\b"
)
_MARCADOR_ORIGEM: Final = re.compile(r"#origem[:=]\s*([a-z_]+)")
_ORIGENS: Final[tuple[tuple[re.Pattern[str], Origem], ...]] = (
    (
        re.compile(r"\b(indica\w*|me falaram|recomend\w*|um amigo|uma amiga|colega)\b"),
        Origem.INDICACAO,
    ),
    (re.compile(r"\b(grupo|comunidade)\b"), Origem.GRUPO_SOCIAL),
    (
        re.compile(
            r"\b(voces me (mandaram|chamaram|ligaram|procuraram|escreveram)|recebi (o |um )?"
            r"(contato|mensagem|e-?mail) de voces|retornando (o )?contato)\b"
        ),
        Origem.PROSPECCAO_DIRETA,
    ),
    (re.compile(r"\b(site|landing|pagina|vitrine|anuncio|vi voces na internet)\b"), Origem.LANDING),
)
_DORES: Final[tuple[tuple[re.Pattern[str], Dor], ...]] = (
    (
        re.compile(
            r"\b(fora do horario|de noite|a noite|madrugada|fim de semana|final de semana|"
            r"feriado|domingo)\b"
        ),
        Dor.FORA_DO_HORARIO,
    ),
    (
        re.compile(r"\b(demor\w*|tempo de resposta|respond\w* tarde|perde\w* (o )?cliente)\b"),
        Dor.DEMORA_NA_RESPOSTA,
    ),
    (
        re.compile(
            r"\b(muita mensage\w*|muitas mensage\w*|volume|nao (damos|dou) conta|sobrecarreg\w*)\b"
        ),
        Dor.VOLUME_DE_MENSAGENS,
    ),
    (re.compile(r"\b(curios\w*|nao qualific\w*|perde\w* tempo|so pergunta\w*)\b"), Dor.CURIOSOS),
    (re.compile(r"\b(desatualizad\w*|catalogo errado|preco errado)\b"), Dor.CATALOGO_DESATUALIZADO),
)


@dataclass(frozen=True, slots=True)
class Dados:
    """O que a triagem já sabe (lido da ficha) e o que achou nesta mensagem."""

    cidade_regiao: str | None = None
    porte_carteira: Porte | None = None
    perfil_operacao: Perfil = Perfil.INDEFINIDO
    dor_principal: Dor | None = None

    def falta(self, campo: Campo) -> bool:
        if campo is Campo.CIDADE:
            return not self.cidade_regiao
        if campo is Campo.PORTE:
            return self.porte_carteira is None
        return self.perfil_operacao is Perfil.INDEFINIDO

    @property
    def completa(self) -> bool:
        return not any(self.falta(c) for c in ORDEM_PERGUNTAS)


def porte_por_numero(imoveis: int, faixas: Triagem) -> Porte:
    if imoveis <= faixas.pequena_ate:
        return Porte.PEQUENA
    return Porte.MEDIA if imoveis <= faixas.media_ate else Porte.GRANDE


def _inteiro(numero: str, mil: str | None) -> int:
    valor = int(numero.replace(".", ""))
    return valor * 1000 if mil else valor


def _porte(dobrado: str, faixas: Triagem, *, perguntado: bool) -> Porte | None:
    achou = _NUM_IMOVEIS.search(dobrado)
    if achou:
        return porte_por_numero(_inteiro(achou.group(1), achou.group(2)), faixas)
    palavra = _PORTE_PALAVRA.search(dobrado)
    if palavra:
        return Porte(palavra.group(4))
    if perguntado:
        solto = _NUM_SOLTO.search(dobrado)
        if solto:
            return porte_por_numero(_inteiro(solto.group(1), solto.group(2)), faixas)
    return None


def _perfil(dobrado: str) -> Perfil:
    a, b = bool(_PERFIL_A.search(dobrado)), bool(_PERFIL_B.search(dobrado))
    if a:
        return Perfil.A_XML_SITE
    return Perfil.B_MANUAL_REDES if b else Perfil.INDEFINIDO


def _cidade(texto: str, *, perguntado: bool) -> str | None:
    achou = _CIDADE.search(texto) or (_CIDADE_CURTA.match(texto) if perguntado else None)
    if achou is None:
        return None
    return " ".join(achou.group(1).split())[:CIDADE_MAX] or None


def extrair(
    texto: str, anterior: Dados, faixas: Triagem, *, ultima_pergunta: Campo | None
) -> Dados:
    """Junta o que esta mensagem traz ao que a ficha já tinha (o que já tinha não é apagado)."""
    dobrado = fold(texto)
    cidade = anterior.cidade_regiao or _cidade(texto, perguntado=ultima_pergunta is Campo.CIDADE)
    porte = anterior.porte_carteira or _porte(
        dobrado, faixas, perguntado=ultima_pergunta is Campo.PORTE
    )
    perfil = anterior.perfil_operacao
    if perfil is Perfil.INDEFINIDO:
        perfil = _perfil(dobrado)
    dor = anterior.dor_principal or next((d for p, d in _DORES if p.search(dobrado)), None)
    return Dados(cidade, porte, perfil, dor)


def origem_da_primeira(texto: str) -> Origem:
    """Origem pela primeira mensagem: marcador `#origem:<valor>` pré-preenchido no link, senão
    pistas do texto; nada reconhecido → `outro`. Editável na ficha do painel."""
    dobrado = fold(texto)
    marcador = _MARCADOR_ORIGEM.search(dobrado)
    if marcador and marcador.group(1) in {o.value for o in Origem}:
        return Origem(marcador.group(1))
    return next((o for p, o in _ORIGENS if p.search(dobrado)), Origem.OUTRO)


def proxima_pergunta(dados: Dados, feitas: frozenset[Campo]) -> Campo | None:
    """O primeiro campo que falta e ainda não foi perguntado (cada campo, uma vez só), se ainda
    cabe pergunta (no máximo `MAX_PERGUNTAS` na conversa)."""
    if len(feitas) >= MAX_PERGUNTAS:
        return None
    return next((c for c in ORDEM_PERGUNTAS if dados.falta(c) and c not in feitas), None)
