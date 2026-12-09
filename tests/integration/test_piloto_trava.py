# ruff: noqa: F811 - as fixtures `world`, `redis` e `keyring` vêm de test_handoffs/test_pipeline
"""Piloto (D090): trava humana, idempotência e situações da imobiliária junto com a visita.

- Pausa geral: o "1" e o "2" do corretor continuam valendo (é a equipe falando), mas nada sai ao
  cliente; a trilha registra e o corretor é avisado para falar com ele.
- Modo sombra: o assistente não segura horário, então não há visita para confirmar ou recusar e o
  cliente não recebe nada.
- Reentrega da Meta do "1" do corretor (mesmo `wamid`): nada se repete.
- Eco do app WhatsApp Business: só a conversa respondida fica em silêncio; o "1" do corretor
  continua funcionando nela.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select, update

from app.adapters.whatsapp_webhook import EchoMessage, InboundMessage, WebhookBatch
from app.core.rls import tenant_session
from app.models import AuditLog, Booking, Contact, Conversation, Tenant
from app.models.enums import MessageKind, TenantStatus
from app.workers.ingest import ingest_batch
from tests.integration.test_agenda_etapa4 import _agenda_on, _bookings, _texts_to
from tests.integration.test_handoffs import ANA, GUEST, World, team, world  # noqa: F401
from tests.integration.test_pipeline import keyring, redis  # noqa: F401

pytestmark = pytest.mark.integration
OTHER_GUEST = "5511977776666"


async def _set(world: World, **values: object) -> None:
    async with tenant_session(world.app, world.tenant) as session:
        await session.execute(update(Tenant).where(Tenant.id == world.tenant).values(**values))


async def _events(world: World) -> list[str]:
    async with tenant_session(world.app, world.tenant) as session:
        return list(await session.scalars(select(AuditLog.event_type).order_by(AuditLog.seq)))


async def _hold(world: World) -> str:
    """Cliente escolhe o 1º horário; devolve o telefone (sem +) do corretor avisado."""
    await world.say("Quero agendar uma visita na CASA03")
    await world.say("1")
    [hold] = await _bookings(world.app, world.tenant)
    assert hold.status == "hold"
    return next(m.to for m in world.gateway.templates if m.template == "passagem_corretor")


async def _conversation(world: World, phone: str) -> Conversation:
    async with tenant_session(world.app, world.tenant) as session:
        found = await session.scalar(
            select(Conversation).join(Contact, Contact.id == Conversation.contact_id)
            .where(Contact.phone_e164 == f"+{phone}")
            .order_by(Conversation.created_at.desc()).limit(1)
        )  # fmt: skip
    assert found is not None
    return found


async def test_paused_assistant_still_takes_broker_1_but_sends_nothing_to_the_client(
    world: World,
) -> None:
    await team(world)
    await _agenda_on(world)
    broker = await _hold(world)
    to_client = len(_texts_to(world, f"+{GUEST}"))
    await _set(world, paused_at=world.clock.now)

    await world.say("1", sender=broker)
    [booking] = await _bookings(world.app, world.tenant)
    assert booking.status == "confirmed"
    assert len(_texts_to(world, f"+{GUEST}")) == to_client  # pausado: nada ao cliente
    assert "não pôde ser avisado" in _texts_to(world, f"+{broker}")[-1]
    assert "visit_client_not_notified" in await _events(world)

    await world.say("Oi, a visita está de pé?")  # o cliente escreve: o assistente segue quieto
    assert len(_texts_to(world, f"+{GUEST}")) == to_client


async def test_paused_assistant_decline_goes_to_the_team_without_reoffer(world: World) -> None:
    await team(world)
    await _agenda_on(world)
    broker = await _hold(world)
    to_client = len(_texts_to(world, f"+{GUEST}"))
    await _set(world, paused_at=world.clock.now)

    await world.say("2", sender=broker)
    [booking] = await _bookings(world.app, world.tenant)
    assert booking.status == "cancelled"
    assert len(_texts_to(world, f"+{GUEST}")) == to_client  # sem nova oferta automática
    reply = _texts_to(world, f"+{broker}")[-1]
    assert "não pôde receber novas opções" in reply and "Limite" not in reply
    events = await _events(world)
    assert "visit_reoffer_stopped" in events and "visit_reoffer_sent" not in events
    async with tenant_session(world.app, world.tenant) as session:
        stopped = await session.scalar(
            select(AuditLog.payload).where(AuditLog.event_type == "visit_reoffer_stopped")
        )
    assert stopped is not None and stopped["why"] == "unreachable"


async def test_shadow_mode_never_holds_a_slot_so_1_and_2_find_nothing(world: World) -> None:
    await team(world)
    await _agenda_on(world)
    await _set(world, status=TenantStatus.SHADOW)
    await world.say("Quero agendar uma visita na CASA03")
    await world.say("1")
    assert await _bookings(world.app, world.tenant) == []
    assert _texts_to(world, f"+{GUEST}") == []  # sombra: o cliente é atendido pela equipe
    assert world.gateway.templates == []  # e nenhum aviso de passagem sai

    await world.say("2", sender=ANA.removeprefix("+"))
    assert "Não encontrei visita pré-agendada" in _texts_to(world, ANA)[-1]
    assert await _bookings(world.app, world.tenant) == []
    assert "shadow_response" in await _events(world)


async def test_meta_redelivery_of_the_broker_1_confirms_once(world: World) -> None:
    await team(world)
    await _agenda_on(world)
    broker = await _hold(world)
    message = InboundMessage(
        phone_number_id=world.pnid, external_id=f"wamid.b{uuid.uuid4().hex}", wa_id=broker,
        kind=MessageKind.TEXT, timestamp=world.clock.now, text="1",
    )  # fmt: skip
    for _ in range(3):  # a Meta reenvia a fila acumulada
        await ingest_batch(WebhookBatch(messages=[message]), sessions=world.app,
                           queue=world.queue, now=world.clock.now)  # fmt: skip
        await world.processor.process(world.tenant, (await _conversation(world, broker)).id)
    [booking] = await _bookings(world.app, world.tenant)
    assert booking.status == "confirmed"
    confirmations = [t for t in _texts_to(world, f"+{GUEST}") if "está confirmada" in t]
    assert len(confirmations) == 1
    assert (await _events(world)).count("booking_confirmed") == 1


async def test_echo_mutes_only_that_client_and_broker_1_still_confirms(world: World) -> None:
    await team(world)
    await _agenda_on(world)
    broker = await _hold(world)
    await world.say("Oi, tem casa para 4?", sender=OTHER_GUEST)
    echo = EchoMessage(
        phone_number_id=world.pnid, external_id=f"wamid.e{uuid.uuid4().hex}", to_wa_id=GUEST,
        kind=MessageKind.TEXT, timestamp=world.clock.now, text="Oi, aqui é a corretora",
    )  # fmt: skip
    for _ in range(2):  # eco reentregue não estende nem duplica nada
        await ingest_batch(WebhookBatch(echoes=[echo]), sessions=world.app, queue=world.queue,
                           now=world.clock.now, echo_mute=True)  # fmt: skip
    muted = await _conversation(world, GUEST)
    assert muted.status == "human" and muted.muted_until is not None
    assert (await _conversation(world, OTHER_GUEST)).muted_until is None
    assert (await _events(world)).count("business_app_message") == 1

    to_client = len(_texts_to(world, f"+{GUEST}"))
    await world.say("Pode ser amanhã?")  # o cliente responde à corretora: o assistente fica quieto
    assert len(_texts_to(world, f"+{GUEST}")) == to_client
    other_before = len(_texts_to(world, f"+{OTHER_GUEST}"))
    await world.say("e com piscina?", sender=OTHER_GUEST)  # o outro cliente segue atendido
    assert len(_texts_to(world, f"+{OTHER_GUEST}")) == other_before + 1

    await world.say("1", sender=broker)  # a corretora confirma a visita pelo comando
    async with tenant_session(world.app, world.tenant) as session:
        booking = await session.scalar(select(Booking))
    assert booking is not None and booking.status == "confirmed"
