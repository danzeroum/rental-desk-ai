"""Agenda externa dos corretores (D089): provedores, OAuth do Google e sincronização.

- `InternalCalendarProvider`: a agenda interna (`availability_rule` + `booking`) já é a fonte;
  não acrescenta ocupado nem grava em outro lugar. Vale para quem não conectou nada e para
  quem está com o token vencido.
- `GoogleCalendarProvider`: free/busy do corretor e evento da visita confirmada. Renova o token
  sozinho quando falta menos de um minuto; recusa do Google (`CalendarAuthError`) marca a
  conexão como "Token expirado".
- `CalendarSync`: escolhe o provedor de cada corretor, consulta com tempo-limite e, em qualquer
  falha, segue só com a agenda interna (a oferta ao cliente nunca trava por causa do Google).

Tokens cifrados (`Keyring`, contexto preso à imobiliária e ao corretor); nunca vão para log.
A chamada ao Google fica sempre fora das transações que travam linhas da agenda.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Final

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.adapters.google_calendar import GoogleCalendarApi, Tokens
from app.core.audit import append_audit
from app.core.crypto import CryptoError, Keyring
from app.core.logging import get_logger
from app.core.rls import tenant_session
from app.domain.agenda import Interval
from app.domain.calendar_sync import (
    CalendarAuthError,
    CalendarProvider,
    CalendarStatus,
    CalendarUnavailableError,
    VisitEvent,
    visit_event,
)
from app.models import Booking, CalendarConnection, Property, Resource, Tenant, TenantMember
from app.models.agenda import CONNECTED, EXPIRED_CONNECTION

log = get_logger(__name__)

REFRESH_MARGIN: Final = timedelta(minutes=1)
CALL_TIMEOUT_SECONDS: Final = 6.0
Clock = Callable[[], datetime]


def _utcnow() -> datetime:
    return datetime.now(UTC)


class CalendarConnectError(Exception):
    """Mensagem para o painel (conectar/desconectar)."""


def _context(kind: str, tenant_id: uuid.UUID, resource_id: uuid.UUID) -> str:
    return f"calendar_{kind}:{tenant_id}:{resource_id}"


class InternalCalendarProvider:
    """Só a agenda interna: nada a somar nem a gravar fora."""

    async def busy(self, window: Interval) -> list[Interval]:
        return []

    async def create_event(self, event: VisitEvent) -> str | None:
        return None

    async def delete_event(self, event_id: str) -> None:
        return None


@dataclass
class GoogleCalendarProvider:
    api: GoogleCalendarApi
    calendar_id: str
    access_token: Callable[[], Awaitable[str]]

    async def busy(self, window: Interval) -> list[Interval]:
        return await self.api.free_busy(await self.access_token(), self.calendar_id, window)

    async def create_event(self, event: VisitEvent) -> str | None:
        return await self.api.insert_event(await self.access_token(), self.calendar_id, event)

    async def delete_event(self, event_id: str) -> None:
        await self.api.delete_event(await self.access_token(), self.calendar_id, event_id)


@dataclass(frozen=True)
class ConnectionView:
    """Linha da tela de agenda: situação da agenda de um corretor (sem token)."""

    resource_id: uuid.UUID
    user_id: uuid.UUID | None
    name: str
    status: CalendarStatus
    last_ok_at: datetime | None


class CalendarSync:
    def __init__(
        self, *, sessions: async_sessionmaker[AsyncSession], keyring: Keyring,
        api: GoogleCalendarApi | None, clock: Clock = _utcnow,
        timeout: float = CALL_TIMEOUT_SECONDS,
    ) -> None:  # fmt: skip
        self.sessions, self.keyring, self.api = sessions, keyring, api
        self.clock, self.timeout = clock, timeout

    @property
    def available(self) -> bool:
        """Cliente OAuth do Google configurado (`GOOGLE_OAUTH_CLIENT_ID`)."""
        return self.api is not None

    # --- Provedor de cada corretor ------------------------------------------------------

    async def provider(self, tenant_id: uuid.UUID, resource_id: uuid.UUID) -> CalendarProvider:
        if self.api is None:
            return InternalCalendarProvider()
        async with tenant_session(self.sessions, tenant_id) as session:
            conn = await self._connection(session, resource_id)
            calendar_id = conn.calendar_id if conn else None
            usable = conn is not None and conn.status == CONNECTED
        if not usable or calendar_id is None:
            return InternalCalendarProvider()
        api = self.api

        async def access() -> str:
            return await self._access_token(tenant_id, resource_id)

        return GoogleCalendarProvider(api, calendar_id, access)

    @staticmethod
    async def _connection(
        session: AsyncSession, resource_id: uuid.UUID, *, lock: bool = False
    ) -> CalendarConnection | None:
        query = select(CalendarConnection).where(CalendarConnection.resource_id == resource_id)
        return await session.scalar(query.with_for_update() if lock else query)

    async def _access_token(self, tenant_id: uuid.UUID, resource_id: uuid.UUID) -> str:
        """Token válido; renova antes de vencer e guarda o novo, cifrado."""
        api = self.api
        if api is None:
            raise CalendarAuthError("Google Agenda não configurado neste servidor")
        now = self.clock()
        async with tenant_session(self.sessions, tenant_id) as session:
            conn = await self._connection(session, resource_id)
            if conn is None or conn.status != CONNECTED:
                raise CalendarAuthError("agenda desconectada")
            try:
                access = self.keyring.decrypt(
                    conn.access_token_enc, context=_context("access", tenant_id, resource_id)
                )
                refresh = (
                    self.keyring.decrypt(
                        conn.refresh_token_enc, context=_context("refresh", tenant_id, resource_id)
                    )
                    if conn.refresh_token_enc
                    else None
                )
            except CryptoError:
                raise CalendarAuthError("token não decifra; reconecte a agenda") from None
            fresh = conn.token_expires_at - REFRESH_MARGIN > now
        if fresh:
            return access
        if refresh is None:
            raise CalendarAuthError("token vencido e sem renovação")
        tokens = await api.refresh(refresh)
        async with tenant_session(self.sessions, tenant_id) as session:
            conn = await self._connection(session, resource_id, lock=True)
            if conn is not None:
                self._store(conn, tokens, tenant_id, resource_id)
        return tokens.access_token

    def _store(
        self, conn: CalendarConnection, tokens: Tokens, tenant_id: uuid.UUID, resource_id: uuid.UUID
    ) -> None:
        conn.access_token_enc = self.keyring.encrypt(
            tokens.access_token, context=_context("access", tenant_id, resource_id)
        )
        if tokens.refresh_token:
            conn.refresh_token_enc = self.keyring.encrypt(
                tokens.refresh_token, context=_context("refresh", tenant_id, resource_id)
            )
        conn.token_expires_at, conn.scopes = tokens.expires_at, " ".join(tokens.scopes)
        conn.status = CONNECTED

    async def _record(
        self, tenant_id: uuid.UUID, resource_id: uuid.UUID, error: Exception | None
    ) -> None:
        """Marca a última leitura boa ou a falha; recusa de credencial → "Token expirado"."""
        now = self.clock()
        async with tenant_session(self.sessions, tenant_id) as session:
            conn = await self._connection(session, resource_id, lock=True)
            if conn is None:
                return
            if error is None:
                conn.last_ok_at = now
                return
            conn.last_error_at = now
            if isinstance(error, CalendarAuthError) and conn.status != EXPIRED_CONNECTION:
                conn.status = EXPIRED_CONNECTION
                await append_audit(
                    session, tenant_id=tenant_id, event_type="calendar_token_expired",
                    payload={"resource_id": str(resource_id), "provider": conn.provider},
                )  # fmt: skip

    async def _guarded[T](
        self, tenant_id: uuid.UUID, resource_id: uuid.UUID, call: Awaitable[T], fallback: T,
        what: str,
    ) -> T:  # fmt: skip
        """Chamada ao Google com tempo-limite; qualquer falha devolve `fallback` (interna)."""
        try:
            result = await asyncio.wait_for(call, self.timeout)
        except (CalendarAuthError, CalendarUnavailableError, TimeoutError) as exc:
            error = exc if not isinstance(exc, TimeoutError) else CalendarUnavailableError("lento")
            log.warning("agenda_externa_falhou", operacao=what, error_type=type(error).__name__)
            await self._record(tenant_id, resource_id, error)
            return fallback
        await self._record(tenant_id, resource_id, None)
        return result

    # --- Ocupado (antes de oferecer e de segurar) -------------------------------------------

    async def busy(
        self, tenant_id: uuid.UUID, resource_ids: Sequence[uuid.UUID], window: Interval
    ) -> dict[uuid.UUID, list[Interval]]:
        """Ocupado externo de cada corretor conectado; quem falhar fica só com a interna."""
        if self.api is None or not resource_ids:
            return {}
        async with tenant_session(self.sessions, tenant_id) as session:
            connected = set(await session.scalars(
                select(CalendarConnection.resource_id).where(
                    CalendarConnection.resource_id.in_(resource_ids),
                    CalendarConnection.status == CONNECTED,
                )
            ))  # fmt: skip
        if not connected:
            return {}

        async def one(resource_id: uuid.UUID) -> tuple[uuid.UUID, list[Interval]]:
            provider = await self.provider(tenant_id, resource_id)
            found = await self._guarded(
                tenant_id, resource_id, provider.busy(window), [], "free_busy"
            )
            return resource_id, found

        pairs = await asyncio.gather(*(one(rid) for rid in sorted(connected)))
        return {rid: found for rid, found in pairs if found}

    # --- Evento da visita confirmada ---------------------------------------------------------

    async def publish(self, tenant_id: uuid.UUID, booking_id: uuid.UUID, panel_url: str) -> bool:
        """Cria o evento na agenda do corretor da visita (uma vez só). `True` se ficou no Google."""
        async with tenant_session(self.sessions, tenant_id) as session:
            booking = await session.get(Booking, booking_id)
            if booking is None or booking.external_event_id:
                return booking is not None
            prop = await self._property(session, tenant_id, booking.property_code)
            event = visit_event(
                property_code=booking.property_code,
                property_title=prop.title if prop else None,
                neighborhood=prop.neighborhood if prop else None,
                start=booking.starts_at, end=booking.ends_at, panel_url=panel_url,
            )  # fmt: skip
            resource_id = booking.resource_id
        provider = await self.provider(tenant_id, resource_id)
        if isinstance(provider, InternalCalendarProvider):
            return False
        event_id = await self._guarded(
            tenant_id, resource_id, provider.create_event(event), None, "criar_evento"
        )
        if event_id is None:
            return False
        async with tenant_session(self.sessions, tenant_id) as session:
            booking = await session.get(Booking, booking_id, with_for_update=True)
            if booking is not None:
                booking.external_event_id = event_id
                await append_audit(
                    session, tenant_id=tenant_id, conversation_id=booking.conversation_id,
                    event_type="calendar_event_created",
                    payload={"booking_id": str(booking_id), "provider": "google"},
                )  # fmt: skip
        log.info("evento_criado_na_agenda_externa")
        return True

    async def withdraw(self, tenant_id: uuid.UUID, booking_id: uuid.UUID) -> None:
        """Apaga o evento externo da visita desmarcada ou recusada (se havia um)."""
        async with tenant_session(self.sessions, tenant_id) as session:
            booking = await session.get(Booking, booking_id)
            if booking is None or not booking.external_event_id:
                return
            event_id, resource_id = booking.external_event_id, booking.resource_id
        provider = await self.provider(tenant_id, resource_id)
        done = await self._guarded(
            tenant_id, resource_id, self._delete(provider, event_id), False, "apagar_evento"
        )
        if done:
            async with tenant_session(self.sessions, tenant_id) as session:
                booking = await session.get(Booking, booking_id, with_for_update=True)
                if booking is not None:
                    booking.external_event_id = None

    @staticmethod
    async def _delete(provider: CalendarProvider, event_id: str) -> bool:
        await provider.delete_event(event_id)
        return True

    @staticmethod
    async def _property(
        session: AsyncSession, tenant_id: uuid.UUID, code: str | None
    ) -> Property | None:
        if not code:
            return None
        snapshot = await session.scalar(
            select(Tenant.active_snapshot_id).where(Tenant.id == tenant_id)
        )
        if snapshot is None:
            return None
        return await session.scalar(
            select(Property).where(Property.snapshot_id == snapshot, Property.code == code)
        )

    # --- Conectar e desconectar (painel) -------------------------------------------------------

    async def connect(
        self, tenant_id: uuid.UUID, resource_id: uuid.UUID, *, code: str, redirect_uri: str,
        user_id: uuid.UUID,
    ) -> None:  # fmt: skip
        if self.api is None:
            raise CalendarConnectError("o Google Agenda ainda não está disponível neste servidor")
        try:
            tokens = await asyncio.wait_for(
                self.api.exchange_code(code, redirect_uri=redirect_uri), self.timeout
            )
        except CalendarAuthError:
            raise CalendarConnectError("o Google recusou a autorização; tente de novo") from None
        except (CalendarUnavailableError, TimeoutError):
            raise CalendarConnectError("o Google não respondeu; tente de novo") from None
        if tokens.missing_scopes():
            raise CalendarConnectError(
                "faltou permitir o acesso à agenda; conecte de novo e marque as duas permissões"
            )
        async with tenant_session(self.sessions, tenant_id, user_id=user_id) as session:
            conn = await self._connection(session, resource_id, lock=True)
            if conn is None:
                conn = CalendarConnection(
                    tenant_id=tenant_id, resource_id=resource_id, token_expires_at=self.clock(),
                    scopes="", access_token_enc=b"",
                )  # fmt: skip
                session.add(conn)
            self._store(conn, tokens, tenant_id, resource_id)
            conn.connected_by, conn.last_ok_at, conn.last_error_at = user_id, self.clock(), None
            await session.flush()
            await append_audit(
                session, tenant_id=tenant_id, event_type="calendar_connected",
                payload={"resource_id": str(resource_id), "provider": "google",
                         "user_id": str(user_id)},
            )  # fmt: skip
        log.info("agenda_externa_conectada")

    async def disconnect(
        self, tenant_id: uuid.UUID, resource_id: uuid.UUID, *, user_id: uuid.UUID
    ) -> bool:
        """Apaga os tokens e tenta revogar no Google (falha na revogação não impede)."""
        async with tenant_session(self.sessions, tenant_id, user_id=user_id) as session:
            conn = await self._connection(session, resource_id, lock=True)
            if conn is None:
                return False
            token: str | None = None
            try:
                token = self.keyring.decrypt(
                    conn.refresh_token_enc or conn.access_token_enc,
                    context=_context("refresh" if conn.refresh_token_enc else "access",
                                     tenant_id, resource_id),
                )  # fmt: skip
            except CryptoError:
                token = None
            await session.execute(
                delete(CalendarConnection).where(CalendarConnection.id == conn.id)
            )
            await append_audit(
                session, tenant_id=tenant_id, event_type="calendar_disconnected",
                payload={"resource_id": str(resource_id), "provider": "google",
                         "user_id": str(user_id)},
            )  # fmt: skip
        if token and self.api is not None:
            try:
                await asyncio.wait_for(self.api.revoke(token), self.timeout)
            except (CalendarAuthError, CalendarUnavailableError, TimeoutError):
                log.info("revogacao_google_falhou")  # token já apagado aqui; o Google expira
        log.info("agenda_externa_desconectada")
        return True

    async def statuses(self, tenant_id: uuid.UUID) -> list[ConnectionView]:
        """Situação de cada corretor ativo, para o painel."""
        async with tenant_session(self.sessions, tenant_id) as session:
            rows = (await session.execute(
                select(Resource, TenantMember.user_id, CalendarConnection)
                .outerjoin(TenantMember, TenantMember.id == Resource.member_id)
                .outerjoin(CalendarConnection, CalendarConnection.resource_id == Resource.id)
                .where(Resource.active.is_(True))
                .order_by(Resource.name)
            )).all()  # fmt: skip
        views = []
        for resource, user_id, conn in rows:
            status = CalendarStatus.INTERNAL
            if conn is not None:
                status = (
                    CalendarStatus.CONNECTED if conn.status == CONNECTED else CalendarStatus.EXPIRED
                )
            views.append(ConnectionView(resource.id, user_id, resource.name, status,
                                        conn.last_ok_at if conn else None))  # fmt: skip
        return views
