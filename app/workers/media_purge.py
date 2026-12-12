"""Expurgo das imagens do chat (D101, LGPD): `MEDIA_RETENTION_DAYS` depois do envio, o arquivo sai.

Mesmo padrão do scheduler de sempre: o papel de operação só lista QUAIS imobiliárias têm
imagem vencida (id, nada mais); o expurgo de cada uma roda com o papel da aplicação, dentro de
`tenant_session` (RLS forçado, sem `BYPASSRLS`). Para cada imagem vencida (`expires_at <= now`
e ainda não expurgada): apaga o arquivo do `MediaStorage` e marca `purged_at`. O registro e a
mensagem ficam (a conversa mostra "Imagem removida pela política de retenção") e a trilha
recebe `media_purged` só com a contagem. Arquivo que já não existia não é erro (expurgo
repetido, restauração de backup do banco sem o volume).

Falha do disco ao apagar (permissão, E/S) NÃO marca `purged_at`: a imagem continua lá e a
rodada seguinte tenta de novo. Uma imagem ou uma imobiliária com problema não para as demais.
Log e trilha só com contagens e tipo do erro (nunca caminho, chave ou dado pessoal).
"""

from __future__ import annotations

import enum
import uuid
from datetime import datetime
from typing import Final

from sqlalchemy import ColumnElement, select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.adapters.media_storage import MediaStorage, MediaStorageError, MediaStorageIOError
from app.core.audit import append_audit
from app.core.logging import get_logger
from app.core.rls import tenant_session
from app.models import Conversation, ConversationMedia

log = get_logger(__name__)

PURGE_EVERY_SECONDS: Final = 3600
BATCH: Final = 500
"""Imagens por imobiliária por rodada: limita a transação; o resto sai na rodada seguinte."""


async def tenants_with_expired_media(ops_engine: AsyncEngine, now: datetime) -> list[uuid.UUID]:
    """Só os ids das imobiliárias com imagem vencida (o papel de operação não lê o resto)."""
    async with ops_engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT DISTINCT tenant_id FROM conversation_media"
                " WHERE purged_at IS NULL AND expires_at <= :now"
            ),
            {"now": now},
        )
    return [row[0] for row in rows]


async def purge_tenant(
    app: async_sessionmaker[AsyncSession], storage: MediaStorage, tenant_id: uuid.UUID, *,
    now: datetime,
) -> int:  # fmt: skip
    """Expurga as imagens vencidas de uma imobiliária, sob RLS. Devolve quantas."""
    async with tenant_session(app, tenant_id) as session:
        due = list(
            await session.scalars(
                select(ConversationMedia)
                .where(ConversationMedia.purged_at.is_(None), ConversationMedia.expires_at <= now)
                .order_by(ConversationMedia.expires_at)
                .limit(BATCH)
                .with_for_update(skip_locked=True)
            )
        )
        purged = missing = failed = 0
        for record in due:
            outcome = await _delete_one(storage, tenant_id, record.storage_key)
            if outcome is _Outcome.FAILED:
                failed += 1  # o arquivo pode seguir no disco: tenta na próxima rodada
                continue
            missing += outcome is _Outcome.MISSING
            record.purged_at = now
            purged += 1
        if purged:
            await append_audit(
                session, tenant_id=tenant_id, event_type="media_purged",
                payload={"images": purged, "missing_files": missing},
            )  # fmt: skip
    if failed:
        log.warning("midias_nao_expurgadas", imagens=failed)
    return purged


class _Outcome(enum.Enum):
    DELETED = "deleted"
    MISSING = "missing"
    FAILED = "failed"


async def _delete_one(storage: MediaStorage, tenant_id: uuid.UUID, key: str) -> _Outcome:
    try:
        return _Outcome.DELETED if await storage.delete(tenant_id, key) else _Outcome.MISSING
    except (MediaStorageIOError, OSError) as exc:
        log.warning("midia_expurgo_falhou", error_type=type(exc).__name__)
        return _Outcome.FAILED
    except MediaStorageError:
        return _Outcome.MISSING  # chave fora do padrão: nada no disco; some da tela igual


async def run_media_purge(
    ops_engine: AsyncEngine, app: async_sessionmaker[AsyncSession], storage: MediaStorage, *,
    now: datetime,
) -> int:  # fmt: skip
    total = 0
    tenants = await tenants_with_expired_media(ops_engine, now)
    for tenant_id in tenants:
        try:
            total += await purge_tenant(app, storage, tenant_id, now=now)
        except Exception as exc:  # uma imobiliária com problema não para as outras
            log.warning(
                "expurgo_midia_imobiliaria_falhou", tenant_id=str(tenant_id),
                error_type=type(exc).__name__,
            )  # fmt: skip
    if total:
        log.info("midias_expurgadas", imagens=total, imobiliarias=len(tenants))
    return total


async def media_keys(session: AsyncSession, *where: ColumnElement[bool]) -> list[str]:
    """Chaves das imagens ainda no disco das conversas que casam com `where` (sob RLS), para
    apagar o arquivo quando o contato sai em cascata (titular apagado, demonstração limpa)."""
    rows = await session.scalars(
        select(ConversationMedia.storage_key)
        .join(Conversation, Conversation.id == ConversationMedia.conversation_id)
        .where(ConversationMedia.purged_at.is_(None), *where)
    )
    return list(rows)


async def delete_files(storage: MediaStorage | None, tenant_id: uuid.UUID, keys: list[str]) -> int:
    if storage is None:
        return 0
    deleted = 0
    for key in keys:
        try:
            deleted += int(await storage.delete(tenant_id, key))
        except MediaStorageIOError:
            raise  # disco falhou: a remoção do titular desfaz tudo e pode ser repetida
        except MediaStorageError:
            continue  # chave fora do padrão: nada no disco para apagar
    return deleted
