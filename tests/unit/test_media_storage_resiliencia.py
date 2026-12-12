"""Disco que falha de propósito no `LocalMediaStorage` (D101/D102, adendo D103).

Escrita com disco cheio ou sem permissão não deixa `.tmp` nem arquivo parcial; leitura e
exclusão distinguem "não existe" (idempotente) de "o disco falhou" (`MediaStorageIOError`,
passageiro); chave inválida nunca toca o disco; nenhum log leva caminho, chave ou conteúdo.
Tudo em `tmp_path` com monkeypatch determinístico (nada de chmod nem de disco de verdade cheio).
"""

from __future__ import annotations

import errno
import os
import uuid
from collections.abc import MutableMapping
from pathlib import Path
from typing import Any

import pytest
import structlog

from app.adapters import media_storage as module
from app.adapters.media_storage import (
    LocalMediaStorage,
    MediaStorageError,
    MediaStorageIOError,
    MemoryMediaStorage,
    check_key,
    storage_key,
)

TENANT = uuid.UUID("11111111-1111-4111-8111-111111111111")
OTHER = uuid.UUID("22222222-2222-4222-8222-222222222222")
JPEG = b"\xff\xd8\xff" + b"pixels" * 100


def _key(ext: str = "jpg") -> str:
    return storage_key(TENANT, uuid.uuid4(), ext)


def _files(root: Path) -> list[str]:
    return sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file())


def _no_leak(logs: list[MutableMapping[str, Any]], key: str, root: Path) -> None:
    blob = repr(logs)
    assert key not in blob and str(root) not in blob and "pixels" not in blob


# --- Escrita ----------------------------------------------------------------------------------


class _FailingHandle:
    """Arquivo cuja escrita falha no meio (depois de criar o `.tmp`)."""

    def __init__(self, fd: int, error: OSError) -> None:
        self.fd, self.error = fd, error

    def __enter__(self) -> _FailingHandle:
        return self

    def __exit__(self, *_: object) -> None:
        os.close(self.fd)

    def write(self, _: bytes) -> int:
        raise self.error


@pytest.mark.parametrize(
    "error",
    [
        OSError(errno.ENOSPC, "No space left on device"),
        PermissionError(errno.EACCES, "Permission denied"),
        OSError(errno.EIO, "Input/output error"),
    ],
    ids=["disco-cheio", "sem-permissao", "erro-de-es"],
)
async def test_failed_write_leaves_no_partial_or_temporary_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: OSError
) -> None:
    store = LocalMediaStorage(tmp_path)
    key = _key()
    monkeypatch.setattr(os, "fdopen", lambda fd, _mode: _FailingHandle(fd, error))
    with structlog.testing.capture_logs() as logs, pytest.raises(MediaStorageIOError) as raised:
        await store.save(TENANT, key, JPEG)
    assert _files(tmp_path) == []  # nem `.tmp`, nem meio arquivo com o nome final
    assert str(tmp_path) not in str(raised.value)
    assert logs == [{"event": "midia_disco_falhou", "operacao": "gravar",
                     "error_type": type(error).__name__, "log_level": "warning"}]  # fmt: skip
    _no_leak(logs, key, tmp_path)


async def test_failed_rename_removes_the_temporary_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = LocalMediaStorage(tmp_path)

    def refuse(self: Path, target: Path) -> Path:
        raise PermissionError(errno.EPERM, "Operation not permitted")

    monkeypatch.setattr(Path, "replace", refuse)
    with pytest.raises(MediaStorageIOError):
        await store.save(TENANT, _key(), JPEG)
    assert _files(tmp_path) == []


async def test_failed_folder_creation_is_an_io_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = LocalMediaStorage(tmp_path)

    def refuse(self: Path, **_: object) -> None:
        raise PermissionError(errno.EACCES, "Permission denied")

    monkeypatch.setattr(Path, "mkdir", refuse)
    with pytest.raises(MediaStorageIOError):
        await store.save(TENANT, _key(), JPEG)
    assert _files(tmp_path) == []


async def test_a_failed_write_keeps_the_previous_good_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = LocalMediaStorage(tmp_path)
    key = _key()
    await store.save(TENANT, key, JPEG)
    error = OSError(errno.ENOSPC, "No space left on device")
    monkeypatch.setattr(os, "fdopen", lambda fd, _mode: _FailingHandle(fd, error))
    with pytest.raises(MediaStorageIOError):
        await store.save(TENANT, key, b"outra coisa")
    monkeypatch.undo()
    assert await store.load(TENANT, key) == JPEG
    assert _files(tmp_path) == [key]


async def test_io_error_is_still_a_media_storage_error_for_old_callers(tmp_path: Path) -> None:
    assert issubclass(MediaStorageIOError, MediaStorageError)


# --- Leitura ----------------------------------------------------------------------------------


async def test_missing_file_is_not_found_not_an_io_failure(tmp_path: Path) -> None:
    store = LocalMediaStorage(tmp_path)
    with structlog.testing.capture_logs() as logs, pytest.raises(MediaStorageError) as raised:
        await store.load(TENANT, _key())
    assert type(raised.value) is MediaStorageError
    assert logs == []  # não encontrado não é falha do disco


@pytest.mark.parametrize(
    "error",
    [PermissionError(errno.EACCES, "Permission denied"), OSError(errno.EIO, "I/O error")],
    ids=["sem-permissao", "erro-de-es"],
)
async def test_read_failure_is_an_io_error_without_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: OSError
) -> None:
    store = LocalMediaStorage(tmp_path)
    key = _key()
    await store.save(TENANT, key, JPEG)

    def refuse(self: Path) -> bytes:
        raise error

    monkeypatch.setattr(Path, "read_bytes", refuse)
    with structlog.testing.capture_logs() as logs, pytest.raises(MediaStorageIOError) as raised:
        await store.load(TENANT, key)
    assert str(tmp_path) not in str(raised.value) and key not in str(raised.value)
    assert [entry["operacao"] for entry in logs] == ["ler"]
    _no_leak(logs, key, tmp_path)


# --- Chave ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "key",
    [
        f"{TENANT}/../{OTHER}/{uuid.uuid4()}.jpg",
        f"/etc/{uuid.uuid4()}.jpg",
        f"{TENANT}/{uuid.uuid4()}.jpg\x00.png",
        f"{TENANT}/sub/{uuid.uuid4()}.jpg",
        f"{OTHER}/{uuid.uuid4()}.jpg",
        f"{TENANT}/{uuid.uuid4()}.exe",
        f"{TENANT}/{uuid.uuid4()}.gif",
        "",
    ],
    ids=["ponto-ponto", "absoluto", "nulo", "subpasta", "outra-imobiliaria", "exe", "gif", "vazio"],
)
async def test_bad_keys_never_touch_the_disk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, key: str
) -> None:
    store = LocalMediaStorage(tmp_path)

    def forbidden(*_: object, **__: object) -> None:
        raise AssertionError("tocou no disco com chave inválida")

    monkeypatch.setattr(module, "_write", forbidden)
    monkeypatch.setattr(Path, "read_bytes", forbidden)
    monkeypatch.setattr(Path, "unlink", forbidden)
    for call in (store.save(TENANT, key, JPEG), store.load(TENANT, key), store.delete(TENANT, key)):
        with pytest.raises(MediaStorageError) as raised:
            await call
        assert type(raised.value) is MediaStorageError  # recusa, não falha do disco
    assert _files(tmp_path) == []


async def test_resolved_path_outside_the_tenant_folder_is_refused(tmp_path: Path) -> None:
    """Cinto e suspensório: mesmo uma chave válida cuja pasta é um link para fora é recusada."""
    outside = tmp_path / "fora"
    outside.mkdir()
    root = tmp_path / "midia"
    root.mkdir()
    (root / str(TENANT)).symlink_to(outside, target_is_directory=True)
    store = LocalMediaStorage(root)
    with pytest.raises(MediaStorageError, match="fora da pasta"):
        await store.save(TENANT, _key(), JPEG)
    assert list(outside.iterdir()) == []


def test_extension_must_be_one_of_the_sanitized_formats() -> None:
    check_key(TENANT, _key("webp"))
    with pytest.raises(MediaStorageError, match="extensão"):
        check_key(TENANT, _key("tiff"))


# --- Exclusão ---------------------------------------------------------------------------------


async def test_delete_is_idempotent_when_the_file_is_already_gone(tmp_path: Path) -> None:
    store = LocalMediaStorage(tmp_path)
    key = _key()
    await store.save(TENANT, key, JPEG)
    assert await store.delete(TENANT, key) is True
    with structlog.testing.capture_logs() as logs:
        assert await store.delete(TENANT, key) is False
    assert logs == []


@pytest.mark.parametrize(
    "error",
    [PermissionError(errno.EACCES, "Permission denied"), OSError(errno.EROFS, "Read-only")],
    ids=["sem-permissao", "somente-leitura"],
)
async def test_delete_failure_is_an_io_error_and_keeps_the_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: OSError
) -> None:
    store = LocalMediaStorage(tmp_path)
    key = _key()
    await store.save(TENANT, key, JPEG)

    def refuse(self: Path, missing_ok: bool = False) -> None:
        raise error

    monkeypatch.setattr(Path, "unlink", refuse)
    with structlog.testing.capture_logs() as logs, pytest.raises(MediaStorageIOError):
        await store.delete(TENANT, key)
    monkeypatch.undo()
    assert _files(tmp_path) == [key]  # o arquivo segue lá: quem chama não pode dar por apagado
    assert [entry["operacao"] for entry in logs] == ["apagar"]
    _no_leak(logs, key, tmp_path)


# --- Dublê em memória (mesmo contrato) --------------------------------------------------------


async def test_memory_storage_follows_the_same_contract() -> None:
    store = MemoryMediaStorage()
    key = _key()
    await store.save(TENANT, key, JPEG)
    assert await store.load(TENANT, key) == JPEG
    assert await store.delete(TENANT, key) is True
    assert await store.delete(TENANT, key) is False
    with pytest.raises(MediaStorageError):
        await store.load(TENANT, key)
    with pytest.raises(MediaStorageError):
        await store.save(OTHER, key, JPEG)
