"""Chat embutido na Ficha Web (D139): o serviço único entre a rota e o pipeline.

- `alvo()` resolve slug + código → imobiliária e imóvel **só** com o modo `galeria_chat`, a
  imobiliária em serviço e o imóvel no catálogo ativo aprovado; o resto é `None` (404 igual).
- `enviar()` é o **ponto único** do texto digitado: passa por `ficha_chat.entrada()` e entra no
  mesmo pipeline do WhatsApp com o canal `web` (`ingest_channel_message`: idempotência, debounce,
  RF20, cota D066 e, no worker, `cost_events`).
- BTV Guard (adendo à D138): `aplicar_guardrails_entrada` roda **uma vez por turno**, no motor,
  com `channel="web"`, o `trace_id` do turno (o `correlation_id` do `decision_ledger` e da
  auditoria) e `session_age_turns` = mensagens que a sessão já mandou. `enviar()` não chama a
  guarda de novo: seriam duas passadas por turno e, aqui, o turno ainda não tem `trace_id`.
  Em `guard_fail` a guarda devolve o texto original e o chat, a galeria e o CTA seguem.
  O log `ficha_chat_turno` não leva texto do visitante (zero-PII).
- O visitante é um contato `web` com `external_user_id` = `fw-` + hash da sessão, no canal `web`
  da imobiliária (criado desligado se não existir: o chat do site continua como estava).
- Chips respondem do cadastro, sem LLM, com `audit_log` e o evento `faq_chip_clicked`.
- No Redis, por sessão e com TTL de 24 h: o contexto zero-PII e o contador de turnos.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.adapters.whatsapp_webhook import InboundMessage
from app.core.audit import append_audit
from app.core.logging import get_logger
from app.core.rls import tenant_session
from app.domain import ficha_chat, ficha_chips, session_ref
from app.domain import ficha_web as ficha_dominio
from app.domain.catalog import PropertyData
from app.domain.lifecycle import OUT_OF_SERVICE
from app.models import Contact, Conversation, Message, Tenant, TenantChannel
from app.models.enums import Direction, MessageKind
from app.workers.channels import WEB
from app.workers.custos import CustosService
from app.workers.ingest import ChannelContact, ingest_channel_message
from app.workers.queue import WorkQueue
from app.workers.sharing import active_property, storefront, tenant_by_slug

log = get_logger(__name__)

CTX_KEY: Final = "rd:ficha_chat:ctx:{sid}"
TURNOS_KEY: Final = "rd:ficha_chat:turnos:{sid}"
TTL_SEGUNDOS: Final = int(session_ref.TTL.total_seconds())
PAGINA: Final = 50


@dataclass(frozen=True)
class Alvo:
    """A ficha com chat ligado: imobiliária, imóvel aprovado e o WhatsApp do atendimento."""

    tenant_id: uuid.UUID
    slug: str
    code: str
    prop: PropertyData
    whatsapp: str | None
    pausada: bool


@dataclass(frozen=True)
class Item:
    id: str
    de: str
    texto: str
    em: str


async def alvo(sessions: async_sessionmaker[AsyncSession], slug: str, code: str) -> Alvo | None:
    tenant_id = await tenant_by_slug(sessions, slug)
    if tenant_id is None:
        return None
    async with tenant_session(sessions, tenant_id) as session:
        tenant = await session.scalar(select(Tenant).where(Tenant.id == tenant_id))
        if tenant is None or tenant.status in OUT_OF_SERVICE:
            return None
        if not ficha_chat.chat_ligado(ficha_dominio.parse(tenant.ficha_web)):
            return None
        prop = await active_property(session, tenant, code)
        if prop is None:
            return None
        store = await storefront(session, tenant)
    return Alvo(tenant_id, store.slug, code, prop, store.whatsapp, tenant.paused_at is not None)


async def _canal_web(session: AsyncSession, tenant_id: uuid.UUID) -> uuid.UUID:
    """Id do canal `web` da imobiliária; nasce **desligado** e sem chave se não existir."""
    await session.execute(
        insert(TenantChannel)
        .values(tenant_id=tenant_id, channel=WEB, enabled=False, config_json={})
        .on_conflict_do_nothing(index_elements=["tenant_id", "channel"])
    )
    channel_id: uuid.UUID | None = await session.scalar(
        select(TenantChannel.id).where(TenantChannel.channel == WEB)
    )
    if channel_id is None:  # pragma: no cover - acabou de ser garantido nesta transação
        raise RuntimeError("canal web não encontrado após inserção")
    return channel_id


@dataclass
class FichaChatService:
    sessions: async_sessionmaker[AsyncSession]
    redis: Redis
    queue: WorkQueue
    custos: CustosService

    # --- sessão -------------------------------------------------------------------------

    async def contexto(self, sid: str, code: str) -> session_ref.ContextoSessao:
        return session_ref.ler_contexto(await self.redis.get(CTX_KEY.format(sid=sid)), code)

    async def _gravar(self, sid: str, contexto: session_ref.ContextoSessao) -> None:
        await self.redis.set(CTX_KEY.format(sid=sid), contexto.model_dump_json(), ex=TTL_SEGUNDOS)

    async def abrir(self, sid: str, code: str) -> None:
        await self._gravar(sid, session_ref.ContextoSessao(ref_imovel=code))

    async def turnos(self, sid: str) -> int:
        raw = await self.redis.get(TURNOS_KEY.format(sid=sid))
        return int(raw or 0)

    async def estado(self, a: Alvo, sid: str, agora: datetime) -> ficha_chat.EstadoChat:
        pausado = a.pausada or await self.custos.pausado(a.tenant_id, agora)
        return ficha_chat.estado(turnos_usados=await self.turnos(sid), llm_pausado=pausado)

    # --- entrada única ------------------------------------------------------------------

    async def enviar(
        self, a: Alvo, sid: str, texto_bruto: str, client_id: str, agora: datetime
    ) -> ficha_chat.EstadoChat | None:
        """Texto do visitante → pipeline (`web`). `ATIVO` = aceito; `LIMITE`/`PAUSADO` = recusado
        com o motivo; `None` se o texto ficou vazio após a limpeza."""
        texto = ficha_chat.entrada(texto_bruto)
        if not texto:
            return None
        atual = await self.estado(a, sid, agora)
        if atual is not ficha_chat.EstadoChat.ATIVO:
            return atual
        chave = TURNOS_KEY.format(sid=sid)
        usados = int(await self.redis.incr(chave))
        if usados == 1:
            await self.redis.expire(chave, TTL_SEGUNDOS)
        if usados > ficha_chat.TETO_TURNOS:
            return ficha_chat.EstadoChat.LIMITE
        visitante = session_ref.visitante(sid)
        async with tenant_session(self.sessions, a.tenant_id) as session:
            channel_id = await _canal_web(session, a.tenant_id)
        mensagem = InboundMessage(
            phone_number_id=WEB, wa_id="", kind=MessageKind.TEXT, timestamp=agora, text=texto,
            external_id=f"fw:{channel_id}:{visitante[3:19]}:{client_id}",
        )  # fmt: skip
        await ingest_channel_message(
            mensagem, ChannelContact(WEB, channel_id, visitante), tenant_id=a.tenant_id,
            sessions=self.sessions, queue=self.queue, now=agora,
        )  # fmt: skip
        await self._focar(a, visitante)
        log.info("ficha_chat_turno", tenant_id=str(a.tenant_id), ref=a.code, turno=usados)
        return ficha_chat.EstadoChat.ATIVO

    async def _focar(self, a: Alvo, visitante: str) -> None:
        """O imóvel da ficha vira o foco da conversa (o "esse aí" do visitante), sem tocar no
        texto dele. Só quando a conversa ainda não tem foco."""
        async with tenant_session(self.sessions, a.tenant_id) as session:
            conversa = await _conversa(session, visitante, para_atualizar=True)
            if conversa is None:
                return
            estado: dict[str, Any] = dict(conversa.state_json or {})
            if estado.get("active_listing_code"):
                return
            vistos = [c for c in estado.get("presented_listings") or [] if c != a.code]
            estado.update(active_listing_code=a.code, presented_listings=[a.code, *vistos][:6])
            conversa.state_json = estado

    # --- chips (sem LLM) ----------------------------------------------------------------

    async def chip(self, a: Alvo, sid: str, topico: ficha_chips.Topico) -> str | None:
        texto = ficha_chips.resposta(a.prop, topico)
        if texto is None:
            return None
        await self._gravar(sid, (await self.contexto(sid, a.code)).com_topico(topico))
        async with tenant_session(self.sessions, a.tenant_id) as session:
            await append_audit(
                session, tenant_id=a.tenant_id, event_type="ficha_chip_answered",
                payload={"ref": a.code, "topico": topico.value,
                         "rule_version": ficha_chips.RULE_VERSION},
            )  # fmt: skip
        return texto

    # --- leitura ------------------------------------------------------------------------

    async def mensagens(
        self, a: Alvo, sid: str, depois: datetime | None
    ) -> tuple[list[Item], bool]:
        visitante = session_ref.visitante(sid)
        async with tenant_session(self.sessions, a.tenant_id) as session:
            conversa = await _conversa(session, visitante)
            if conversa is None:
                return [], False
            query = (
                select(Message)
                .where(
                    Message.conversation_id == conversa.id,
                    Message.body.is_not(None),
                    (Message.delivery_status.is_(None)) | (Message.delivery_status != "failed"),
                )
                .order_by(Message.created_at)
                .limit(PAGINA)
            )
            if depois is not None:
                query = query.where(Message.created_at > depois)
            linhas = list((await session.scalars(query)).all())
            aguardando = await session.scalar(
                select(Message.id)
                .where(
                    Message.conversation_id == conversa.id,
                    Message.direction == Direction.INBOUND,
                    Message.processed_at.is_(None),
                )
                .limit(1)
            )
        itens = [
            Item(str(m.id), "voce" if m.direction == Direction.INBOUND else "imobiliaria",
                 m.body or "", m.created_at.isoformat())
            for m in linhas
        ]  # fmt: skip
        return itens, aguardando is not None


async def _conversa(
    session: AsyncSession, visitante: str, *, para_atualizar: bool = False
) -> Conversation | None:
    """Conversa mais recente do visitante da ficha (RLS já restringe à imobiliária)."""
    query = (
        select(Conversation)
        .join(Contact, Contact.id == Conversation.contact_id)
        .where(Contact.channel == WEB, Contact.external_user_id == visitante)
        .order_by(Conversation.created_at.desc())
        .limit(1)
    )
    if para_atualizar:
        query = query.with_for_update(of=Conversation)
    conversa: Conversation | None = await session.scalar(query)
    return conversa
