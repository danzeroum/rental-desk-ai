"""Sessões do app móvel (D098): abrir, renovar com rotação, conferir e revogar.

Tudo com `tenant_session` (RLS): o prefixo do refresh diz a imobiliária antes da consulta;
nenhum papel com BYPASSRLS. Renovar troca o refresh (o antigo deixa de valer); reapresentar um
refresh já trocado revoga a família inteira (alguém copiou o token). Encerrar as sessões de
uma pessoa vale na hora: o access token só passa se a família ainda estiver ativa no banco.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core import app_events
from app.core.app_tokens import REFRESH_TTL, TokenError, new_refresh, parse_refresh
from app.core.audit import append_audit
from app.core.logging import get_logger
from app.core.rls import tenant_session
from app.models import AppDevice, AppSession, TenantMember

log = get_logger(__name__)


@dataclass(frozen=True)
class Opened:
    refresh_token: str
    family_id: uuid.UUID
    tenant_id: uuid.UUID
    user_id: uuid.UUID
    role: str


def revoked_event(tenant_id: uuid.UUID, user_id: uuid.UUID) -> app_events.AppEvent:
    return app_events.AppEvent(
        tenant_id, app_events.SESSION_REVOKED, {}, audience=app_events.USER, ref=str(user_id)
    )


class AppSessionService:
    def __init__(
        self, sessions: async_sessionmaker[AsyncSession], clock: Callable[[], datetime]
    ) -> None:
        self.sessions, self.clock = sessions, clock

    async def open(
        self, tenant_id: uuid.UUID, user_id: uuid.UUID, role: str, user_agent: str | None
    ) -> Opened:
        token, secret_hash = new_refresh(tenant_id)
        family = uuid.uuid4()
        now = self.clock()
        async with tenant_session(self.sessions, tenant_id, user_id=user_id) as session:
            session.add(AppSession(
                tenant_id=tenant_id, user_id=user_id, family_id=family, secret_hash=secret_hash,
                expires_at=now + REFRESH_TTL, user_agent=(user_agent or "")[:200] or None,
            ))  # fmt: skip
            await append_audit(
                session, tenant_id=tenant_id, event_type="app_login",
                payload={"user_id": str(user_id), "sid": str(family)},
            )  # fmt: skip
        return Opened(token, family, tenant_id, user_id, role)

    async def rotate(self, refresh_token: str) -> Opened:
        """Novo refresh na mesma família. Levanta `TokenError` com o código do contrato."""
        tenant_id, secret_hash = parse_refresh(refresh_token)
        now = self.clock()
        reused: tuple[uuid.UUID, uuid.UUID] | None = None
        async with tenant_session(self.sessions, tenant_id) as session:
            row = await session.scalar(
                select(AppSession).where(AppSession.secret_hash == secret_hash).with_for_update()
            )
            if row is None:
                raise TokenError("REFRESH_INVALID")
            if row.replaced_by is not None:
                reused = (row.family_id, row.user_id)
                await self._revoke_family(session, tenant_id, row.family_id, now)
                await append_audit(
                    session, tenant_id=tenant_id, event_type="app_refresh_reused",
                    payload={"user_id": str(row.user_id), "sid": str(row.family_id)},
                )  # fmt: skip
            else:
                opened = await self._replace(session, row, now)
        if reused is not None:
            log.warning("refresh_reutilizado", sid=str(reused[0]))
            raise TokenError("REFRESH_REUSED")
        return opened

    async def _replace(self, session: AsyncSession, row: AppSession, now: datetime) -> Opened:
        if row.revoked_at is not None:
            raise TokenError("SESSION_REVOKED")
        if row.expires_at <= now:
            raise TokenError("REFRESH_INVALID")
        role = await session.scalar(
            select(TenantMember.role).where(TenantMember.user_id == row.user_id)
        )
        if role is None:  # pessoa removida da equipe
            await self._revoke_family(session, row.tenant_id, row.family_id, now)
            raise TokenError("SESSION_REVOKED")
        token, secret_hash = new_refresh(row.tenant_id)
        new_row = AppSession(
            tenant_id=row.tenant_id, user_id=row.user_id, family_id=row.family_id,
            secret_hash=secret_hash, expires_at=now + REFRESH_TTL, user_agent=row.user_agent,
        )  # fmt: skip
        session.add(new_row)
        await session.flush()
        row.replaced_by, row.revoked_at = new_row.id, now
        return Opened(token, row.family_id, row.tenant_id, row.user_id, role)

    async def _revoke_family(
        self, session: AsyncSession, tenant_id: uuid.UUID, family_id: uuid.UUID, now: datetime
    ) -> None:
        user_id = await session.scalar(
            select(AppSession.user_id).where(AppSession.family_id == family_id).limit(1)
        )
        await session.execute(
            update(AppSession)
            .where(AppSession.family_id == family_id, AppSession.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        if user_id is not None:
            app_events.emit(session, revoked_event(tenant_id, user_id))

    async def is_active(self, session: AsyncSession, family_id: uuid.UUID) -> bool:
        """Família com uma linha viva (não revogada e no prazo). Chamado a cada requisição."""
        found = await session.scalar(
            select(AppSession.id).where(
                AppSession.family_id == family_id,
                AppSession.revoked_at.is_(None),
                AppSession.expires_at > self.clock(),
            ).limit(1)
        )  # fmt: skip
        return found is not None

    async def logout(self, tenant_id: uuid.UUID, user_id: uuid.UUID, family_id: uuid.UUID) -> None:
        now = self.clock()
        async with tenant_session(self.sessions, tenant_id, user_id=user_id) as session:
            await session.execute(
                update(AppSession)
                .where(AppSession.family_id == family_id, AppSession.user_id == user_id,
                       AppSession.revoked_at.is_(None))
                .values(revoked_at=now)
            )  # fmt: skip
            await append_audit(
                session, tenant_id=tenant_id, event_type="app_logout",
                payload={"user_id": str(user_id), "sid": str(family_id)},
            )  # fmt: skip

    async def logout_refresh(self, refresh_token: str) -> None:
        """Sair só com o refresh (access vencido): revoga a família dele, se ainda existir."""
        try:
            tenant_id, secret_hash = parse_refresh(refresh_token)
        except TokenError:
            return
        async with tenant_session(self.sessions, tenant_id) as session:
            row = await session.scalar(
                select(AppSession).where(AppSession.secret_hash == secret_hash)
            )
            if row is None:
                return
            await session.execute(
                update(AppSession)
                .where(AppSession.family_id == row.family_id, AppSession.revoked_at.is_(None))
                .values(revoked_at=self.clock())
            )
            await append_audit(
                session, tenant_id=tenant_id, event_type="app_logout",
                payload={"user_id": str(row.user_id), "sid": str(row.family_id)},
            )  # fmt: skip

    async def revoke_user(
        self, session: AsyncSession, tenant_id: uuid.UUID, user_id: uuid.UUID, *,
        by: uuid.UUID, devices: bool,
    ) -> int:  # fmt: skip
        """Encerra todas as sessões da pessoa (e, se pedido, os aparelhos de push). O evento
        `sessao.revogada` sai depois do commit e fecha o tempo real dela."""
        result = await session.execute(
            update(AppSession)
            .where(AppSession.user_id == user_id, AppSession.revoked_at.is_(None))
            .values(revoked_at=self.clock())
            .returning(AppSession.id)
        )
        total = len(result.all())
        if devices:
            await session.execute(delete(AppDevice).where(AppDevice.user_id == user_id))
        await append_audit(
            session, tenant_id=tenant_id, event_type="app_sessions_revoked",
            payload={"user_id": str(user_id), "by": str(by), "sessions": total,
                     "devices": devices},
        )  # fmt: skip
        app_events.emit(session, revoked_event(tenant_id, user_id))
        return total
