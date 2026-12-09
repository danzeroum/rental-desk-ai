# ruff: noqa: F811 - as fixtures `world`, `redis` e `keyring` vêm de test_handoffs/test_pipeline
"""Operação real (D087): resposta pelo app do WhatsApp silencia só aquela conversa pelo tempo
escolhido; o painel devolve ao assistente; reentrega da Meta não duplica resposta nem aviso."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import timedelta

import pytest
from sqlalchemy import select, update

from app.adapters.whatsapp_webhook import EchoMessage, InboundMessage, WebhookBatch
from app.core.config import Settings
from app.core.rls import tenant_session
from app.models import AuditLog, Contact, Conversation, Tenant
from app.models.enums import HandoffStatus, MemberRole, MessageKind
from app.web.routes_settings import TAKEOVER_LABELS
from app.workers.ingest import TAKEOVER_CHOICES, ingest_batch
from tests.integration.panel_client import PanelClient, panel_client
from tests.integration.test_handoffs import GUEST, World, team, world  # noqa: F401
from tests.integration.test_panel_manager import _member
from tests.integration.test_pipeline import keyring, redis  # noqa: F401

pytestmark = pytest.mark.integration
OTHER_GUEST = "5511977776666"


@pytest.fixture
def panel(settings: Settings) -> Iterator[PanelClient]:
    with panel_client(settings) as client:
        yield client


async def _echo(world: World, to: str = GUEST, external_id: str | None = None) -> None:
    echo = EchoMessage(
        phone_number_id=world.pnid, external_id=external_id or f"wamid.e{uuid.uuid4().hex}",
        to_wa_id=to, kind=MessageKind.TEXT, timestamp=world.clock.now, text="Oi, aqui é a Ana",
    )  # fmt: skip
    await ingest_batch(
        WebhookBatch(echoes=[echo]), sessions=world.app, queue=world.queue,
        now=world.clock.now, echo_mute=True,
    )  # fmt: skip


async def _conversation(world: World, phone: str) -> Conversation:
    async with tenant_session(world.app, world.tenant) as session:
        conversation = await session.scalar(
            select(Conversation)
            .join(Contact, Contact.id == Conversation.contact_id)
            .where(Contact.phone_e164 == f"+{phone}")
            .order_by(Conversation.created_at.desc())
            .limit(1)
        )
    assert conversation is not None
    return conversation


def test_takeover_choices_match_the_panel() -> None:
    assert tuple(m for m, _ in TAKEOVER_LABELS) == TAKEOVER_CHOICES


async def test_reply_from_the_app_silences_only_that_conversation_for_the_chosen_time(
    world: World,
) -> None:
    async with tenant_session(world.app, world.tenant) as session:
        await session.execute(
            update(Tenant).where(Tenant.id == world.tenant).values(human_takeover_minutes=30)
        )
    await world.say("Oi, quero uma casa")
    await world.say("Oi, quero uma casa", sender=OTHER_GUEST)
    sent_before = len(world.gateway.sent)
    await _echo(world)  # a Ana respondeu pelo celular ao primeiro cliente
    muted = await _conversation(world, GUEST)
    assert muted.muted_until == world.clock.now + timedelta(minutes=30)
    assert (await _conversation(world, OTHER_GUEST)).muted_until is None

    await world.say("Ana, pode ser amanhã?")  # o cliente responde: o assistente fica quieto
    await world.say("e para 6 pessoas?", sender=OTHER_GUEST)  # o outro segue atendido
    to = [m.to for m in world.gateway.sent[sent_before:]]
    assert GUEST not in to and OTHER_GUEST in to

    world.advance(31)  # passou o tempo escolhido: o assistente volta
    await world.say("alguém aí?")
    assert GUEST in [m.to for m in world.gateway.sent]


async def test_echo_assumes_the_open_handoff_and_repeated_echo_is_ignored(world: World) -> None:
    await team(world)
    await world.say("Quero falar com um corretor")
    echo_id = f"wamid.e{uuid.uuid4().hex}"
    await _echo(world, external_id=echo_id)
    await _echo(world, external_id=echo_id)  # a Meta reentrega o mesmo eco
    handoff = await world.handoff()
    assert (handoff.status, handoff.assumed_via) == (HandoffStatus.ASSUMED, "echo")
    async with tenant_session(world.app, world.tenant) as session:
        events = list(await session.scalars(
            select(AuditLog.event_type).where(AuditLog.event_type == "business_app_message")
        ))  # fmt: skip
    assert len(events) == 1


async def test_panel_lists_silenced_conversations_and_gives_them_back(
    world: World, panel: PanelClient
) -> None:
    await team(world)
    await world.say("Oi, quero uma casa")
    await _echo(world)
    _, gestor = await _member(world.app, world.tenant, MemberRole.GESTOR)
    panel.login(gestor)
    page = panel.get("/painel/passagens").text
    assert "Em atendimento humano" in page and "Devolver ao assistente" in page
    conversation = await _conversation(world, GUEST)
    back = panel.post(f"/painel/conversas/{conversation.id}/devolver", {})
    assert back.status_code == 303 and back.headers["location"].endswith("ok=devolvida")
    assert "Conversa devolvida ao assistente." in panel.get("/painel/passagens?ok=devolvida").text
    async with tenant_session(world.app, world.tenant) as session:
        fresh = await session.get(Conversation, conversation.id)
        trail = list(await session.scalars(
            select(AuditLog.event_type).where(AuditLog.event_type == "assistant_resumed")
        ))  # fmt: skip
    assert fresh is not None and fresh.status == "assistant" and len(trail) == 1
    sent_before = len(world.gateway.sent)
    await world.say("voltei, tem casa para 4?")
    assert GUEST in [m.to for m in world.gateway.sent[sent_before:]]


async def test_settings_save_the_takeover_time(world: World, panel: PanelClient) -> None:
    _, gestor = await _member(world.app, world.tenant, MemberRole.GESTOR)
    panel.login(gestor)
    form = {"assistant_name": "Lia", "tone": "formal", "human_takeover_minutes": "60"}
    assert panel.post("/painel/configuracoes", form).status_code == 303
    async with tenant_session(world.app, world.tenant) as session:
        tenant = await session.get(Tenant, world.tenant)
    assert tenant is not None and tenant.human_takeover_minutes == 60
    bad = panel.post("/painel/configuracoes", {**form, "human_takeover_minutes": "45"})
    assert bad.status_code == 400 and "tempos de silêncio" in bad.text


async def test_meta_redelivery_after_downtime_does_not_duplicate_anything(world: World) -> None:
    """A Meta reenvia a fila acumulada depois de uma queda: mesma mensagem (mesmo wamid) de
    novo. Nem resposta, nem passagem, nem aviso ao corretor se repetem."""
    await team(world)
    message = InboundMessage(
        phone_number_id=world.pnid, external_id=f"wamid.r{uuid.uuid4().hex}", wa_id=GUEST,
        kind=MessageKind.TEXT, timestamp=world.clock.now, text="Quero falar com um corretor",
    )  # fmt: skip
    first = await ingest_batch(WebhookBatch(messages=[message]), sessions=world.app,
                               queue=world.queue, now=world.clock.now)  # fmt: skip
    assert first.stored == 1
    conversation = await _conversation(world, GUEST)
    await world.processor.process(world.tenant, conversation.id)
    sent, templates = len(world.gateway.sent), len(world.gateway.templates)
    handoff = await world.handoff()
    for _ in range(3):  # reentregas
        again = await ingest_batch(WebhookBatch(messages=[message]), sessions=world.app,
                                   queue=world.queue, now=world.clock.now)  # fmt: skip
        assert (again.stored, again.duplicates, again.scheduled) == (0, 1, 0)
        await world.processor.process(world.tenant, conversation.id)
    assert len(world.gateway.sent) == sent and len(world.gateway.templates) == templates
    assert (await world.handoff()).id == handoff.id
