"""Captura de lance/proposta (D129, DMN-02) ponta a ponta, contra o banco real.

Pipeline de verdade com o FakeLLM: o lance vira passagem + Ficha da Proposta (RLS) com o template
fixo; o valor citado nunca volta ao cliente; o livro de decisões guarda só o evento anônimo;
fora do horário muda o template e a flag. Painel: fila por imobiliária (sem vazar a outra),
"Marcar como retornado" com CSRF e auditoria, contato só para gestor, Atividade com os números.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.adapters.fake_llm import FakeLLM
from app.core.config import Settings
from app.core.crypto import Keyring
from app.core.rls import global_session, tenant_session
from app.domain import proposal
from app.models import AppUser, AuditLog, DecisionLedger, Handoff, Proposal, TenantMember
from app.models.enums import MemberRole
from app.workers.decision_ledger import DecisionLedgerWriter
from tests.conftest import make_settings
from tests.integration.panel_client import PanelClient, panel_client, user_with_password
from tests.integration.test_pipeline import GUEST, World, keyring, redis, setup_tenant

pytestmark = pytest.mark.integration
Sessions = async_sessionmaker[AsyncSession]
__all__ = ["keyring", "redis"]  # fixtures reaproveitadas do teste do pipeline

BID = "Ofereço R$ 1.500 de diária na CASA01, meu CPF 123.456.789-09"
SUNDAY_NIGHT = datetime(2026, 11, 23, 1, 0, tzinfo=UTC)  # domingo 22h em Brasília


async def _world(
    app: Sessions, ops: Sessions, redis: Redis, keyring: Keyring
) -> tuple[World, uuid.UUID, str]:
    tenant_id, pnid = await setup_tenant(app, ops, keyring)
    world = World(app, redis, keyring, FakeLLM())
    world.processor.ledger = DecisionLedgerWriter(app)
    return world, tenant_id, pnid


async def _proposals(app: Sessions, tenant_id: uuid.UUID) -> list[Proposal]:
    async with tenant_session(app, tenant_id) as session:
        return list((await session.execute(select(Proposal))).scalars())


async def _ledger(app: Sessions, tenant_id: uuid.UUID) -> list[DecisionLedger]:
    async with tenant_session(app, tenant_id) as session:
        query = select(DecisionLedger).order_by(DecisionLedger.created_at)
        return list((await session.execute(query)).scalars())


async def test_bid_becomes_proposal_with_fixed_template(
    app_sessions: Sessions, ops_sessions: Sessions, redis: Redis, keyring: Keyring
) -> None:
    world, tenant_id, pnid = await _world(app_sessions, ops_sessions, redis, keyring)
    await world.say(pnid, BID)
    sent = world.gateway.sent[-1].body
    assert sent.endswith(proposal.reply("CASA01", in_business_hours=True))
    assert "1.500" not in sent.split("Anotei sua proposta")[1]

    (row,) = await _proposals(app_sessions, tenant_id)
    assert (row.property_ref, row.kind, row.amount_cents) == ("CASA01", "valor", 150_000)
    assert row.status == "pendente" and row.qualification == proposal.QUALIFICATION
    assert row.in_business_hours is True and row.template_version == proposal.TEMPLATE_VERSION
    assert "123.456.789-09" not in row.excerpt and "[CPF]" in row.excerpt
    async with tenant_session(app_sessions, tenant_id) as session:
        handoff = await session.get(Handoff, row.handoff_id)
    assert handoff is not None and handoff.reason == "proposal"


async def test_ledger_gets_only_the_anonymous_event(
    app_sessions: Sessions, ops_sessions: Sessions, redis: Redis, keyring: Keyring
) -> None:
    world, tenant_id, pnid = await _world(app_sessions, ops_sessions, redis, keyring)
    await world.say(pnid, BID)
    (row,) = await _ledger(app_sessions, tenant_id)
    details = row.elevated_details or {}
    assert details["business_event"] == "proposta_recebida"
    assert details["business_hours"] is True
    assert "CASA01" in row.property_codes
    dump = " ".join(str(getattr(row, c.key)) for c in DecisionLedger.__table__.columns)
    for leaked in ("1.500", "150000", "Ofereço", "123.456", GUEST, "Ana Souza", "diária"):
        assert leaked not in dump, leaked


async def test_out_of_hours_changes_template_and_flag(
    app_sessions: Sessions, ops_sessions: Sessions, redis: Redis, keyring: Keyring
) -> None:
    world, tenant_id, pnid = await _world(app_sessions, ops_sessions, redis, keyring)
    world.pipeline.clock = lambda: SUNDAY_NIGHT
    await world.say(pnid, BID)
    assert world.gateway.sent[-1].body.endswith(proposal.reply("CASA01", in_business_hours=False))
    (row,) = await _proposals(app_sessions, tenant_id)
    assert row.in_business_hours is False
    (entry,) = await _ledger(app_sessions, tenant_id)
    assert (entry.elevated_details or {})["business_hours"] is False


async def test_budget_without_focus_is_not_a_bid(
    app_sessions: Sessions, ops_sessions: Sessions, redis: Redis, keyring: Keyring
) -> None:
    world, tenant_id, pnid = await _world(app_sessions, ops_sessions, redis, keyring)
    await world.say(pnid, "Pago até 1.500 a diária, casa para 4 de 10/12 a 15/12")
    assert await _proposals(app_sessions, tenant_id) == []
    assert "Anotei sua proposta" not in world.gateway.sent[-1].body


# --- Painel ----------------------------------------------------------------------------------


@pytest.fixture
def settings() -> Settings:
    return make_settings()


@pytest.fixture
def panel(settings: Settings) -> Iterator[PanelClient]:
    with panel_client(settings) as client:
        yield client


async def _member(app: Sessions, tenant_id: uuid.UUID, role: MemberRole) -> str:
    user_id, email, hashed = user_with_password(role.value)
    async with global_session(app) as session:
        session.add(
            AppUser(id=user_id, email=email, display_name=role.value.title(), password_hash=hashed)
        )
    async with tenant_session(app, tenant_id) as session:
        session.add(TenantMember(tenant_id=tenant_id, user_id=user_id, role=role))
    return email


async def _two_agencies(
    app: Sessions, ops: Sessions, redis: Redis, keyring: Keyring
) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID]:
    world, mine, pnid = await _world(app, ops, redis, keyring)
    await world.say(pnid, BID)
    await redis.delete("rd:debounce:due")  # cada mundo lê a primeira conversa da fila
    other_world, other, other_pnid = await _world(app, ops, redis, keyring)
    await other_world.say(other_pnid, "Aceita carro na troca da CASA02?")
    (theirs,) = await _proposals(app, other)
    return mine, other, theirs.id


async def test_queue_is_per_agency_and_marks_returned(
    panel: PanelClient,
    app_sessions: Sessions,
    ops_sessions: Sessions,
    redis: Redis,
    keyring: Keyring,
) -> None:
    mine, _other, theirs = await _two_agencies(app_sessions, ops_sessions, redis, keyring)
    (own,) = await _proposals(app_sessions, mine)
    panel.login(await _member(app_sessions, mine, MemberRole.CORRETOR))

    page = panel.get("/painel/propostas").text
    assert "REF. CASA01" in page and "Valor oferecido · R$ 1.500,00" in page
    assert "Intenção não vinculante" in page and "Fora do horário" not in page
    assert "CASA02" not in page and "carro" not in page  # nada da outra imobiliária
    assert GUEST not in page  # corretor sem a passagem assumida não vê o contato

    denied = panel.post(f"/painel/propostas/{theirs}/retornado")
    assert denied.headers["location"].endswith("aviso=indisponivel")
    no_csrf = panel.http.post(f"/painel/propostas/{own.id}/retornado", follow_redirects=False)
    assert no_csrf.status_code in {400, 403}

    done = panel.post(f"/painel/propostas/{own.id}/retornado")
    assert done.headers["location"].endswith("aviso=retornado")
    again = panel.post(f"/painel/propostas/{own.id}/retornado")
    assert again.headers["location"].endswith("aviso=indisponivel")
    (after,) = await _proposals(app_sessions, mine)
    assert after.status == "retornado" and after.returned_at is not None
    assert after.returned_by is not None
    async with tenant_session(app_sessions, mine) as session:
        events = list(await session.scalars(
            select(AuditLog.event_type).where(AuditLog.event_type == "proposal_returned")
        ))  # fmt: skip
    assert events == ["proposal_returned"]
    (theirs_row,) = await _proposals(app_sessions, _other)
    assert theirs_row.status == "pendente"
    returned = panel.get("/painel/propostas?mostrar=retornadas").text
    assert "Retornada em" in returned and "Corretor" in returned


async def test_manager_sees_contact_and_activity_numbers(
    panel: PanelClient,
    app_sessions: Sessions,
    ops_sessions: Sessions,
    redis: Redis,
    keyring: Keyring,
) -> None:
    mine, _other, _ = await _two_agencies(app_sessions, ops_sessions, redis, keyring)
    panel.login(await _member(app_sessions, mine, MemberRole.GESTOR))
    assert f"+{GUEST}" in panel.get("/painel/propostas").text
    activity = panel.get("/painel/atividade?dias=30").text
    assert "Propostas e lances recebidos" in activity
    assert "Propostas registradas" in activity and "Valor oferecido" in activity
    assert "Permuta" not in activity  # a permuta é da outra imobiliária
    assert "Modo Número" in activity and "não têm atribuição automática" in activity
