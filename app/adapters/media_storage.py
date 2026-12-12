"""Onde ficam as imagens do chat (D101): interface `MediaStorage` + disco local.

Nada aqui tem URL pública: quem serve a imagem é o endpoint autenticado (app ou painel), que
confere RLS e papel antes de chamar `load`. A chave é sempre `<tenant_id>/<media_id>.<ext>`,
montada pelo servidor (`storage_key`), e o disco confere de novo: chave de outra imobiliária,
caminho com `..`, subpasta ou extensão estranha é recusada antes de tocar no sistema de arquivos.
Arquivos e pastas são criados só para o dono do processo (0600/0700).

Falha do disco (sem espaço, permissão, E/S) vira `MediaStorageIOError`: mensagem fixa, sem
caminho, e o log leva só o tipo do erro. Escrita que falha não deixa `.tmp` para trás; quem
chama decide se tenta de novo (o expurgo tenta na rodada seguinte).
"""

from __future__ import annotations

import asyncio
import os
import re
import uuid
from pathlib import Path
from typing import Final, Protocol

from app.core.logging import get_logger
from app.domain.media import EXTENSIONS

log = get_logger(__name__)

_KEY: Final = re.compile(
    r"^(?P<tenant>[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})/"
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\.(?P<ext>[a-z]{3,4})$"
)


class MediaStorageError(Exception):
    """Chave inválida, de outra imobiliária ou arquivo ausente."""


class MediaStorageIOError(MediaStorageError):
    """O disco falhou (sem espaço, permissão, E/S). Passageiro: dá para tentar de novo."""


def _io_failure(operation: str, exc: OSError) -> MediaStorageIOError:
    log.warning("midia_disco_falhou", operacao=operation, error_type=type(exc).__name__)
    return MediaStorageIOError(f"falha do disco ao {operation} a imagem")


def storage_key(tenant_id: uuid.UUID, media_id: uuid.UUID, extension: str) -> str:
    return f"{tenant_id}/{media_id}.{extension}"


def check_key(tenant_id: uuid.UUID, key: str) -> None:
    match = _KEY.fullmatch(key)
    if match is None or match["tenant"] != str(tenant_id):
        raise MediaStorageError("chave de mídia inválida para esta imobiliária")
    if match["ext"] not in EXTENSIONS.values():
        raise MediaStorageError("extensão de mídia não permitida")


class MediaStorage(Protocol):
    async def save(self, tenant_id: uuid.UUID, key: str, content: bytes) -> None: ...

    async def load(self, tenant_id: uuid.UUID, key: str) -> bytes: ...

    async def delete(self, tenant_id: uuid.UUID, key: str) -> bool:
        """Apaga o arquivo; `False` se já não existia (expurgo repetido não é erro).
        Falha do disco levanta `MediaStorageIOError` (o arquivo pode continuar lá)."""
        ...


class LocalMediaStorage:
    """Disco local (volume `media` no docker-compose; `MEDIA_STORAGE_DIR`)."""

    def __init__(self, root: Path | str) -> None:
        self.root = Path(root).resolve()

    def _path(self, tenant_id: uuid.UUID, key: str) -> Path:
        check_key(tenant_id, key)
        path = (self.root / key).resolve()
        if path.parent != self.root / str(tenant_id):  # cinto e suspensório contra traversal
            raise MediaStorageError("caminho de mídia fora da pasta da imobiliária")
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
            raise MediaStorageError("arquivo de mídia não encontrado") from exc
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


def _write(path: Path, content: bytes) -> None:
    """Grava em `.tmp` e renomeia: nunca fica meio arquivo com o nome final, e uma falha no
    meio (disco cheio, permissão) apaga o `.tmp` antes de repassar o erro."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(content)
        temporary.replace(path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


class MemoryMediaStorage:
    """Dublê para testes que não querem disco (mesma conferência de chave)."""

    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}

    async def save(self, tenant_id: uuid.UUID, key: str, content: bytes) -> None:
        check_key(tenant_id, key)
        self.files[key] = content

    async def load(self, tenant_id: uuid.UUID, key: str) -> bytes:
        check_key(tenant_id, key)
        if key not in self.files:
            raise MediaStorageError("arquivo de mídia não encontrado")
        return self.files[key]

    async def delete(self, tenant_id: uuid.UUID, key: str) -> bool:
        check_key(tenant_id, key)
        return self.files.pop(key, None) is not None
