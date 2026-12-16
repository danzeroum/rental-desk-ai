"""Formatação segura do texto da conversa (D107): *negrito*, _itálico_ e links https.

Módulo puro: quebra o texto em trechos tipados. Quem desenha (filtro Jinja do test-drive ou
`webchat.js`) escapa cada trecho e nunca interpreta HTML vindo do texto.

- Só `https://` com domínio vira link. `http://`, `javascript:`, `data:` e qualquer outro
  esquema ficam como texto comum.
- A pontuação final (`.`, `,`, `;`, `:`, `!`, `?`, `)`) fica fora do link: o ponto no fim
  da frase não entra no endereço.
- Aspas, `<` e `>` encerram o link (não entram no `href`).
- Negrito e itálico valem só fora dos links e não se aninham. `_` colado em letra ou número
  (`nome_do_arquivo`) não vira itálico.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum
from typing import Final
from urllib.parse import urlsplit


class Kind(StrEnum):
    TEXT = "text"
    BOLD = "bold"
    ITALIC = "italic"
    LINK = "link"


@dataclass(frozen=True)
class Piece:
    kind: Kind
    text: str


_LINK: Final = re.compile(r"https://[^\s<>\"'`]+")
_TRAILING: Final = ".,;:!?)"
_STYLE: Final = re.compile(r"\*([^*\n]+)\*|(?<![\w])_([^_\n]+)_(?![\w])")


def _safe_link(candidate: str) -> bool:
    parts = urlsplit(candidate)
    return parts.scheme == "https" and bool(parts.hostname) and "\\" not in candidate


def _styled(text: str) -> list[Piece]:
    pieces: list[Piece] = []
    position = 0
    for match in _STYLE.finditer(text):
        if match.start() > position:
            pieces.append(Piece(Kind.TEXT, text[position : match.start()]))
        bold, italic = match.groups()
        pieces.append(Piece(Kind.BOLD, bold) if bold else Piece(Kind.ITALIC, italic))
        position = match.end()
    if position < len(text):
        pieces.append(Piece(Kind.TEXT, text[position:]))
    return pieces


def split_message(text: str) -> list[Piece]:
    """Trechos na ordem do texto; juntar o `text` de todos devolve o texto sem os marcadores."""
    pieces: list[Piece] = []
    position = 0
    for match in _LINK.finditer(text):
        url = match.group(0).rstrip(_TRAILING)
        if not _safe_link(url):
            continue
        pieces.extend(_styled(text[position : match.start()]))
        pieces.append(Piece(Kind.LINK, url))
        position = match.start() + len(url)
    pieces.extend(_styled(text[position:]))
    return _merge_text(pieces)


def _merge_text(pieces: list[Piece]) -> list[Piece]:
    merged: list[Piece] = []
    for piece in pieces:
        if merged and piece.kind is Kind.TEXT and merged[-1].kind is Kind.TEXT:
            merged[-1] = Piece(Kind.TEXT, merged[-1].text + piece.text)
        elif piece.text:
            merged.append(piece)
    return merged
