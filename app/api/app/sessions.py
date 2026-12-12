"""Sessões do app móvel (D098): abrir, renovar com rotação, conferir e revogar.

Tudo com `tenant_session` (RLS): o prefixo do refresh diz a imobiliária antes da consulta;
nenhum papel com BYPASSRLS. Renovar troca o refresh (o antigo deixa de valer); reapresentar um
refresh já trocado revoga a família inteira (alguém copiou o token). Encerrar as sessões de
uma pessoa vale na hora: o access token só passa se a família ainda estiver ativa no banco.

Aparelhos de push (D098, adendo D103): o gestor encerrar as sessões apaga os `app_device` da
pessoa nesta imobiliária; replay do refresh, saída e conta removida apagam quando a pessoa fica
sem nenhuma sessão ativa aqui. A trilha guarda só a contagem (nunca token nem hash).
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
        # As recusas que gravam (replay, pessoa fora da equipe) saem só depois do commit:
        # levantar dentro da transação desfaria a revogação e a limpeza dos aparelhos.
        refused: str | None = None
        opened: Opened | None = None
        async with tenant_session(self.sessions, tenant_id) as session:
            row = await session.scalar(
                select(AppSession).where(
                    AppSession.tenant_id == tenant_id, AppSession.secret_hash == secret_hash
                ).with_for_update()
            )  # fmt: skip
            if row is None:
                raise TokenError("REFRESH_INVALID")
            if row.replaced_by is not None:
                refused = "REFRESH_REUSED"
                await self._end_family(session, row, now, "app_refresh_reused")
            else:
                opened = await self._replace(session, row, now)
                if opened is None:
                    refused = "SESSION_REVOKED"
        if refused == "REFRESH_REUSED":
            log.warning("refresh_reutilizado", sid=str(row.family_id))
        if refused is not None or opened is None:
            raise TokenError(refused or "SESSION_REVOKED")
        return opened

    async def _replace(
        self, session: AsyncSession, row: AppSession, now: datetime
    ) -> Opened | None:
        """Novo refresh; `None` quando a pessoa saiu da equipe (família já revogada aqui)."""
        if row.revoked_at is not None:
            raise TokenError("SESSION_REVOKED")
        if row.expires_at <= now:
            raise TokenError("REFRESH_INVALID")
        role = await session.scalar(
            select(TenantMember.role).where(
                TenantMember.tenant_id == row.tenant_id, TenantMember.user_id == row.user_id
            )
        )  # fmt: skip
        if role is None:  # pessoa removida da equipe
            await self._end_family(session, row, now, "app_session_member_gone")
            return None
        token, secret_hash = new_refresh(row.tenant_id)
        new_row = AppSession(
            tenant_id=row.tenant_id, user_id=row.user_id, family_id=row.family_id,
            secret_hash=secret_hash, expires_at=now + REFRESH_TTL, user_agent=row.user_agent,
        )  # fmt: skip
        session.add(new_row)
        await session.flush()
        row.replaced_by, row.revoked_at = new_row.id, now
        return Opened(token, row.family_id, row.tenant_id, row.user_id, role)

    async def _end_family(
        self, session: AsyncSession, row: AppSession, now: datetime, event_type: str
    ) -> None:
        """Revoga a família da linha, avisa o tempo real da pessoa e, se ela ficou sem sessão
        ativa nesta imobiliária, apaga os aparelhos de push dela aqui."""
        await self._revoke_family(session, row.tenant_id, row.family_id, now)
        devices = await self._drop_devices_if_idle(session, row.tenant_id, row.user_id, now)
        await append_audit(
            session, tenant_id=row.tenant_id, event_type=event_type,
            payload={"user_id": str(row.user_id), "sid": str(row.family_id), "devices": devices},
        )  # fmt: skip
        app_events.emit(session, revoked_event(row.tenant_id, row.user_id))

    @staticmethod
    async def _revoke_family(
        session: AsyncSession, tenant_id: uuid.UUID, family_id: uuid.UUID, now: datetime
    ) -> None:
        await session.execute(
            update(AppSession)
            .where(AppSession.tenant_id == tenant_id, AppSession.family_id == family_id,
                   AppSession.revoked_at.is_(None))
            .values(revoked_at=now)
        )  # fmt: skip

    @staticmethod
    async def _drop_devices(session: AsyncSession, tenant_id: uuid.UUID, user_id: uuid.UUID) -> int:
        """Apaga os aparelhos de push da pessoa nesta imobiliária (RLS + filtro explícito)."""
        result = await session.execute(
            delete(AppDevice)
            .where(AppDevice.tenant_id == tenant_id, AppDevice.user_id == user_id)
            .returning(AppDevice.id)
        )
        return len(result.all())

    async def _drop_devices_if_idle(
        self, session: AsyncSession, tenant_id: uuid.UUID, user_id: uuid.UUID, now: datetime
    ) -> int:
        """Sem nenhuma sessão ativa da pessoa aqui, aparelho nenhum dela deve receber push."""
        alive = await session.scalar(
            select(AppSession.id).where(
                AppSession.tenant_id == tenant_id, AppSession.user_id == user_id,
                AppSession.revoked_at.is_(None), AppSession.expires_at > now,
            ).limit(1)
        )  # fmt: skip
        if alive is not None:
            return 0
        return await self._drop_devices(session, tenant_id, user_id)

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
                .where(AppSession.tenant_id == tenant_id, AppSession.family_id == family_id,
                       AppSession.user_id == user_id, AppSession.revoked_at.is_(None))
                .values(revoked_at=now)
            )  # fmt: skip
            devices = await self._drop_devices_if_idle(session, tenant_id, user_id, now)
            await append_audit(
                session, tenant_id=tenant_id, event_type="app_logout",
                payload={"user_id": str(user_id), "sid": str(family_id), "devices": devices},
            )  # fmt: skip

    async def logout_refresh(self, refresh_token: str) -> None:
        """Sair só com o refresh (access vencido): revoga a família dele, se ainda existir."""
        try:
            tenant_id, secret_hash = parse_refresh(refresh_token)
        except TokenError:
            return
        now = self.clock()
        async with tenant_session(self.sessions, tenant_id) as session:
            row = await session.scalar(
                select(AppSession).where(
                    AppSession.tenant_id == tenant_id, AppSession.secret_hash == secret_hash
                )
            )  # fmt: skip
            if row is None:
                return
            await self._revoke_family(session, tenant_id, row.family_id, now)
            devices = await self._drop_devices_if_idle(session, tenant_id, row.user_id, now)
            await append_audit(
                session, tenant_id=tenant_id, event_type="app_logout",
                payload={"user_id": str(row.user_id), "sid": str(row.family_id),
                         "devices": devices},
            )  # fmt: skip

    async def revoke_user(
        self, session: AsyncSession, tenant_id: uuid.UUID, user_id: uuid.UUID, *, by: uuid.UUID
    ) -> int:
        """Encerra todas as sessões da pessoa nesta imobiliária e apaga os aparelhos de push
        dela aqui (D103). Serve ao app e ao painel; `session` já vem com o RLS do tenant.
        O evento `sessao.revogada` sai depois do commit e fecha o tempo real dela."""
        result = await session.execute(
            update(AppSession)
            .where(AppSession.tenant_id == tenant_id, AppSession.user_id == user_id,
                   AppSession.revoked_at.is_(None))
            .values(revoked_at=self.clock())
            .returning(AppSession.id)
        )  # fmt: skip
        total = len(result.all())
        devices = await self._drop_devices(session, tenant_id, user_id)
        await append_audit(
            session, tenant_id=tenant_id, event_type="app_sessions_revoked",
            payload={"user_id": str(user_id), "by": str(by), "sessions": total,
                     "devices": devices},
        )  # fmt: skip
        app_events.emit(session, revoked_event(tenant_id, user_id))
        return total
