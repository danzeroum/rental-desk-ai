"""Test-drive por link (D106): o link do operador, a visita e o expurgo escopado ao link.

O operador escolhe em `/operador/demo` uma imobiliária ativa ou em implantação (D117), com
planilha aprovada, a validade, o limite de mensagens, o rótulo e o modo. Quem abre o link
(`/demo/entrar/<token>`) ganha um cookie (`rd_demo`) e um telefone fictício só dele, na
sub-faixa do test-drive. Cada mensagem entra pelo caminho do produto (`ingest_for_tenant` →
debounce → worker → IA → decisão e busca no código → cartões Jinja → validador → `audit_log`). A
resposta a esse telefone é gravada como `simulated` e nunca vai à Meta; a passagem ao corretor
fica no painel, sem aviso por WhatsApp e sem push (`HandoffService.dispatch_new`,
`PushDispatcher`).

**Cota.** O limite de mensagens é do link e vale para todos os visitantes. Cada mensagem
consome uma unidade num único UPDATE atômico (`… WHERE messages_used < max_messages
RETURNING …`), então duas pessoas ao mesmo tempo nunca passam do limite.

**Expurgo.** Revogar apaga na hora os contatos dos telefones daquele link (e, em cascata, as
conversas, mensagens, buscas e passagens) e as imagens em disco, e grava `test_drive_purged`
no `audit_log`. O scheduler faz o mesmo com os links vencidos (a cada 5 min). Outro link da
mesma imobiliária, as conversas reais, as métricas e o `audit_log` não mudam.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final

from sqlalchemy import delete, select, text, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.adapters.media_storage import MediaStorage
from app.adapters.whatsapp_webhook import InboundMessage
from app.core.audit import append_audit
from app.core.logging import get_logger
from app.core.rls import global_session, tenant_session, token_session
from app.core.security import hash_token, new_token
from app.domain import demo_summary as ds
from app.domain import simulation as sim
from app.domain import test_drive as td
from app.models import Contact, Conversation, DemoLink, DemoVisitor, Tenant
from app.models.enums import MessageKind
from app.workers.demo_summary import collect
from app.workers.ingest import ingest_for_tenant
from app.workers.live_simulator import SimulatorState, read_conversation
from app.workers.media_purge import delete_files, media_keys
from app.workers.queue import WorkQueue

log = get_logger(__name__)

CHANNEL: Final = "test-drive"
"""`phone_number_id` simbólico das mensagens (a rota é a imobiliária do link)."""
PURGE_EVERY_SECONDS: Final = 300

Clock = Callable[[], datetime]


def _utcnow() -> datetime:
    return datetime.now(UTC)


class TestDriveError(Exception):
    """Mensagem pronta para a tela."""

    __test__ = False  # o nome começa com "Test", mas não é teste


@dataclass(frozen=True)
class Eligible:
    id: uuid.UUID
    name: str
    problem: str | None


@dataclass(frozen=True)
class LinkRow:
    link: DemoLink
    tenant_name: str
    status: td.LinkStatus

    @property
    def status_label(self) -> str:
        return td.STATUS_LABELS[self.status]

    @property
    def mode_label(self) -> str:
        return td.MODE_LABELS[td.Mode(self.link.mode)]


@dataclass(frozen=True)
class SummaryView:
    origin: str
    status: td.LinkStatus
    summary: dict[str, Any] | None
    frozen: dict[str, Any] | None

    def to_json(self) -> dict[str, Any]:
        """A exportação: origem, situação e, se congelado, quando e por quê."""
        return {
            "origem": self.origin,
            "situacao": self.status.value,
            "congelado_em": (self.frozen or {}).get("congelado_em"),
            "encerramento": (self.frozen or {}).get("encerramento"),
            "resumo": self.summary,
        }


@dataclass(frozen=True)
class Visit:
    """Visitante com link válido: tudo o que a tela precisa saber."""

    tenant_id: uuid.UUID
    tenant_name: str
    link_id: uuid.UUID
    mode: td.Mode
    phone: str
    quota: td.Quota
    paused: bool
    expires_at: datetime

    @property
    def presentation(self) -> bool:
        return self.mode is td.Mode.APRESENTACAO


@dataclass(frozen=True)
class PurgeResult:
    contacts: int
    visitors: int


def cookie_value(tenant_id: uuid.UUID, secret: str) -> str:
    """O cookie leva a imobiliária (não é segredo) e um segredo só do visitante (em hash no
    banco): a visita é achada sob o RLS daquela imobiliária, sem tabela global."""
    return f"{tenant_id}.{secret}"


def _split_cookie(value: str | None) -> tuple[uuid.UUID, str] | None:
    tenant, _, secret = (value or "").partition(".")
    try:
        return (uuid.UUID(tenant), secret) if secret else None
    except ValueError:
        return None


class TestDriveService:
    __test__ = False  # o nome começa com "Test", mas não é teste

    def __init__(
        self,
        *,
        sessions: async_sessionmaker[AsyncSession],
        queue: WorkQueue,
        storage: MediaStorage | None = None,
        clock: Clock = _utcnow,
    ) -> None:
        self.sessions, self.queue, self.storage, self.clock = sessions, queue, storage, clock

    # --- Operador -------------------------------------------------------------------------

    async def tenants(self, operator_id: uuid.UUID) -> list[Eligible]:
        """Imobiliárias que o operador vê, com o motivo de cada uma não poder receber link."""
        async with global_session(self.sessions, user_id=operator_id) as session:
            rows = await session.scalars(select(Tenant).order_by(Tenant.name))
            return [Eligible(t.id, t.name, _problem(t)) for t in rows]

    async def create_link(
        self, operator_id: uuid.UUID, tenant_id: uuid.UUID, settings: td.LinkSettings
    ) -> tuple[str, DemoLink]:
        now = self.clock()
        token = new_token()
        async with global_session(self.sessions, user_id=operator_id) as session:
            tenant = await session.get(Tenant, tenant_id)
            if tenant is None:
                raise TestDriveError("Imobiliária não encontrada.")
            link = await insert_link(
                session, tenant, token=token, settings=settings, operator_id=operator_id, now=now
            )
        async with tenant_session(self.sessions, tenant_id, user_id=operator_id) as session:
            await audit_link_created(session, link, operator_id)
        log.info("test_drive_link_criado", link_id=str(link.id))
        return token, link

    async def links(self, operator_id: uuid.UUID) -> list[LinkRow]:
        now = self.clock()
        async with global_session(self.sessions, user_id=operator_id) as session:
            rows = await session.execute(
                select(DemoLink, Tenant.name)
                .outerjoin(Tenant, Tenant.id == DemoLink.tenant_id)
                .order_by(DemoLink.created_at.desc())
            )
            return [
                LinkRow(link, name or "Kit antigo (imobiliárias fictícias)", _status(link, now))
                for link, name in rows
            ]

    async def revoke(self, operator_id: uuid.UUID, link_id: uuid.UUID) -> PurgeResult:
        """Fecha o link na hora e apaga as conversas dos visitantes dele."""
        now = self.clock()
        async with global_session(self.sessions, user_id=operator_id) as session:
            link = await session.get(DemoLink, link_id, with_for_update=True)
            if link is None or link.tenant_id is None:
                raise TestDriveError("Link não encontrado.")
            if link.revoked_at is None:
                link.revoked_at = now
            tenant_id = link.tenant_id
        log.info("test_drive_link_revogado", link_id=str(link_id))
        return await self.purge(tenant_id, link_id, reason="revogado", user_id=operator_id)

    async def summary(self, operator_id: uuid.UUID, link_id: uuid.UUID) -> SummaryView:
        """Resumo executivo (D119): congelado, se houver; ao vivo, enquanto as conversas
        existem; senão (link expurgado antes da 0027 ou do kit antigo), indisponível."""
        now = self.clock()
        async with global_session(self.sessions, user_id=operator_id) as session:
            link = await session.get(DemoLink, link_id)
            if link is None:
                raise TestDriveError("Link não encontrado.")
            tenant_id, status = link.tenant_id, _status(link, now)
            frozen, purged = link.summary_snapshot, link.purged_at is not None
        if frozen is not None:
            return SummaryView(ds.ORIGIN_FROZEN, status, frozen["resumo"], frozen)
        if purged or tenant_id is None:
            return SummaryView(ds.ORIGIN_LEGACY, status, None, None)
        async with tenant_session(self.sessions, tenant_id, user_id=operator_id) as session:
            link = await session.get(DemoLink, link_id)
            tenant = await session.get(Tenant, tenant_id)
            if link is None or tenant is None:  # pragma: no cover - lido acima
                raise TestDriveError("Link não encontrado.")
            if link.summary_snapshot is not None:  # congelou entre as duas leituras
                frozen = link.summary_snapshot
                return SummaryView(ds.ORIGIN_FROZEN, status, frozen["resumo"], frozen)
            return SummaryView(
                ds.ORIGIN_LIVE, status, ds.summarize(await collect(session, link, tenant)), None
            )

    # --- Expurgo ---------------------------------------------------------------------------

    async def purge(
        self, tenant_id: uuid.UUID, link_id: uuid.UUID, *, reason: str,
        user_id: uuid.UUID | None = None,
    ) -> PurgeResult:  # fmt: skip
        """Apaga só o que é do link: contatos dos telefones dos visitantes (conversas,
        mensagens, intenções, buscas e passagens em cascata), as imagens em disco e os
        próprios visitantes. Marca `purged_at` e grava `test_drive_purged` (só contagens)."""
        async with tenant_session(self.sessions, tenant_id, user_id=user_id) as session:
            link = await session.get(DemoLink, link_id, with_for_update=True)
            if link is None:
                raise TestDriveError("Link não encontrado.")
            await self._freeze_summary(session, link, reason)
            phones = list(
                await session.scalars(
                    select(DemoVisitor.phone_e164).where(DemoVisitor.link_id == link_id)
                )
            )
            # Só telefones da sub-faixa: nada de cliente real, mesmo com dado corrompido.
            phones = [p for p in phones if td.is_test_drive_phone(p)]
            keys = await media_keys(
                session,
                Conversation.contact_id.in_(
                    select(Contact.id).where(Contact.phone_e164.in_(phones))
                ),
            )
            deleted = await session.scalars(
                delete(Contact).where(Contact.phone_e164.in_(phones)).returning(Contact.id)
            )
            contacts = len(deleted.all())
            visitors = await session.scalars(
                delete(DemoVisitor).where(DemoVisitor.link_id == link_id).returning(DemoVisitor.id)
            )
            removed = len(visitors.all())
            link.purged_at = self.clock()
            await append_audit(
                session, tenant_id=tenant_id, event_type="test_drive_purged",
                payload={"link_id": str(link_id), "reason": reason, "contacts": contacts,
                         "visitors": removed, "media": len(keys)},
            )  # fmt: skip
        await delete_files(self.storage, tenant_id, keys)
        log.info("test_drive_expurgado", link_id=str(link_id), motivo=reason, contatos=contacts)
        return PurgeResult(contacts, removed)

    async def _freeze_summary(self, session: AsyncSession, link: DemoLink, reason: str) -> None:
        """Na transação do expurgo e antes dos DELETEs: o resumo ao vivo vira retrato (D119).
        Uma vez só: link já congelado, ou já expurgado (dados apagados), não é recalculado."""
        if link.summary_snapshot is not None or link.purged_at is not None:
            return
        tenant = await session.get(Tenant, link.tenant_id)
        if tenant is None:  # pragma: no cover - FK de demo_link.tenant_id
            raise TestDriveError("Imobiliária do link não encontrada.")
        link.summary_snapshot = {
            "resumo": ds.summarize(await collect(session, link, tenant)),
            "congelado_em": self.clock().isoformat(),
            "encerramento": reason,
        }
        await session.flush()

    async def purge_expired(self, ops_engine: AsyncEngine) -> int:
        """Scheduler, a cada 5 min: links vencidos (ou revogados) ainda não expurgados."""
        async with ops_engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT id, tenant_id FROM demo_link WHERE purged_at IS NULL"
                        " AND tenant_id IS NOT NULL"
                        " AND (expires_at <= :now OR revoked_at IS NOT NULL)"
                    ),
                    {"now": self.clock()},
                )
            ).all()
        done = 0
        for link_id, tenant_id in rows:
            try:
                await self.purge(tenant_id, link_id, reason="vencido")
            except Exception as exc:  # um link com falha não segura o expurgo dos outros (LGPD)
                log.error(
                    "test_drive_expurgo_falhou", link_id=str(link_id), erro=type(exc).__name__
                )
                continue
            done += 1
        return done

    # --- Visita ----------------------------------------------------------------------------

    async def open_link(self, token: str) -> str | None:
        """Token válido → visitante novo; devolve o valor do cookie. Senão, `None`."""
        token_hash = hash_token(token)
        async with token_session(self.sessions, token_hash) as session:
            link = await session.scalar(select(DemoLink).where(DemoLink.token_hash == token_hash))
            link_id = link.id if link is not None else None
            tenant_id = link.tenant_id if link is not None else None
        if link_id is None or tenant_id is None:
            return None
        secret = new_token()
        async with tenant_session(self.sessions, tenant_id) as session:
            link = await session.get(DemoLink, link_id, with_for_update=True)
            if link is None or not await self._usable(session, link):
                return None
            await self._new_visitor(session, link, hash_token(secret))
            link.visits += 1
            link.last_used_at = self.clock()
        log.info("test_drive_visita_iniciada", link_id=str(link_id))
        return cookie_value(tenant_id, secret)

    async def visit(self, cookie: str | None) -> Visit | None:
        """Visita do cookie, se o link ainda abre e a imobiliária pode atender."""
        parts = _split_cookie(cookie)
        if parts is None:
            return None
        tenant_id, secret = parts
        async with tenant_session(self.sessions, tenant_id) as session:
            visitor = await session.scalar(
                select(DemoVisitor)
                .where(DemoVisitor.cookie_hash == hash_token(secret),
                       DemoVisitor.replaced_at.is_(None))
                .order_by(DemoVisitor.created_at.desc())
                .limit(1)
            )  # fmt: skip
            if visitor is None:
                return None
            link = await session.get(DemoLink, visitor.link_id)
            tenant = await session.get(Tenant, tenant_id)
            if link is None or tenant is None or not await self._usable(session, link):
                return None
            return Visit(
                tenant_id, tenant.name, link.id, td.Mode(link.mode), visitor.phone_e164,
                td.Quota(link.messages_used, link.max_messages), tenant.paused_at is not None,
                link.expires_at,
            )  # fmt: skip

    async def say(self, visit: Visit, text: str) -> None:
        text = sim.clean_text(text)
        if not text:
            raise TestDriveError("Escreva uma mensagem antes de enviar.")
        now = self.clock()
        async with tenant_session(self.sessions, visit.tenant_id) as session:
            used = await session.scalar(
                update(DemoLink)
                .where(
                    DemoLink.id == visit.link_id,
                    DemoLink.messages_used < DemoLink.max_messages,
                    DemoLink.revoked_at.is_(None),
                    DemoLink.purged_at.is_(None),
                    DemoLink.expires_at > now,
                )
                .values(messages_used=DemoLink.messages_used + 1, last_used_at=now)
                .returning(DemoLink.messages_used)
            )
        if used is None:
            raise TestDriveError(td.Quota(1, 1).warning or "")
        message = InboundMessage(
            phone_number_id=CHANNEL, external_id=f"{sim.SIMULATED_ID_PREFIX}td.{uuid.uuid4().hex}",
            wa_id=visit.phone.removeprefix("+"), kind=MessageKind.TEXT, timestamp=now, text=text,
        )  # fmt: skip
        result = await ingest_for_tenant(
            message, tenant_id=visit.tenant_id, sessions=self.sessions, queue=self.queue, now=now
        )
        if result.silenced:
            log.info("test_drive_limite_anti_abuso")

    async def restart(self, visit: Visit, cookie: str) -> None:
        """Outro telefone fictício: a conversa recomeça do zero, como um cliente novo. O
        telefone antigo continua ligado ao link (o expurgo apaga os dois)."""
        parts = _split_cookie(cookie)
        if parts is None:
            return
        async with tenant_session(self.sessions, visit.tenant_id) as session:
            link = await session.get(DemoLink, visit.link_id, with_for_update=True)
            if link is None:
                return
            cookie_hash = hash_token(parts[1])
            await session.execute(
                update(DemoVisitor)
                .where(DemoVisitor.cookie_hash == cookie_hash, DemoVisitor.replaced_at.is_(None))
                .values(replaced_at=self.clock())
            )
            await self._new_visitor(session, link, cookie_hash)

    async def view(self, visit: Visit) -> TestDriveView:
        now = self.clock()
        state = SimulatorState(visit.tenant_name, None, {"phone": visit.phone})
        async with tenant_session(self.sessions, visit.tenant_id) as session:
            state = await read_conversation(session, state, visit.phone, now)
            link = await session.get(DemoLink, visit.link_id)
        quota = td.Quota(link.messages_used, link.max_messages) if link else visit.quota
        warning = (
            "O assistente está pausado nesta imobiliária: as mensagens ficam sem resposta."
            if visit.paused
            else None
        )
        return TestDriveView(state, quota, bool(state.handoffs), warning)

    # --- Internos --------------------------------------------------------------------------

    async def _usable(self, session: AsyncSession, link: DemoLink) -> bool:
        now = self.clock()
        if not td.opens(_status(link, now)) or link.tenant_id is None:
            return False
        tenant = await session.get(Tenant, link.tenant_id)
        return (
            tenant is not None
            and td.eligibility_problem(
                status=tenant.status, has_catalog=tenant.active_snapshot_id is not None
            )
            is None
        )

    async def _new_visitor(self, session: AsyncSession, link: DemoLink, cookie_hash: str) -> None:
        taken = set(
            await session.scalars(
                select(DemoVisitor.phone_e164).where(
                    DemoVisitor.phone_e164.like(f"+{td.TEST_DRIVE_PREFIX}%")
                )
            )
        )
        taken |= set(
            await session.scalars(
                select(Contact.phone_e164).where(
                    Contact.phone_e164.like(f"+{td.TEST_DRIVE_PREFIX}%")
                )
            )
        )
        if link.tenant_id is None:  # link do kit antigo: nunca abre (`_usable` já recusa)
            raise TestDriveError("Este link não abre mais.")
        phone = td.visitor_phone({p for p in taken if p})
        if phone is None:
            raise TestDriveError("Muitos visitantes nesta imobiliária agora. Tente de novo.")
        session.add(DemoVisitor(tenant_id=link.tenant_id, link_id=link.id,
                                cookie_hash=cookie_hash, phone_e164=phone))  # fmt: skip
        await session.flush()


@dataclass(frozen=True)
class TestDriveView:
    __test__ = False  # o nome começa com "Test", mas não é teste

    state: SimulatorState
    quota: td.Quota
    handed_off: bool
    warning: str | None


async def insert_link(
    session: AsyncSession, tenant: Tenant, *, token: str, settings: td.LinkSettings,
    operator_id: uuid.UUID, now: datetime,
) -> DemoLink:  # fmt: skip
    """Grava o link (só o hash do token) se a imobiliária pode receber test-drive; senão,
    `TestDriveError` com o motivo. Usado pelo painel e pelo `provision-demo` (D119)."""
    problem = _problem(tenant)
    if problem:
        raise TestDriveError(problem)
    link = DemoLink(
        tenant_id=tenant.id, token_hash=hash_token(token), label=settings.label,
        mode=str(settings.mode), expires_at=settings.expires_at(now),
        max_messages=settings.max_messages, created_by=operator_id, created_at=now,
    )  # fmt: skip
    session.add(link)
    await session.flush()
    await session.refresh(link)
    return link


async def audit_link_created(session: AsyncSession, link: DemoLink, operator_id: uuid.UUID) -> None:
    if link.tenant_id is None:  # pragma: no cover - link novo sempre tem imobiliária
        raise TestDriveError("Link sem imobiliária.")
    await append_audit(
        session, tenant_id=link.tenant_id, event_type="test_drive_created",
        payload={"link_id": str(link.id), "user_id": str(operator_id),
                 "mode": link.mode, "max_messages": link.max_messages,
                 "expires_at": link.expires_at.isoformat()},
    )  # fmt: skip


def _problem(tenant: Tenant) -> str | None:
    return td.eligibility_problem(
        status=tenant.status, has_catalog=tenant.active_snapshot_id is not None
    )


def _status(link: DemoLink, now: datetime) -> td.LinkStatus:
    return td.link_status(
        now=now, expires_at=link.expires_at, revoked_at=link.revoked_at,
        purged_at=link.purged_at, used=link.messages_used, limit=link.max_messages,
    )  # fmt: skip
