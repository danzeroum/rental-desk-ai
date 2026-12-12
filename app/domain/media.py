"""Imagens no chat (D101): conferência do arquivo e limpeza de metadados, sem I/O.

- Só JPEG, PNG e WebP, até 5 MB, reconhecidos pelos *magic bytes* (o `Content-Type` e a
  extensão que o navegador ou o app mandam não valem nada aqui).
- O arquivo é decodificado e regravado do zero pelo Pillow: EXIF (GPS, câmera, data), XMP,
  perfil ICC e blocos de texto do PNG ficam para trás. A orientação do EXIF é aplicada antes,
  para a foto não sair deitada. Animação vira o primeiro quadro.
- Imagem gigante em pixels (bomba de descompressão) é recusada antes de decodificar.
"""

from __future__ import annotations

import hashlib
import io
import warnings
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Final

from PIL import Image, ImageOps, UnidentifiedImageError

MAX_BYTES: Final = 5 * 1024 * 1024
MAX_PIXELS: Final = 40_000_000
"""40 megapixels: sobra para qualquer câmera de celular e barra a bomba de descompressão."""
MAX_CAPTION: Final = 1024
"""Limite da legenda de imagem na Cloud API do WhatsApp."""
JPEG_QUALITY: Final = 88
PURGED_NOTICE: Final = "Imagem removida pela política de retenção"
MIME_TYPES: Final = ("image/jpeg", "image/png", "image/webp")
EXTENSIONS: Final = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}
_PIL_FORMAT: Final = {"image/jpeg": "JPEG", "image/png": "PNG", "image/webp": "WEBP"}

TOO_LARGE: Final = "A imagem passa de 5 MB. Envie uma foto menor."
UNSUPPORTED: Final = "Envie uma imagem JPG, PNG ou WebP."
BROKEN: Final = "Não foi possível abrir esta imagem. Tente outra foto."
EMPTY: Final = "Escolha uma imagem para enviar."


class MediaRejectedError(ValueError):
    """Arquivo recusado. `status` segue o envelope da API: 413 (grande) ou 415 (tipo)."""

    def __init__(self, code: str, status: int, message: str) -> None:
        super().__init__(message)
        self.code, self.status, self.message = code, status, message


@dataclass(frozen=True)
class CleanImage:
    content: bytes = field(repr=False)
    mime_type: str
    sha256: str
    width: int
    height: int

    @property
    def size_bytes(self) -> int:
        return len(self.content)

    @property
    def extension(self) -> str:
        return EXTENSIONS[self.mime_type]


def sniff(content: bytes) -> str | None:
    """Tipo pelo começo do arquivo, ou `None` se não for JPEG, PNG nem WebP."""
    if content.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if len(content) >= 12 and content[:4] == b"RIFF" and content[8:12] == b"WEBP":  # noqa: PLR2004
        return "image/webp"
    return None


def check_upload(content: bytes) -> str:
    """Tamanho e tipo, antes de decodificar qualquer coisa. Devolve o tipo reconhecido."""
    if not content:
        raise MediaRejectedError("VALIDATION_ERROR", 422, EMPTY)
    if len(content) > MAX_BYTES:
        raise MediaRejectedError("MEDIA_TOO_LARGE", 413, TOO_LARGE)
    mime_type = sniff(content)
    if mime_type is None:
        raise MediaRejectedError("MEDIA_UNSUPPORTED_TYPE", 415, UNSUPPORTED)
    return mime_type


def sanitize(content: bytes) -> CleanImage:
    """Confere o arquivo e devolve a imagem regravada sem nenhum metadado."""
    mime_type = check_upload(content)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(content), formats=[_PIL_FORMAT[mime_type]]) as source:
                if source.width * source.height > MAX_PIXELS:
                    raise MediaRejectedError("MEDIA_UNSUPPORTED_TYPE", 415, BROKEN)
                source.seek(0)
                image = ImageOps.exif_transpose(source)
                image.load()
    except MediaRejectedError:
        raise
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError,
            Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:  # fmt: skip
        raise MediaRejectedError("MEDIA_UNSUPPORTED_TYPE", 415, BROKEN) from exc
    cleaned = _encode(image, mime_type)
    if len(cleaned) > MAX_BYTES:  # PNG regravado pode crescer um pouco
        raise MediaRejectedError("MEDIA_TOO_LARGE", 413, TOO_LARGE)
    return CleanImage(cleaned, mime_type, hashlib.sha256(cleaned).hexdigest(),
                      image.width, image.height)  # fmt: skip


def _pixels_only(image: Image.Image, modes: frozenset[str], fallback: str) -> Image.Image:
    """Cópia só com os pixels: `info` vazio, para nenhum gravador do Pillow reaproveitar
    `exif`, `icc_profile`, `xmp` ou texto do arquivo original."""
    fresh = image.convert(fallback) if image.mode not in modes else image.copy()
    fresh.info = {}
    return fresh


def _encode(image: Image.Image, mime_type: str) -> bytes:
    buffer = io.BytesIO()
    if mime_type == "image/jpeg":
        _pixels_only(image, frozenset({"RGB", "L"}), "RGB").save(
            buffer, format="JPEG", quality=JPEG_QUALITY, optimize=True
        )
    elif mime_type == "image/png":
        _pixels_only(image, frozenset({"RGB", "RGBA", "L", "LA"}), "RGBA").save(
            buffer, format="PNG", optimize=True
        )
    else:
        _pixels_only(image, frozenset({"RGB", "RGBA"}), "RGBA").save(
            buffer, format="WEBP", quality=JPEG_QUALITY
        )
    return buffer.getvalue()


def caption_problem(caption: str | None) -> str | None:
    if caption is not None and "\x00" in caption:  # o Postgres recusa; antes virava 500
        return "A legenda tem um caractere inválido. Apague e escreva de novo."
    if caption is not None and len(caption) > MAX_CAPTION:
        return f"A legenda passa de {MAX_CAPTION} caracteres."
    return None


def expires_at(now: datetime, days: int) -> datetime:
    """Fim da retenção da imagem (MEDIA_RETENTION_DAYS)."""
    return now + timedelta(days=days)


def is_purged(purged_at: datetime | None) -> bool:
    return purged_at is not None


# --- Imagem recebida do cliente (D102) --------------------------------------------------

RECEIVED: Final = "received"
PENDING: Final = "pending"
NOT_RECEIVED: Final = "not_received"
PENDING_NOTICE: Final = "Recebendo a imagem do cliente…"
NOT_RECEIVED_NOTICE: Final = (
    "Imagem do cliente não recebida: arquivo inválido, acima de 5 MB ou indisponível no canal."
)
UNSUPPORTED_MEDIA_NOTICE: Final = (
    "O cliente mandou um arquivo que o sistema não abre (vídeo, documento, figurinha ou "
    "localização). Peça para descrever por texto."
)


def image_status(*, stored: bool, channel_ref: bool) -> str:
    """Situação de uma mensagem de imagem: guardada, ainda baixando ou não recebida."""
    if stored:
        return RECEIVED
    return PENDING if channel_ref else NOT_RECEIVED


def image_notice(status: str) -> str | None:
    return {PENDING: PENDING_NOTICE, NOT_RECEIVED: NOT_RECEIVED_NOTICE}.get(status)
