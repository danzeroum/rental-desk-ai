"""Direitos do titular por telefone (RF21): consultar, exportar e apagar.

Apagar remove o contato e, em cascata, conversas, mensagens (com textos,
transcrições e referências de anexo), extrações, buscas e passagens; o telefone
também sai do texto das confirmações enviadas a corretores. O `audit_log` fica
(imutável, prazo legal) porque não guarda telefone, nome nem texto do hóspede —
só ids internos que deixam de apontar para alguém. Logs técnicos não têm dado
pessoal (mascarados) e somem em 30 dias.

Cada exclusão vai também para o livro de eliminações (`app/core/erasure_ledger.py`), fora do
banco: depois de restaurar um backup, `replay_erasures` apaga de novo quem reapareceu.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import ColumnElement, and_, delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.adapters.media_storage import MediaStorage
from app.core.audit import append_audit
from app.core.erasure_ledger import Erasure, ErasureLedger
from app.core.logging import get_logger
from app.core.rls import tenant_session
from app.domain import webchat
from app.models import (
    AuditLog,
    CheckoutOrder,
    Contact,
    Conversation,
    Handoff,
    Intent,
    Message,
    Proposal,
)
from app.models.enums import HandoffStatus
from app.workers.channels import TELEGRAM, TELEGRAM_SUBJECT_PREFIX, WEB
from app.workers.media_purge import delete_files, media_keys

log = get_logger(__name__)
ERASED_MARK = "[apagado a pedido]"


@dataclass(frozen=True)
class SubjectSummary:
    contact_id: uuid.UUID
    conversations: int
    messages: int
    open_handoffs: int
    first_at: datetime | None
    last_at: datetime | None
    opted_out: bool


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _subject(identifier: str) -> ColumnElement[bool]:
    """Telefone E.164 (WhatsApp), `telegram:<chat id>` (D061) ou `site:<código>` (D082)."""
    if identifier.startswith(webchat.SUBJECT_PREFIX):
        code = identifier.removeprefix(webchat.SUBJECT_PREFIX)
        return and_(Contact.channel == WEB, Contact.external_user_id.startswith(code))
    if identifier.startswith(TELEGRAM_SUBJECT_PREFIX):
        chat = identifier.removeprefix(TELEGRAM_SUBJECT_PREFIX)
        return and_(Contact.channel == TELEGRAM, Contact.external_user_id == chat)
    # D083: o cliente do site/Telegram é achado também pelo número de retorno que deixou.
    by_callback = (
        select(Conversation.contact_id)
        .join(Handoff, Handoff.conversation_id == Conversation.id)
        .where(Handoff.callback_phone == identifier)
    )
    return or_(Contact.phone_e164 == identifier, Contact.id.in_(by_callback))


async def find(session: AsyncSession, phone_e164: str) -> SubjectSummary | None:
    contact = await session.scalar(select(Contact).where(_subject(phone_e164)))
    if contact is None:
        return None
    conversations = select(Conversation.id).where(Conversation.contact_id == contact.id)
    messages, first_at, last_at = (
        await session.execute(
            select(func.count(), func.min(Message.created_at), func.max(Message.created_at)).where(
                Message.conversation_id.in_(conversations)
            )
        )
    ).one()
    return SubjectSummary(
        contact_id=contact.id,
        conversations=int(
            await session.scalar(select(func.count()).select_from(conversations.subquery())) or 0
        ),
        messages=int(messages or 0),
        open_handoffs=int(
            await session.scalar(
                select(func.count())
                .select_from(Handoff)
                .where(
                    Handoff.conversation_id.in_(conversations),
                    Handoff.status != HandoffStatus.CLOSED,
                )
            )
            or 0
        ),
        first_at=first_at,
        last_at=last_at,
        opted_out=contact.opted_out_at is not None,
    )


async def export(session: AsyncSession, phone_e164: str) -> dict[str, Any] | None:
    """Tudo o que existe sobre o número, em JSON legível (portabilidade, LGPD art. 18)."""
    contact = await session.scalar(select(Contact).where(_subject(phone_e164)))
    if contact is None:
        return None
    conversations = list(
        (
            await session.execute(
                select(Conversation)
                .where(Conversation.contact_id == contact.id)
                .order_by(Conversation.created_at)
            )
        ).scalars()
    )
    result: dict[str, Any] = {
        "telefone": contact.phone_e164,
        "canal": contact.channel,
        "telegram_chat_id": contact.external_user_id if contact.channel == TELEGRAM else None,
        "codigo_chat_do_site": webchat.subject_code(contact.external_user_id)
        if contact.channel == WEB and contact.external_user_id
        else None,
        "nome_do_perfil": contact.profile_name,
        "primeiro_contato": _iso(contact.created_at),
        "sem_mensagens_automaticas_desde": _iso(contact.opted_out_at),
        "conversas": [],
    }
    for conversation in conversations:
        messages = (
            await session.execute(
                select(Message)
                .where(Message.conversation_id == conversation.id)
                .order_by(Message.created_at)
            )
        ).scalars()
        handoffs = (
            await session.execute(select(Handoff).where(Handoff.conversation_id == conversation.id))
        ).scalars()
        intents = (
            await session.execute(select(Intent).where(Intent.conversation_id == conversation.id))
        ).scalars()
        proposals = (
            await session.execute(
                select(Proposal).where(Proposal.conversation_id == conversation.id)
            )
        ).scalars()
        cobrancas = (
            await session.execute(
                select(CheckoutOrder).where(CheckoutOrder.conversation_id == conversation.id)
            )
        ).scalars()
        events = (
            await session.execute(
                select(AuditLog.event_type, AuditLog.created_at)
                .where(AuditLog.conversation_id == conversation.id)
                .order_by(AuditLog.seq)
            )
        ).all()
        result["conversas"].append(
            {
                "inicio": _iso(conversation.created_at),
                "pedido_entendido": conversation.state_json.get("slots"),
                "mensagens": [
                    {
                        "quando": _iso(m.created_at),
                        "de": "você" if m.direction == "in" else "imobiliária",
                        "tipo": m.kind,
                        "texto": m.body,
                        "transcricao_do_audio": m.transcript,
                    }
                    for m in messages
                ],
                "passagens_ao_corretor": [
                    {
                        "quando": _iso(h.created_at),
                        "motivo": h.reason,
                        "resumo": h.summary,
                        "situacao": h.status,
                        "contato_de_retorno": h.callback_phone,
                    }
                    for h in handoffs
                ],
                "propostas_registradas": [
                    {
                        "quando": _iso(p.created_at),
                        "imovel": p.property_ref,
                        "tipo": p.kind,
                        "valor_centavos": p.amount_cents,
                        "condicoes": p.conditions,
                        "trecho": p.excerpt,
                        "situacao": p.status,
                        "qualificacao": p.qualification,
                    }
                    for p in proposals
                ],
                "cobrancas_de_assinatura": [
                    {
                        "quando": _iso(c.created_at),
                        "plano": c.plano_tier,
                        "valor_centavos": c.valor_centavos,
                        "email": c.email,
                        "cnpj": c.cnpj,
                        "situacao": c.status,
                    }
                    for c in cobrancas
                ],
                "extracoes_do_pedido": [i.payload for i in intents],
                "registro_de_auditoria": [
                    {"evento": e.event_type, "quando": _iso(e.created_at)} for e in events
                ],
            }
        )
    return result


async def erase(
    session: AsyncSession, *, tenant_id: uuid.UUID, phone_e164: str, user_id: uuid.UUID,
    ledger: ErasureLedger, now: datetime, storage: MediaStorage | None = None,
) -> SubjectSummary | None:  # fmt: skip
    """Apaga o titular. Grava antes no livro de eliminações (fora do banco), para a exclusão
    valer também depois de restaurar um backup antigo. As imagens das conversas dele (D101)
    saem do disco também (o registro some em cascata com o contato)."""
    summary = await find(session, phone_e164)
    if summary is None:
        return None
    await ledger.append(Erasure(now, tenant_id, summary.contact_id))
    channel_prefixes = (TELEGRAM_SUBJECT_PREFIX, webchat.SUBJECT_PREFIX)
    phone = None if phone_e164.startswith(channel_prefixes) else phone_e164
    keys = await media_keys(session, Conversation.contact_id == summary.contact_id)
    scrubbed = await _erase_contact(session, summary.contact_id, phone)
    images = await delete_files(storage, tenant_id, keys)
    await append_audit(
        session, tenant_id=tenant_id, event_type="subject_erased",
        payload={
            "contact_id": str(summary.contact_id), "by": str(user_id),
            "conversations": summary.conversations, "messages": summary.messages,
            "mentions_scrubbed": scrubbed, "images": images,
        },
    )  # fmt: skip
    log.info("titular_apagado", conversations=summary.conversations)
    return summary


async def _erase_contact(session: AsyncSession, contact_id: uuid.UUID, phone: str | None) -> int:
    """Contato e tudo dele em cascata; o telefone sai também do texto de outras mensagens."""
    await session.execute(  # D130: a cobrança fica sem conversa (SET NULL); o e-mail sai antes
        update(CheckoutOrder)
        .where(
            CheckoutOrder.conversation_id.in_(
                select(Conversation.id).where(Conversation.contact_id == contact_id)
            )
        )
        .values(email=None)
    )
    await session.execute(delete(Contact).where(Contact.id == contact_id))
    if not phone:
        return 0
    scrubbed = await session.execute(
        update(Message)
        .where(Message.body.contains(phone))
        .values(body=func.replace(Message.body, phone, ERASED_MARK))
    )
    return int(scrubbed.rowcount)  # type: ignore[attr-defined]


async def replay_erasures(app: async_sessionmaker[AsyncSession], ledger: ErasureLedger) -> int:
    """Depois de restaurar um backup: apaga de novo quem está no livro e reapareceu."""
    by_tenant: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    for entry in ledger.read():
        by_tenant[entry.tenant_id].add(entry.contact_id)
    total = 0
    for tenant_id, contact_ids in by_tenant.items():
        async with tenant_session(app, tenant_id) as session:
            back = list(await session.scalars(select(Contact).where(Contact.id.in_(contact_ids))))
            for contact in back:
                await _erase_contact(session, contact.id, contact.phone_e164)
            if back:
                await append_audit(
                    session, tenant_id=tenant_id, event_type="subject_erasure_replayed",
                    payload={"contacts": len(back)},
                )  # fmt: skip
        total += len(back)
    log.info("eliminacoes_reaplicadas", contatos=total, no_livro=sum(map(len, by_tenant.values())))
    return total
