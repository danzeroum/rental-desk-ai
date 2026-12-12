"""HTTP das imagens do chat (D101), igual no app (Bearer) e no painel (cookie).

- `read_capped`: lê o upload em pedaços e para em 5 MB + 1 byte (nada maior chega à memória
  inteira; o resto vira 413 na conferência do domínio).
- `image_response`: devolve os bytes com `Cache-Control: private, no-store` (nem o navegador,
  nem proxy, nem o app guardam cópia), `nosniff` e `inline` sem nome de arquivo.
"""

from __future__ import annotations

from typing import Final

from fastapi.responses import Response
from starlette.datastructures import UploadFile

from app.domain.media import MAX_BYTES

CHUNK: Final = 64 * 1024
NO_STORE: Final = {
    "Cache-Control": "private, no-store, max-age=0",
    "Pragma": "no-cache",
    "X-Content-Type-Options": "nosniff",
    "Content-Disposition": "inline",
    "Cross-Origin-Resource-Policy": "same-origin",
}


async def read_capped(upload: UploadFile, limit: int = MAX_BYTES) -> bytes:
    """Até `limit + 1` bytes: o suficiente para o domínio saber que passou do limite."""
    parts: list[bytes] = []
    size = 0
    while size <= limit:
        chunk = await upload.read(min(CHUNK, limit + 1 - size))
        if not chunk:
            break
        parts.append(chunk)
        size += len(chunk)
    await upload.close()
    return b"".join(parts)


def image_response(content: bytes, mime_type: str) -> Response:
    return Response(content, media_type=mime_type, headers=NO_STORE)
