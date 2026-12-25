"""Processamento de um lote de mensagens de uma conversa (SPEC, seção 3, passos 3-4).

1. Lê as mensagens de entrada ainda não tratadas (transação curta).
2. Portões: imobiliária pausada (RF19), contato com opt-out (RF21), conversa muda
   porque o corretor assumiu (RF11) ou em silêncio anti-abuso (RF20) → não responde.
3. Áudio → texto pela API de transcrição, fora de transação; a referência da mídia
   é apagada logo após o sucesso (o áudio só existiu em memória).
4. Entrega o lote ao `BatchHandler` (extração, decisão e resposta: M5).
5. Marca as mensagens como tratadas.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Final, Protocol

from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.adapters import llm_orcamento as orcamento
from app.adapters.telegram import TelegramGateway
from app.adapters.transcriber import Transcriber, TranscriptionError
from app.adapters.whatsapp import GatewayError, WhatsAppGateway
from app.core.audit import append_audit
from app.core.crypto import Keyring
from app.core.logging import bind_context, get_logger
from app.core.rls import tenant_session
from app.domain import test_drive as td
from app.domain.decision_ledger import DecisionRecord
from app.domain.messages import OPT_OUT_CONFIRMED, is_reset_command, is_resume, is_stop
from app.domain.render import RESET_CONFIRMED
from app.domain.simulation import is_simulated_phone
from app.models import Contact, Conversation, Message, Tenant
from app.models.enums import ConversationStatus, Direction, MessageKind
from app.workers.channel import ChannelMissingError, channel_for
from app.workers.channels import contact_channel_enabled
from app.workers.comercial import ComercialService, is_comercial
from app.workers.custos import CustosService
from app.workers.decision_ledger import DecisionLedgerWriter
from app.workers.inbound_media import InboundMediaReceiver
from app.workers.queue import WorkQueue, conversation_key
from app.workers.responder import RecipientUnavailableError, send_reply

log = get_logger(__name__)

Clock = Callable[[], datetime]
CLAIM_STALE_AFTER: Final = timedelta(minutes=20)
SUPERSEDED_RETRY_SECONDS: Final = 0.5
"""Reserva mais velha que isso é de um worker que caiu: pode ser retomada. Maior que o pior
turno (extração + duas frases com a IA local no limite de 300 s cada)."""


def utcnow() -> datetime:
    return datetime.now(UTC)


class SkipReason(StrEnum):
    NOTHING_PENDING = "nothing_pending"
    TENANT_PAUSED = "tenant_paused"
    TENANT_INACTIVE = "tenant_inactive"  # suspensa, arquivada ou em implantação (D117)
    MEMBER_COMMAND = "member_command"  # mensagem de corretor/gestor, não de hóspede
    OPTED_OUT = "opted_out"
    OPT_OUT_NOW = "opt_out_now"  # "PARAR": confirma uma vez e passa a não responder
    MUTED = "muted"
    SILENCED = "silenced"
    DUPLICATE = "duplicate"  # outro worker já reservou estas mensagens (reentrega da fila)
    CHANNEL_DISABLED = "channel_disabled"  # canal desligado no painel (D061): só registra
    SUPERSEDED = "superseded"  # mensagem nova chegou no meio: responde tudo junto (D062)
    RESET = "reset"  # /reset reiniciou a conversa (D065): nada mais sai neste lote
    COMERCIAL_INDISPONIVEL = "comercial_indisponivel"  # Tenant Zero sem o serviço montado (D130)


@dataclass(frozen=True)
class BatchMessage:
    id: uuid.UUID
    kind: MessageKind
    text: str | None
    transcription_failed: bool = False


@dataclass(frozen=True)
class InboundBatch:
    tenant_id: uuid.UUID
    conversation_id: uuid.UUID
    contact_id: uuid.UUID
    messages: tuple[BatchMessage, ...]

    @property
    def combined_text(self) -> str:
        return "\n".join(m.text for m in self.messages if m.text)


class MemberMessageHandler(Protocol):
    async def handle_member_message(
        self, tenant_id: uuid.UUID, conversation_id: uuid.UUID, phone_e164: str, text: str
    ) -> bool:
        """`True` se o remetente é corretor/gestor e a mensagem foi tratada como comando."""
        ...


class TurnSupersededError(Exception):
    """Chegou mensagem nova do hóspede enquanto a resposta era gerada (D062): esta resposta não
    sai; o lote volta para a fila e é respondido junto com a mensagem nova, uma vez só."""


class BatchHandler(Protocol):
    async def handle(self, batch: InboundBatch) -> DecisionRecord | None:
        """Pode levantar `TurnSupersededError` antes de enviar qualquer coisa. Devolve o registro
        do livro de decisões do turno (D123), quando sabe montá-lo."""
        ...


@dataclass
class RecordingHandler:
    """Handler de teste e de desenvolvimento: guarda os lotes recebidos."""

    batches: list[InboundBatch] = field(default_factory=list)

    async def handle(self, batch: InboundBatch) -> DecisionRecord | None:
        self.batches.append(batch)
        return None


@dataclass(frozen=True)
class ProcessOutcome:
    handled: bool
    skipped: SkipReason | None = None
    messages: int = 0


def _claimable(message: Message, now: datetime) -> bool:
    started = message.processing_started_at
    return started is None or started < now - CLAIM_STALE_AFTER


def _log_duplicate(count: int) -> None:
    log.warning("mensagem_duplicada_ignorada", duplicate_prevented=True, messages=count)


@dataclass
class _Pending:
    contact_id: uuid.UUID
    skip: SkipReason | None
    messages: list[Message]
    contact_phone: str | None = None
    held: int = 0  # mensagens pendentes já reservadas por outro worker (reentrega, D057)
    comercial: bool = False  # Tenant Zero (D130): outro motor, mesmo processador
    recebida_em: datetime | None = None  # última mensagem do cliente (janela de 24 h)


class ConversationProcessor:
    def __init__(
        self,
        *,
        sessions: async_sessionmaker[AsyncSession],
        queue: WorkQueue,
        gateway: WhatsAppGateway,
        transcriber: Transcriber,
        keyring: Keyring,
        handler: BatchHandler,
        members: MemberMessageHandler | None = None,
        clock: Clock = utcnow,
        telegram: TelegramGateway | None = None,
        admin_chat_ids: frozenset[str] = frozenset(),
        media: InboundMediaReceiver | None = None,
        ledger: DecisionLedgerWriter | None = None,
        comercial: ComercialService | None = None,
        custos: CustosService | None = None,
    ) -> None:
        self.members, self.telegram, self.media = members, telegram, media
        self.custos = custos
        """D135: `cost_events` e o disjuntor do teto mensal; `None` desliga os dois."""
        self.comercial = comercial
        """Atendimento comercial do Tenant Zero (D130); só age em `tenant_mode=comercial_saas`."""
        self.ledger = ledger
        """Livro de decisões (D123): `None` com `DECISION_LEDGER_ENABLED=false`."""
        self.admin_chat_ids = admin_chat_ids
        self.sessions, self.queue, self.gateway = sessions, queue, gateway
        self.transcriber, self.keyring, self.handler, self.clock = (
            transcriber,
            keyring,
            handler,
            clock,
        )

    async def process(self, tenant_id: uuid.UUID, conversation_id: uuid.UUID) -> ProcessOutcome:
        bind_context(tenant_id=str(tenant_id), conversation_id=str(conversation_id))
        try:
            pending = await self._load(tenant_id, conversation_id)
        except LookupError:
            # Apagada entre o agendamento e agora (exclusão do titular, simulador recomeçado):
            # não há a quem responder, e repetir o trabalho só o levaria à fila morta.
            log.info("conversa_apagada_antes_do_processamento")
            return ProcessOutcome(handled=False, skipped=SkipReason.NOTHING_PENDING)
        if not pending.messages and pending.held:
            _log_duplicate(pending.held)
            return ProcessOutcome(handled=False, skipped=SkipReason.DUPLICATE)
        if not pending.messages:
            return ProcessOutcome(handled=False, skipped=SkipReason.NOTHING_PENDING)
        pending.messages = await self._claim(tenant_id, pending.messages)
        if not pending.messages:
            return ProcessOutcome(handled=False, skipped=SkipReason.DUPLICATE)
        try:
            if self.media is not None:  # D102: antes de tudo, a imagem sai da Meta/Telegram
                download = pending.skip != SkipReason.TENANT_INACTIVE
                await self.media.receive(tenant_id, pending.messages, download=download)
            return await self._process_claimed(tenant_id, conversation_id, pending)
        except BaseException:
            # Falhou no meio (IA, banco): libera a reserva para a retomada da fila responder.
            await self._release(tenant_id, pending.messages)
            raise

    async def _process_claimed(
        self, tenant_id: uuid.UUID, conversation_id: uuid.UUID, pending: _Pending
    ) -> ProcessOutcome:
        # PARAR vem antes de tudo (vale também para corretor e gestor): depois dele, nada
        # automático sai para o número até o próprio titular escrever VOLTAR.
        if await self._opt_out(tenant_id, conversation_id, pending):
            return ProcessOutcome(handled=True, skipped=SkipReason.OPT_OUT_NOW)
        if pending.skip != SkipReason.OPTED_OUT and await self._member_command(
            tenant_id, conversation_id, pending
        ):
            return ProcessOutcome(handled=True, skipped=SkipReason.MEMBER_COMMAND)
        if await self._reset_gate(tenant_id, conversation_id, pending):
            return ProcessOutcome(handled=True, skipped=SkipReason.RESET)
        if pending.comercial:
            await self._comercial_gate(tenant_id, conversation_id, pending)
        if pending.skip is None and await self.queue.is_silenced(tenant_id, pending.contact_id):
            pending.skip = SkipReason.SILENCED
        if pending.skip is not None:
            await self._save(tenant_id, pending.messages, [], processed=True)
            log.info("lote_sem_resposta", reason=str(pending.skip), messages=len(pending.messages))
            return ProcessOutcome(
                handled=False, skipped=pending.skip, messages=len(pending.messages)
            )
        batch_messages = await self._transcribe(tenant_id, pending.messages)
        await self._save(tenant_id, pending.messages, batch_messages, processed=False)
        batch = InboundBatch(tenant_id, conversation_id, pending.contact_id, tuple(batch_messages))
        started = time.perf_counter()
        agora = self.clock()
        pausado = await self.custos.pausado(tenant_id, agora) if self.custos else False
        cota: dict[str, object] = {"acao": "sem_cota", "bloqueio": False}
        if self.custos is not None and not pausado:
            # PR B · btv-meter: escada aviso → desaceleração → bloqueio por cima do disjuntor.
            try:
                cota = await self.custos.avaliar_cota(tenant_id, agora, pedido_llm=1)
            except Exception as exc:  # pragma: no cover - cota nunca derruba o atendimento
                log.warning("cota_avaliacao_falhou", error_type=type(exc).__name__)
        try:
            with orcamento.turno(pausado or bool(cota.get("bloqueio"))):
                # D135: só o LLM pausa; o resto do turno segue.
                decision = await self._handle(batch, pending)
        except TurnSupersededError:
            # Nada saiu: libera as mensagens e reagenda; a próxima volta (já com a mensagem
            # nova) responde as duas de uma vez, sem duas listas seguidas no chat.
            await self._release(tenant_id, pending.messages)
            key = conversation_key(tenant_id, conversation_id)
            await self.queue.schedule(key, delay=SUPERSEDED_RETRY_SECONDS)
            log.info("turno_substituido", messages=len(batch_messages))
            return ProcessOutcome(
                handled=False, skipped=SkipReason.SUPERSEDED, messages=len(batch_messages)
            )
        # Só depois da resposta: se o handler falhar, o lote é retomado por outro worker.
        await self._save(tenant_id, pending.messages, [], processed=True)
        log.info("lote_processado", messages=len(batch_messages))
        # D123: só depois do commit do turno, em transação própria e sem derrubar nada.
        await self._record_decision(tenant_id, decision, started)
        return ProcessOutcome(handled=True, messages=len(batch_messages))

    async def _comercial_gate(
        self, tenant_id: uuid.UUID, conversation_id: uuid.UUID, pending: _Pending
    ) -> None:
        """D130: retomada automática pós-24 h, `last_inbound_at` e silêncio do Takeover, antes
        de qualquer resposta. Sem o serviço montado, o Tenant Zero não responde (nunca cai no
        motor da imobiliária)."""
        if self.comercial is None:
            log.error("comercial_sem_servico")
            if pending.skip is None:
                pending.skip = SkipReason.COMERCIAL_INDISPONIVEL
            return
        portao = await self.comercial.portao(tenant_id, conversation_id, pending.recebida_em)
        if pending.skip == SkipReason.MUTED and not portao.pausado:
            pending.skip = None
        elif pending.skip is None and portao.pausado:
            pending.skip = SkipReason.MUTED

    async def _handle(self, batch: InboundBatch, pending: _Pending) -> DecisionRecord | None:
        if pending.comercial and self.comercial is not None:
            return await self.comercial.handle(
                batch.tenant_id, batch.conversation_id, batch.combined_text,
                [str(m.id) for m in batch.messages],
            )  # fmt: skip
        return await self.handler.handle(batch)

    async def _record_decision(
        self, tenant_id: uuid.UUID, decision: DecisionRecord | None, started: float
    ) -> None:
        if decision is None:
            return
        record = decision.with_latency((time.perf_counter() - started) * 1000)
        try:
            if self.ledger is not None:
                await self.ledger.record(tenant_id, record)
            if self.custos is not None:  # D135: custo do turno, ligado pelo correlation_id
                await self.custos.registrar(tenant_id, record)
        except Exception as exc:  # os writers já são fail-open; esta guarda cobre o resto
            log.warning("decision_ledger_falhou", error_type=type(exc).__name__)

    async def _load(self, tenant_id: uuid.UUID, conversation_id: uuid.UUID) -> _Pending:
        now = self.clock()
        async with tenant_session(self.sessions, tenant_id) as session:
            tenant = await session.get(Tenant, tenant_id)
            conversation = await session.get(Conversation, conversation_id)
            if tenant is None or conversation is None:
                raise LookupError("conversa não encontrada")
            contact = await session.get(Contact, conversation.contact_id)
            channel_open = contact is None or (
                is_simulated_phone(contact.phone_e164)
                or await contact_channel_enabled(session, contact)
            )
            pending = list(
                await session.scalars(
                    select(Message)
                    .where(
                        Message.conversation_id == conversation_id,
                        Message.direction == Direction.INBOUND,
                        Message.processed_at.is_(None),
                    )
                    .order_by(Message.created_at)
                )
            )
        messages = [m for m in pending if _claimable(m, now)]
        skip: SkipReason | None = None
        if tenant.paused_at is not None:
            skip = SkipReason.TENANT_PAUSED
        elif not td.worker_answers(
            status=tenant.status, phone=contact.phone_e164 if contact else None
        ):
            skip = SkipReason.TENANT_INACTIVE
        elif contact is None or contact.opted_out_at is not None:
            skip = SkipReason.OPTED_OUT
        elif conversation.muted_until is not None and conversation.muted_until > now:
            skip = SkipReason.MUTED
        elif not channel_open:
            skip = SkipReason.CHANNEL_DISABLED
        phone = contact.phone_e164 if contact else None
        received = [m.external_timestamp or m.created_at for m in pending]
        return _Pending(
            conversation.contact_id, skip, messages, phone, len(pending) - len(messages),
            comercial=is_comercial(tenant), recebida_em=max(received, default=None),
        )  # fmt: skip

    async def _claim(self, tenant_id: uuid.UUID, messages: list[Message]) -> list[Message]:
        """Reserva atômica (D057): só quem marcar `processing_started_at` responde. Uma reentrega
        da fila enquanto a IA ainda pensa não acha nada a reservar e não responde de novo."""
        now = self.clock()
        async with tenant_session(self.sessions, tenant_id) as session:
            claimed = set(
                await session.scalars(
                    update(Message)
                    .where(
                        Message.id.in_([m.id for m in messages]),
                        Message.processed_at.is_(None),
                        or_(
                            Message.processing_started_at.is_(None),
                            Message.processing_started_at < now - CLAIM_STALE_AFTER,
                        ),
                    )
                    .values(processing_started_at=now)
                    .returning(Message.id)
                )
            )
        if len(claimed) < len(messages):
            _log_duplicate(len(messages) - len(claimed))
        return [m for m in messages if m.id in claimed]

    async def _release(self, tenant_id: uuid.UUID, messages: list[Message]) -> None:
        async with tenant_session(self.sessions, tenant_id) as session:
            await session.execute(
                update(Message)
                .where(Message.id.in_([m.id for m in messages]), Message.processed_at.is_(None))
                .values(processing_started_at=None)
            )

    async def _member_command(
        self, tenant_id: uuid.UUID, conversation_id: uuid.UUID, pending: _Pending
    ) -> bool:
        """Corretor/gestor escrevendo ao número da imobiliária (ex.: "1" para assumir)."""
        if self.members is None or pending.contact_phone is None:
            return False
        text = " ".join(m.body or "" for m in pending.messages).strip()
        handled = await self.members.handle_member_message(
            tenant_id, conversation_id, pending.contact_phone, text
        )
        if handled:
            await self._save(tenant_id, pending.messages, [], processed=True)
        return handled

    async def _opt_out(
        self, tenant_id: uuid.UUID, conversation_id: uuid.UUID, pending: _Pending
    ) -> bool:
        """RF21: "PARAR" desliga o atendimento automático; "VOLTAR" religa (vale mesmo pausado)."""
        text = " ".join(m.body or "" for m in pending.messages)
        opted_out = pending.skip == SkipReason.OPTED_OUT
        if opted_out and is_resume(text):
            await self._set_opt_out(tenant_id, pending.contact_id, None, "opt_in_again", "VOLTAR")
            pending.skip = None
            return False
        if opted_out or not is_stop(text):
            return False
        try:
            await send_reply(
                self.sessions, self.gateway, self.keyring,
                tenant_id=tenant_id, conversation_id=conversation_id, text=OPT_OUT_CONFIRMED,
                event_type="opt_out_confirmed", audit_payload={}, snapshot_hash=None,
                now=self.clock(), telegram=self.telegram,
            )  # fmt: skip
        except (GatewayError, ChannelMissingError, RecipientUnavailableError) as exc:
            log.warning("confirmacao_parar_falhou", error_type=type(exc).__name__)
        await self._set_opt_out(tenant_id, pending.contact_id, self.clock(), "opt_out", "PARAR")
        await self._save(tenant_id, pending.messages, [], processed=True)
        return True

    async def _set_opt_out(
        self,
        tenant_id: uuid.UUID,
        contact_id: uuid.UUID,
        at: datetime | None,
        event: str,
        command: str,
    ) -> None:
        async with tenant_session(self.sessions, tenant_id) as session:
            await session.execute(
                update(Contact).where(Contact.id == contact_id).values(opted_out_at=at)
            )
            await append_audit(
                session, tenant_id=tenant_id, event_type=event,
                payload={
                    "contact_id": str(contact_id),
                    "command": command,
                    "at": self.clock().isoformat(),
                },
            )  # fmt: skip
        log.info(event)

    async def _reset_gate(
        self, tenant_id: uuid.UUID, conversation_id: uuid.UUID, pending: _Pending
    ) -> bool:
        """D065: `/reset` fecha a conversa para recomeçar do zero (demos e testes presenciais).
        Autorizado só pelo chat id de Telegram listado em TELEGRAM_ADMIN_CHAT_IDS; fora disso é
        ignorado sem resposta nenhuma (o comando não se revela)."""
        if not await self._admin_chat(tenant_id, pending.contact_id):
            return False
        if not any(is_reset_command(m.body) for m in pending.messages):
            return False
        await self._restart_conversation(tenant_id, conversation_id)
        try:
            await send_reply(
                self.sessions, self.gateway, self.keyring,
                tenant_id=tenant_id, conversation_id=conversation_id, text=RESET_CONFIRMED,
                event_type="reset_confirmed", audit_payload={"source": "telegram_reset"},
                snapshot_hash=None, now=self.clock(), telegram=self.telegram,
            )  # fmt: skip
        except (GatewayError, ChannelMissingError, RecipientUnavailableError) as exc:
            log.warning("confirmacao_reset_falhou", error_type=type(exc).__name__)
        await self._save(tenant_id, pending.messages, [], processed=True)
        log.info("conversa_reiniciada")
        return True

    async def _admin_chat(self, tenant_id: uuid.UUID, contact_id: uuid.UUID) -> bool:
        """True quando a conversa é de Telegram e o `chat_id` está na lista autorizada."""
        if not self.admin_chat_ids:
            return False
        async with tenant_session(self.sessions, tenant_id) as session:
            contact = await session.get(Contact, contact_id)
        return (
            contact is not None
            and contact.channel == "telegram"
            and contact.external_user_id is not None
            and contact.external_user_id in self.admin_chat_ids
        )

    async def _restart_conversation(self, tenant_id: uuid.UUID, conversation_id: uuid.UUID) -> None:
        """Fecha a conversa ativa; a próxima mensagem abre uma nova, com estado limpo e aviso de
        privacidade reenviado (RF02), como um atendimento realmente novo (D065)."""
        async with tenant_session(self.sessions, tenant_id) as session:
            await session.execute(
                update(Conversation)
                .where(Conversation.id == conversation_id)
                .values(status=ConversationStatus.CLOSED)
            )
            await append_audit(
                session, tenant_id=tenant_id, conversation_id=conversation_id,
                event_type="reset_command",
                payload={"command": "/reset", "via": "telegram", "at": self.clock().isoformat()},
            )  # fmt: skip

    async def _transcribe(
        self, tenant_id: uuid.UUID, messages: list[Message]
    ) -> list[BatchMessage]:
        result: list[BatchMessage] = []
        for message in messages:
            if message.kind != MessageKind.AUDIO or message.transcript or not message.media_ref:
                text = message.transcript if message.kind == MessageKind.AUDIO else message.body
                result.append(BatchMessage(message.id, MessageKind(message.kind), text))
                continue
            transcript = await self._transcribe_one(tenant_id, message.media_ref)
            result.append(
                BatchMessage(
                    message.id,
                    MessageKind.AUDIO,
                    transcript,
                    transcription_failed=transcript is None,
                )
            )
        return result

    async def _transcribe_one(self, tenant_id: uuid.UUID, media_id: str) -> str | None:
        try:
            async with tenant_session(self.sessions, tenant_id) as session:
                channel = await channel_for(session, tenant_id, self.keyring)
            media = await self.gateway.fetch_media(channel, media_id)
            return await self.transcriber.transcribe(media.content, media.mime_type)
        except (ChannelMissingError, GatewayError, TranscriptionError) as exc:
            log.warning("transcricao_falhou", error_type=type(exc).__name__)
            return None

    async def _save(
        self,
        tenant_id: uuid.UUID,
        messages: list[Message],
        batch: list[BatchMessage],
        *,
        processed: bool,
    ) -> None:
        """Grava transcrições (e apaga a referência da mídia) e, se pedido, marca como tratadas."""
        now = self.clock()
        transcripts = {m.id: m.text for m in batch if m.kind == MessageKind.AUDIO and m.text}
        async with tenant_session(self.sessions, tenant_id) as session:
            for message in messages:
                values: dict[str, object] = {"processed_at": now} if processed else {}
                if message.id in transcripts:
                    values.update(transcript=transcripts[message.id], media_ref=None)
                if not values:
                    continue
                await session.execute(
                    update(Message).where(Message.id == message.id).values(**values)
                )
