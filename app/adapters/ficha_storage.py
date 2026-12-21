"""Onde ficam as fotos da Ficha Web (D137): interface `FichaFotoStorage` + disco local.

Separado das imagens privadas do chat (D101): pasta própria (`<MEDIA_STORAGE_DIR>/ficha`) e
chave própria, `<tenant_id>/<hash>.<webp|jpg>`, montada pelo servidor a partir do conteúdo.
A conferência da chave se repete aqui (outra imobiliária, `..`, subpasta ou extensão estranha
são recusadas antes de tocar no disco). Quem serve o arquivo é a rota `/m/...`, que confere a
imobiliária, o imóvel aprovado e o hash no banco antes de chamar `load`.
"""

from __future__ import annotations

import asyncio
import re
import uuid
from pathlib import Path
from typing import Final, Protocol

from app.adapters.media_storage import MediaStorageError, _io_failure, _write

SUBPASTA: Final = "ficha"
_KEY: Final = re.compile(
    r"^(?P<tenant>[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})/"
    r"[0-9a-f]{16}\.(?:webp|jpg)$"
)


def foto_key(tenant_id: uuid.UUID, hash_: str, extensao: str) -> str:
    key = f"{tenant_id}/{hash_}.{extensao}"
    check_key(tenant_id, key)
    return key


def check_key(tenant_id: uuid.UUID, key: str) -> None:
    found = _KEY.fullmatch(key)
    if found is None or found.group("tenant") != str(tenant_id):
        raise MediaStorageError("chave de foto inválida ou de outra imobiliária")


class FichaFotoStorage(Protocol):
    async def save(self, tenant_id: uuid.UUID, key: str, content: bytes) -> None: ...

    async def load(self, tenant_id: uuid.UUID, key: str) -> bytes: ...

    async def delete(self, tenant_id: uuid.UUID, key: str) -> bool: ...


class LocalFichaFotoStorage:
    """Disco local: `<MEDIA_STORAGE_DIR>/ficha/<tenant>/<hash>.<ext>` (volume `media`)."""

    def __init__(self, media_root: Path | str) -> None:
        self.root = (Path(media_root) / SUBPASTA).resolve()

    def _path(self, tenant_id: uuid.UUID, key: str) -> Path:
        check_key(tenant_id, key)
        path = (self.root / key).resolve()
        if path.parent != self.root / str(tenant_id):
            raise MediaStorageError("caminho de foto fora da pasta da imobiliária")
        return path

    async def save(self, tenant_id: uuid.UUID, key: str, content: bytes) -> None:
        path = self._path(tenant_id, key)
        try:
            await asyncio.to_thread(_write, path, content)
        except OSError as exc:
            raise _io_failure("gravar", exc) from exc

    async def load(self, tenant_id: uuid.UUID, key: str) -> bytes:
        path = self._path(tenant_id, key)
        try:
            return await asyncio.to_thread(path.read_bytes)
        except FileNotFoundError as exc:
            raise MediaStorageError("foto não encontrada") from exc
        except OSError as exc:
            raise _io_failure("ler", exc) from exc

    async def delete(self, tenant_id: uuid.UUID, key: str) -> bool:
        path = self._path(tenant_id, key)
        try:
            await asyncio.to_thread(path.unlink)
        except FileNotFoundError:
            return False
        except OSError as exc:
            raise _io_failure("apagar", exc) from exc
        return True


class MemoryFichaFotoStorage:
    """Dublê para testes sem disco (mesma conferência de chave)."""

    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}

    async def save(self, tenant_id: uuid.UUID, key: str, content: bytes) -> None:
        check_key(tenant_id, key)
        self.files[key] = content

    async def load(self, tenant_id: uuid.UUID, key: str) -> bytes:
        check_key(tenant_id, key)
        if key not in self.files:
            raise MediaStorageError("foto não encontrada")
        return self.files[key]

    async def delete(self, tenant_id: uuid.UUID, key: str) -> bool:
        check_key(tenant_id, key)
        return self.files.pop(key, None) is not None
