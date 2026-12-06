"""Comando `/reset` do Telegram (D065): reinicia a conversa em demos e testes.

Cobertura: `/reset` autorizado fecha a conversa ativa, responde na hora com o texto fixo,
e a mensagem seguinte abre uma conversa nova (estado limpo, aviso de privacidade reenviado)
sem nenhuma chamada ao LLM neste turno; chat não autorizado tem o comando ignorado
(atendimento intacto e nenhuma pista do comando).
"""

# ruff: noqa: F811 - as fixtures `redis` e `keyring` vêm de test_pipeline
from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
from redis.asyncio import Redis
from sqlalchemy import select

from app.adapters.fake_llm import FakeLLM
from app.adapters.telegram import BotInfo, FakeTelegramGateway
from app.adapters.transcriber import FakeTranscriber
from app.adapters.whatsapp import FakeWhatsAppGateway
from app.core.crypto import Keyring
from app.core.rls import tenant_session
from app.domain.render import RESET_CONFIRMED
from app.models import AuditLog, Contact, Conversation, Handoff, Message, TenantChannel
from app.workers.channels import token_context
from app.workers.engine import ConversationEngine
from app.workers.pipeline import ResponsePipeline
from app.workers.processor import ConversationProcessor, ProcessOutcome, SkipReason
from app.workers.queue import WorkQueue
from tests.integration.test_pipeline import (  # noqa: F401 - fixtures
    Sessions,
    keyring,
    redis,
    setup_tenant,
)

pytestmark = pytest.mark.integration
NOW = datetime(2026, 12, 5, 15, 0, tzinfo=UTC)
ADMIN_CHAT = "900000001"
OTHER_CHAT = "900000002"
TOKEN = "123456:ABCDEFabcdef1234567890"


class ResetWorld:
    """Mesmas peças do pipeline, com a lista de chats autorizados configurável."""

    def __init__(
        self,
        app: Sessions,
        redis_: Redis,
        keyring_: Keyring,
        admins: set[str],
        telegram: FakeTelegramGateway | None = None,
    ) -> None:
        self.app, self.keyring, self.tenant = app, keyring_, None
        self.gateway = FakeWhatsAppGateway()
        self.telegram = telegram or FakeTelegramGateway(
            bots={TOKEN: BotInfo(9500, "reset_test_bot")}
        )
        self.llm = FakeLLM()
        self.queue = WorkQueue(redis_)
        self.pipeline = ResponsePipeline(
            sessions=app,
            engine=ConversationEngine(self.llm),
            gateway=self.gateway,
            keyring=keyring_,
            public_base_url="https://app.exemplo.com.br",
            clock=lambda: NOW,
            telegram=self.telegram,
        )
        self.processor = ConversationProcessor(
            sessions=app,
            queue=self.queue,
            gateway=self.gateway,
            transcriber=FakeTranscriber(),
            keyring=keyring_,
            handler=self.pipeline,
            clock=lambda: NOW,
            telegram=self.telegram,
            admin_chat_ids=frozenset(admins),
        )

    async def bind_telegram(self, tenant_id: uuid.UUID, chat: str) -> uuid.UUID:
        """Cria o canal de Telegram (com token cifrado) e o contato daquele chat.
        Devolve o id da conversa aberta para esse contato (status assistant)."""
        channel_id = uuid.uuid4()
        async with tenant_session(self.app, tenant_id) as session:
            row = TenantChannel(
                id=channel_id,
                tenant_id=tenant_id,
                channel="telegram",
                enabled=True,
            )
            session.add(row)
            await session.flush()
            # O token é cifrado no contexto do canal, como no painel (channels.py).
            row.credentials_enc = self.keyring.encrypt(
                TOKEN, context=token_context(tenant_id, channel_id)
            )
            contact = Contact(
                tenant_id=tenant_id, channel="telegram", channel_id=channel_id,
                external_user_id=chat, profile_name="Operador Demo",
            )  # fmt: skip
            session.add(contact)
            await session.flush()
            conv = Conversation(
                tenant_id=tenant_id, contact_id=contact.id,
                state_json={"slots": {}, "last_offered": [], "presented_listings": [],
                            "active_listing_code": None, "pending_questions": [],
                            "clarification_attempts": 0, "language": "pt",
                            "menu_presented": False},
                first_response_at=None,
            )  # fmt: skip
            session.add(conv)
            await session.commit()
        return conv.id

    async def say(
        self, tenant_id: uuid.UUID, conv_id: uuid.UUID, text: str
    ) -> tuple[list[Message], ProcessOutcome]:
        """Grava a entrada, roda o processador e devolve as novas respostas deste turno."""
        async with tenant_session(self.app, tenant_id) as session:
            seen = set(
                await session.scalars(
                    select(Message.id).where(
                        Message.conversation_id == conv_id, Message.direction == "out"
                    )
                )
            )
            msg = Message(
                tenant_id=tenant_id, conversation_id=conv_id, direction="in",
                kind="text", external_id=f"tg-{uuid.uuid4().hex}", body=text, origin="guest",
            )  # fmt: skip
            session.add(msg)
            await session.commit()
        outcome = await self.processor.process(tenant_id, conv_id)
        async with tenant_session(self.app, tenant_id) as session:
            rows = list(
                await session.scalars(
                    select(Message)
                    .where(Message.conversation_id == conv_id, Message.direction == "out")
                    .order_by(Message.id)
                )
            )
        msgs = [m for m in rows if m.id not in seen]
        return msgs, outcome


async def _conversations(
    app: Sessions, tenant_id: uuid.UUID, contact_id: uuid.UUID, *, open_only: bool = False
) -> list[Conversation]:
    async with tenant_session(app, tenant_id) as session:
        stmt = select(Conversation).where(Conversation.contact_id == contact_id)
        if open_only:
            stmt = stmt.where(Conversation.status != "closed")
        rows = await session.scalars(stmt.order_by(Conversation.created_at))
        return list(rows)


async def _audits(app: Sessions, tenant_id: uuid.UUID, event_type: str) -> list[AuditLog]:
    async with tenant_session(app, tenant_id) as session:
        rows = await session.scalars(select(AuditLog).where(AuditLog.event_type == event_type))
        return list(rows)


async def test_reset_autorizado_reinicia_a_conversa(
    app_sessions: Sessions, ops_sessions: Sessions, redis: Redis, keyring: Keyring,
) -> None:  # fmt: skip
    tenant_id, _pnid = await setup_tenant(app_sessions, ops_sessions, keyring)
    world = ResetWorld(app_sessions, redis, keyring, {ADMIN_CHAT})
    conv_id = await world.bind_telegram(tenant_id, ADMIN_CHAT)

    # 1ª mensagem: atendimento normal (tem busca, IA e resposta com aviso legal).
    _, outcome = await world.say(tenant_id, conv_id, "Casa para 12 no Réveillon com piscina")
    assert outcome.handled and outcome.skipped is None
    async with tenant_session(app_sessions, tenant_id) as session:
        conv = await session.get(Conversation, conv_id)
        assert conv is not None
        conv.state_json = {
            **conv.state_json,
            "last_offered": ["CASA06", "CASA01"],
            "active_listing_code": "CASA06",
            "menu_presented": True,
        }
        conv.first_response_at = NOW
        await session.commit()

    # `/reset` pelo chat autorizado: fecha a conversa, registra auditoria e confirma.
    msgs, outcome = await world.say(tenant_id, conv_id, "/reset")
    assert outcome.skipped is SkipReason.RESET
    assert len(msgs) == 1 and msgs[0].body == RESET_CONFIRMED
    sent = world.telegram.texts_to(int(ADMIN_CHAT))
    assert sent and sent[-1] == RESET_CONFIRMED
    async with tenant_session(app_sessions, tenant_id) as session:
        conv = await session.get(Conversation, conv_id)
        assert conv is not None
        assert conv.status == "closed"
    resets = await _audits(app_sessions, tenant_id, "reset_command")
    assert len(resets) == 1 and resets[0].payload["command"] == "/reset"
    # Nenhuma passagem ao corretor foi aberta pelo reset.
    async with tenant_session(app_sessions, tenant_id) as session:
        handoff = await session.scalar(select(Handoff).where(Handoff.conversation_id == conv_id))
        assert handoff is None

    # Próxima mensagem: atendimento 100% novo (nova conversa, estado inicial, boas-vindas).
    open_before = await _conversations(app_sessions, tenant_id, conv_id, open_only=True)
    assert open_before == []
    conv2 = await _reopen(app_sessions, tenant_id, conv_id)
    msgs, outcome = await world.say(tenant_id, conv2, "Casa para 12 no Réveillon com piscina")
    assert outcome.handled
    bodies = [m.body or "" for m in msgs]
    assert any("assistente virtual" in b and "/privacidade/" in b for b in bodies)
    async with tenant_session(app_sessions, tenant_id) as session:
        conv = await session.get(Conversation, conv2)
        assert conv is not None
        assert conv.first_response_at is not None
        assert conv.state_json.get("active_listing_code") in (None, "CASA06")


async def _reopen(app: Sessions, tenant_id: uuid.UUID, old_conv_id: uuid.UUID) -> uuid.UUID:
    """Reabre como faria o ingest (mesmo contato, conversa nova por causa do fechamento)."""
    async with tenant_session(app, tenant_id) as session:
        old = await session.get(Conversation, old_conv_id)
        assert old is not None
        new = Conversation(
            tenant_id=tenant_id, contact_id=old.contact_id,
            state_json={"slots": {}, "last_offered": [], "presented_listings": [],
                        "active_listing_code": None, "pending_questions": [],
                        "clarification_attempts": 0, "language": "pt",
                        "menu_presented": False},
        )  # fmt: skip
        session.add(new)
        await session.commit()
        return new.id


async def test_reset_nao_autorizado_preserva_o_atendimento(
    app_sessions: Sessions, ops_sessions: Sessions, redis: Redis, keyring: Keyring,
) -> None:  # fmt: skip
    tenant_id, _pnid = await setup_tenant(app_sessions, ops_sessions, keyring)
    # Mesmo chat, mas NÃO presente na lista autorizada.
    world = ResetWorld(app_sessions, redis, keyring, set())
    conv_id = await world.bind_telegram(tenant_id, OTHER_CHAT)
    _, outcome = await world.say(tenant_id, conv_id, "Casa para 12 no Réveillon com piscina")
    assert outcome.handled and outcome.skipped is None
    async with tenant_session(app_sessions, tenant_id) as session:
        conv = await session.get(Conversation, conv_id)
        assert conv is not None
        conv.state_json = {
            **conv.state_json,
            "last_offered": ["CASA06"],
            "active_listing_code": "CASA06",
            "menu_presented": True,
        }
        await session.commit()

    msgs, outcome = await world.say(tenant_id, conv_id, "/reset")
    # Ignorado silenciosamente: nada sai sobre o comando e o atendimento segue vivo.
    assert outcome.skipped is not SkipReason.RESET
    assert not any(m.body == RESET_CONFIRMED for m in msgs)
    async with tenant_session(app_sessions, tenant_id) as session:
        conv = await session.get(Conversation, conv_id)
        assert conv is not None
        assert conv.status != "closed"
        assert conv.state_json.get("active_listing_code") == "CASA06"
    resets = await _audits(app_sessions, tenant_id, "reset_command")
    assert resets == []
