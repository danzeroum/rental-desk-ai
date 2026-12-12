"""Expurgo das imagens com disco que falha de propósito (D101, adendo D103), contra o Postgres
real sob FORCE RLS e sem BYPASSRLS.

- falha ao apagar NÃO marca `purged_at` (a imagem segue no disco e volta na próxima rodada);
- uma imagem com problema não para as outras, nem a imobiliária as demais;
- arquivo que já não existe é expurgo idempotente (marca e não fica em laço de erro);
- nada vencido, ou ainda dentro do prazo: intocado;
- log e trilha só com contagens e tipo do erro (sem chave, caminho ou dado pessoal).
"""

from __future__ import annotations

import errno
import hashlib
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import structlog
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.adapters.media_storage import (
    LocalMediaStorage,
    MediaStorageError,
    MediaStorageIOError,
    MemoryMediaStorage,
    storage_key,
)
from app.core.rls import tenant_session
from app.models import AuditLog, ConversationMedia, Message
from app.models.enums import Direction
from app.workers import media_purge
from app.workers.media_purge import delete_files, purge_tenant, run_media_purge
from tests.factories import create_tenant
from tests.integration.app_client import Sessions, create_chat

pytestmark = pytest.mark.integration
NOW = datetime(2026, 12, 12, 12, 0, tzinfo=UTC)
JPEG = b"\xff\xd8\xff" + b"foto-do-cliente" * 20


class FlakyStorage(LocalMediaStorage):
    """Disco local que falha ao apagar as chaves marcadas (e só elas)."""

    def __init__(self, root: Path) -> None:
        super().__init__(root)
        self.broken: dict[str, OSError] = {}
        self.attempts: list[str] = []

    async def delete(self, tenant_id: uuid.UUID, key: str) -> bool:
        self.attempts.append(key)
        if key in self.broken:
            self._path(tenant_id, key)  # mesma conferência de chave
            raise MediaStorageIOError("falha do disco ao apagar a imagem") from self.broken[key]
        return await super().delete(tenant_id, key)


@pytest.fixture
def storage(tmp_path: Path) -> FlakyStorage:
    return FlakyStorage(tmp_path)


async def _tenant(ops: Sessions) -> uuid.UUID:
    return await create_tenant(ops, f"Imobiliária {uuid.uuid4().hex[:6]}")


async def _image(
    app: Sessions, storage: FlakyStorage | MemoryMediaStorage, tenant_id: uuid.UUID, *,
    expires_at: datetime, on_disk: bool = True, key: str | None = None,
) -> str:  # fmt: skip
    """Uma imagem enviada numa conversa: registro no banco e (opcional) arquivo no disco."""
    chat = await create_chat(app, tenant_id)
    key = key or storage_key(tenant_id, uuid.uuid4(), "jpg")
    if on_disk:
        await storage.save(tenant_id, key, JPEG)
    async with tenant_session(app, tenant_id) as session:
        message = Message(
            tenant_id=tenant_id, conversation_id=chat.conversation_id,
            direction=Direction.OUTBOUND, kind="image", body="",
        )  # fmt: skip
        session.add(message)
        await session.flush()
        session.add(ConversationMedia(
            tenant_id=tenant_id, conversation_id=chat.conversation_id, message_id=message.id,
            storage_key=key, mime_type="image/jpeg", size_bytes=len(JPEG),
            sha256=hashlib.sha256(JPEG).hexdigest(), expires_at=expires_at,
        ))  # fmt: skip
    return key


async def _purged(app: Sessions, tenant_id: uuid.UUID) -> dict[str, datetime | None]:
    async with tenant_session(app, tenant_id) as session:
        rows = await session.execute(
            select(ConversationMedia.storage_key, ConversationMedia.purged_at)
        )
        return {row[0]: row[1] for row in rows.all()}


async def _trail(app: Sessions, tenant_id: uuid.UUID) -> list[dict[str, Any]]:
    async with tenant_session(app, tenant_id) as session:
        rows = await session.scalars(
            select(AuditLog.payload).where(AuditLog.event_type == "media_purged")
        )
        return [dict(row) for row in rows]


def _on_disk(storage: LocalMediaStorage, tenant_id: uuid.UUID) -> set[str]:
    folder = storage.root / str(tenant_id)
    return {f"{tenant_id}/{p.name}" for p in folder.glob("*")} if folder.exists() else set()


# --- Falha ao apagar ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "error",
    [PermissionError(errno.EACCES, "Permission denied"), OSError(errno.EIO, "I/O error")],
    ids=["sem-permissao", "erro-de-es"],
)
async def test_failed_delete_is_not_marked_and_the_rest_goes_on(
    app_sessions: Sessions, ops_sessions: Sessions, storage: FlakyStorage, error: OSError
) -> None:
    tenant = await _tenant(ops_sessions)
    due = NOW - timedelta(minutes=1)
    first = await _image(app_sessions, storage, tenant, expires_at=due - timedelta(hours=2))
    stuck = await _image(app_sessions, storage, tenant, expires_at=due - timedelta(hours=1))
    last = await _image(app_sessions, storage, tenant, expires_at=due)
    storage.broken[stuck] = error

    with structlog.testing.capture_logs() as logs:
        assert await purge_tenant(app_sessions, storage, tenant, now=NOW) == 2

    assert storage.attempts == [first, stuck, last]  # não parou na do meio
    state = await _purged(app_sessions, tenant)
    assert state[first] == NOW and state[last] == NOW
    assert state[stuck] is None  # segue pendente: o arquivo ainda está no disco
    assert _on_disk(storage, tenant) == {stuck}
    assert await _trail(app_sessions, tenant) == [{"images": 2, "missing_files": 0}]
    events = [entry["event"] for entry in logs]
    assert events.count("midia_expurgo_falhou") == 1 and "midias_nao_expurgadas" in events
    blob = repr(logs)
    assert stuck not in blob and str(storage.root) not in blob and "foto-do-cliente" not in blob

    del storage.broken[stuck]  # o disco voltou: a rodada seguinte termina o serviço
    assert await purge_tenant(app_sessions, storage, tenant, now=NOW) == 1
    assert (await _purged(app_sessions, tenant))[stuck] == NOW
    assert _on_disk(storage, tenant) == set()


async def test_raw_oserror_from_another_storage_is_handled_the_same_way(
    app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    """Um `MediaStorage` de terceiros pode deixar escapar `OSError` puro."""
    tenant = await _tenant(ops_sessions)
    memory = MemoryMediaStorage()
    key = await _image(app_sessions, memory, tenant, expires_at=NOW - timedelta(days=1))

    async def broken(tenant_id: uuid.UUID, k: str) -> bool:
        raise OSError(errno.EIO, "I/O error")

    setattr(memory, "delete", broken)  # noqa: B010
    assert await purge_tenant(app_sessions, memory, tenant, now=NOW) == 0
    assert (await _purged(app_sessions, tenant))[key] is None
    assert await _trail(app_sessions, tenant) == []  # nada expurgado, nada na trilha


async def test_all_failing_keeps_everything_pending_without_trail(
    app_sessions: Sessions, ops_sessions: Sessions, storage: FlakyStorage
) -> None:
    tenant = await _tenant(ops_sessions)
    keys = [await _image(app_sessions, storage, tenant, expires_at=NOW) for _ in range(2)]
    for key in keys:
        storage.broken[key] = PermissionError(errno.EACCES, "Permission denied")
    assert await purge_tenant(app_sessions, storage, tenant, now=NOW) == 0
    assert set((await _purged(app_sessions, tenant)).values()) == {None}
    assert await _trail(app_sessions, tenant) == []


# --- Arquivo ausente e chave estranha (idempotente) ---------------------------------------------


async def test_file_already_gone_is_marked_once_and_does_not_loop(
    app_sessions: Sessions, ops_sessions: Sessions, storage: FlakyStorage
) -> None:
    tenant = await _tenant(ops_sessions)
    gone = await _image(app_sessions, storage, tenant, expires_at=NOW, on_disk=False)
    with structlog.testing.capture_logs() as logs:
        assert await purge_tenant(app_sessions, storage, tenant, now=NOW) == 1
    assert (await _purged(app_sessions, tenant))[gone] == NOW
    assert await _trail(app_sessions, tenant) == [{"images": 1, "missing_files": 1}]
    assert not [entry for entry in logs if entry["log_level"] == "warning"]
    assert await purge_tenant(app_sessions, storage, tenant, now=NOW) == 0  # sem laço
    assert storage.attempts == [gone]


async def test_key_outside_the_pattern_is_marked_as_missing(
    app_sessions: Sessions, ops_sessions: Sessions, storage: FlakyStorage
) -> None:
    tenant = await _tenant(ops_sessions)
    odd = f"{tenant}/../outra/coisa.jpg"
    await _image(app_sessions, storage, tenant, expires_at=NOW, on_disk=False, key=odd)
    assert await purge_tenant(app_sessions, storage, tenant, now=NOW) == 1
    assert (await _purged(app_sessions, tenant))[odd] == NOW
    assert await _trail(app_sessions, tenant) == [{"images": 1, "missing_files": 1}]


# --- Nada a fazer -------------------------------------------------------------------------------


async def test_nothing_due_and_images_inside_retention_stay_untouched(
    app_sessions: Sessions, ops_sessions: Sessions, storage: FlakyStorage
) -> None:
    tenant = await _tenant(ops_sessions)
    assert await purge_tenant(app_sessions, storage, tenant, now=NOW) == 0  # caso vazio
    fresh = await _image(app_sessions, storage, tenant, expires_at=NOW + timedelta(days=89))
    edge = await _image(app_sessions, storage, tenant, expires_at=NOW + timedelta(seconds=1))
    assert await purge_tenant(app_sessions, storage, tenant, now=NOW) == 0
    assert storage.attempts == []
    assert await _purged(app_sessions, tenant) == {fresh: None, edge: None}
    assert _on_disk(storage, tenant) == {fresh, edge}
    assert await _trail(app_sessions, tenant) == []


# --- Várias imobiliárias ------------------------------------------------------------------------


async def test_one_broken_tenant_does_not_stop_the_others(
    app_sessions: Sessions, ops_sessions: Sessions, ops_engine: AsyncEngine,
    storage: FlakyStorage, monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    broken_tenant, ok_tenant = await _tenant(ops_sessions), await _tenant(ops_sessions)
    await _image(app_sessions, storage, broken_tenant, expires_at=NOW)
    ok_key = await _image(app_sessions, storage, ok_tenant, expires_at=NOW)
    original = media_purge.purge_tenant

    async def explode(app: Sessions, st: Any, tenant_id: uuid.UUID, *, now: datetime) -> int:
        if tenant_id == broken_tenant:
            raise RuntimeError("banco caiu no meio da rodada")
        return await original(app, st, tenant_id, now=now)

    monkeypatch.setattr(media_purge, "purge_tenant", explode)
    with structlog.testing.capture_logs() as logs:
        total = await run_media_purge(ops_engine, app_sessions, storage, now=NOW)
    assert total >= 1  # outras imobiliárias de outros testes podem entrar na rodada
    assert (await _purged(app_sessions, ok_tenant))[ok_key] == NOW
    failed = [e for e in logs if e["event"] == "expurgo_midia_imobiliaria_falhou"]
    assert [e["tenant_id"] for e in failed] == [str(broken_tenant)]
    assert failed[0]["error_type"] == "RuntimeError"
    assert "banco caiu" not in repr(logs)  # só o tipo, nunca a mensagem


async def test_purge_runs_as_the_app_role_under_force_rls(
    app_sessions: Sessions, ops_sessions: Sessions, storage: FlakyStorage
) -> None:
    tenant, other = await _tenant(ops_sessions), await _tenant(ops_sessions)
    mine = await _image(app_sessions, storage, tenant, expires_at=NOW)
    theirs = await _image(app_sessions, storage, other, expires_at=NOW)
    assert await purge_tenant(app_sessions, storage, tenant, now=NOW) == 1
    assert storage.attempts == [mine]  # o RLS só mostra as imagens desta imobiliária
    assert (await _purged(app_sessions, other))[theirs] is None
    async with tenant_session(app_sessions, tenant) as session:
        bypass = await session.scalar(
            text("SELECT rolbypassrls FROM pg_roles WHERE rolname = current_user")
        )
        forced = await session.scalar(
            text("SELECT relforcerowsecurity FROM pg_class WHERE relname = 'conversation_media'")
        )
    assert bypass is False and forced is True


# --- Remoção do titular -------------------------------------------------------------------------


async def test_subject_erasure_files_stop_on_disk_failure(storage: FlakyStorage) -> None:
    """Na remoção do titular, falha do disco sobe (a transação desfaz e dá para repetir);
    engolir deixaria a foto da pessoa órfã no disco depois de apagar o registro."""
    tenant = uuid.uuid4()
    ok, stuck = storage_key(tenant, uuid.uuid4(), "jpg"), storage_key(tenant, uuid.uuid4(), "png")
    for key in (ok, stuck):
        await storage.save(tenant, key, JPEG)
    storage.broken[stuck] = PermissionError(errno.EACCES, "Permission denied")
    with pytest.raises(MediaStorageIOError):
        await delete_files(storage, tenant, [ok, stuck])
    del storage.broken[stuck]
    assert await delete_files(storage, tenant, [ok, stuck, "lixo"]) == 1
    assert await delete_files(None, tenant, [ok]) == 0
    with pytest.raises(MediaStorageError):
        await storage.load(tenant, stuck)
