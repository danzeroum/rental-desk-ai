"""Atendimento comercial do Tenant Zero com banco (P-10B, D130).

Só age em tenant com `tenant_mode = comercial_saas`; os demais seguem o caminho da imobiliária
sem nenhuma mudança. Peças:

- `ComercialService.portao`: antes de responder, em uma transação com a conversa travada:
  1. **retomada automática**: se a janela de 24 h *anterior* já tinha fechado
     (`last_inbound_at + 24 h < agora`) e ainda havia pausa (`muted_until > agora`), a pausa
     sai e o livro recebe `COMERCIAL_RETOMADA_AUTO` (nunca dentro de uma janela aberta);
  2. grava `last_inbound_at` da mensagem nova;
  3. Takeover ativo → silêncio absoluto do bot e `COMERCIAL_TAKEOVER_HUMANO` no livro.
- `ComercialService.handle`: o motor puro (`app/domain/comercial/motor.py`), o envio (com
  `audit_log`), a ficha do interessado, o Takeover pedido pelo interessado e o aviso amortecido
  (`DMN-03`): em horário comercial o e-mail aos gestores sai na hora; fora dele fica pendente
  e sai na abertura do expediente (`enviar_avisos_pendentes`, no scheduler).
- `PainelComercial`: caixa de Interessados (lista, ficha, assumir/devolver, resposta humana só
  com a janela de 24 h aberta, origem e status).

Nada de dado pessoal no livro de decisões nem nos logs; o aviso por e-mail leva só o link.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Any, Final

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.adapters.mailer import Mailer, MailError
from app.adapters.telegram import TelegramGateway
from app.adapters.whatsapp import GatewayError, WhatsAppGateway
from app.core.audit import append_audit
from app.core.crypto import Keyring
from app.core.logging import get_logger
from app.core.masking import mask_pii
from app.core.rls import tenant_session
from app.domain.app_rules import NOT_ACTIVE, WHATSAPP_WINDOW, text_problem, whatsapp_window
from app.domain.comercial.catalogo import CATALOGO_PATH, Catalogo, parse_catalogo
from app.domain.comercial.funil import (
    FILTROS,
    PERIODO_DIAS,
    FichaResumo,
    Funil,
    Janela,
    funil,
    janela,
    ordenar,
    urgente,
)
from app.domain.comercial.livro import registro_comercial
from app.domain.comercial.motor import (
    Contexto,
    Evento,
    Ficha,
    Resposta,
    cobranca_indisponivel,
    com_link,
    responder,
    texto_pago,
)
from app.domain.comercial.regras_dmn import Regra, em_horario_comercial
from app.domain.comercial.triagem import Campo, Dados, Dor, Perfil, Porte
from app.domain.decision_ledger import DecisionRecord
from app.domain.lifecycle import OUT_OF_SERVICE
from app.domain.simulation import is_simulated_phone
from app.models import AppUser, Contact, Conversation, Message, Tenant, TenantMember
from app.models.comercial import (
    ORIGENS,
    CheckoutOrder,
    ComercialInteressado,
    InteressadoStatus,
    TenantMode,
)
from app.models.enums import ConversationStatus, Direction, MemberRole, MessageOrigin, TenantStatus
from app.workers import checkout
from app.workers.channel import ChannelMissingError
from app.workers.channels import guest_label
from app.workers.decision_ledger import DecisionLedgerWriter
from app.workers.responder import (
    Author,
    RecipientUnavailableError,
    deliver_reply,
    send_reply,
)

log = get_logger(__name__)

Clock = Callable[[], datetime]
PAUSA: Final = timedelta(hours=24)
ASSUNTO_AVISO: Final = "Assistente Certo: interessado aguardando no painel"
CORPO_AVISO: Final = (
    "Há um interessado aguardando retorno humano no atendimento comercial.\n"
    "Abra a ficha no painel (o link exige login): {link}\n"
)
MENSAGENS_NA_FICHA: Final = 30
AVISOS_EVERY_SECONDS: Final = 300
"""Volta do scheduler para os avisos pendentes: na abertura do expediente saem em até 5 min."""


def _utcnow() -> datetime:
    return datetime.now(UTC)


@lru_cache(maxsize=1)
def carregar_catalogo() -> Catalogo:
    """O catálogo versionado do repositório. Inválido → erro na subida do processo, não no
    meio de uma conversa."""
    return parse_catalogo(CATALOGO_PATH.read_text(encoding="utf-8"))


def is_comercial(tenant: Tenant | None) -> bool:
    return tenant is not None and tenant.tenant_mode == TenantMode.COMERCIAL_SAAS


@dataclass(frozen=True)
class Portao:
    pausado: bool
    retomado: bool


def _ficha_dominio(
    row: ComercialInteressado | None, pedido: CheckoutOrder | None, *, primeira: bool
) -> Ficha:
    if row is None:
        return Ficha(primeira_mensagem=primeira)
    feitas = frozenset(Campo(c) for c in row.triagem_perguntas if c in Campo._value2member_map_)
    ultima = row.triagem_ultima_pergunta
    return Ficha(
        dados=Dados(
            cidade_regiao=row.cidade_regiao,
            porte_carteira=Porte(row.porte_carteira) if row.porte_carteira else None,
            perfil_operacao=Perfil(row.perfil_operacao),
            dor_principal=Dor(row.dor_principal) if row.dor_principal else None,
        ),
        perguntas_feitas=feitas,
        ultima_pergunta=Campo(ultima) if ultima and ultima in Campo._value2member_map_ else None,
        primeira_mensagem=primeira,
        fechamento=checkout.estado(row, pedido),
    )


def _aplicar(row: ComercialInteressado, resposta: Resposta, now: datetime) -> None:
    """O que a volta mudou na ficha (o que já se sabia não é apagado)."""
    dados = resposta.dados
    if dados.cidade_regiao and not row.cidade_regiao:
        row.cidade_regiao = mask_pii(dados.cidade_regiao)[:80]
    if dados.porte_carteira and not row.porte_carteira:
        row.porte_carteira = dados.porte_carteira.value
    if row.perfil_operacao == Perfil.INDEFINIDO.value:
        row.perfil_operacao = dados.perfil_operacao.value
    if dados.dor_principal and not row.dor_principal:
        row.dor_principal = dados.dor_principal.value
    if resposta.pergunta is not None:
        row.triagem_perguntas = [*row.triagem_perguntas, resposta.pergunta.value]
    row.triagem_ultima_pergunta = resposta.pergunta.value if resposta.pergunta else None
    if resposta.test_drive:
        row.test_drive_solicitado = True
    if resposta.contraproposta:
        row.contraproposta_detectada = True
        row.contraproposta_trecho = mask_pii(resposta.contraproposta)[:160]
    row.ultima_mensagem_em = now


def _audit_payload(resposta: Resposta, catalogo: Catalogo, ids: list[str]) -> dict[str, Any]:
    """Só categorias e ids internos (a trilha cifra o texto à parte)."""
    return {
        "modo": TenantMode.COMERCIAL_SAAS.value,
        "evento": resposta.evento.value,
        "regra": resposta.regra.value,
        "catalogo_versao": catalogo.versao,
        "fora_horario": resposta.fora_horario,
        "trava": [m.value for m in resposta.trava],
        "inbound_message_ids": ids,
    }


class ComercialService:
    def __init__(
        self, *, sessions: async_sessionmaker[AsyncSession], gateway: WhatsAppGateway,
        keyring: Keyring, mailer: Mailer, public_base_url: str, vitrine_url: str = "",
        ledger: DecisionLedgerWriter | None = None, telegram: TelegramGateway | None = None,
        clock: Clock = _utcnow, catalogo: Callable[[], Catalogo] = carregar_catalogo,
        checkout_service: checkout.CheckoutService | None = None,
    ) -> None:  # fmt: skip
        self.checkout = checkout_service or checkout.CheckoutService(
            sessions=sessions, gateway=None, validade=timedelta(hours=72)
        )
        self.sessions, self.gateway, self.keyring = sessions, gateway, keyring
        self.mailer, self.ledger, self.telegram, self.clock = mailer, ledger, telegram, clock
        self.public_base_url = public_base_url.rstrip("/")
        self.vitrine_url = vitrine_url.strip() or None
        self.catalogo = catalogo

    # --- Portão: retomada, janela e Takeover ---------------------------------------------------

    async def portao(
        self, tenant_id: uuid.UUID, conversation_id: uuid.UUID, recebida_em: datetime | None
    ) -> Portao:
        now = self.clock()
        retomado = False
        async with tenant_session(self.sessions, tenant_id) as session:
            conv = await session.get(Conversation, conversation_id, with_for_update=True)
            if conv is None:
                return Portao(pausado=False, retomado=False)
            anterior = conv.last_inbound_at
            pausa_viva = conv.muted_until is not None and conv.muted_until > now
            if pausa_viva and anterior is not None and anterior + WHATSAPP_WINDOW < now:
                conv.muted_until, conv.paused_by_user_id = now, None
                conv.status = ConversationStatus.ASSISTANT
                await append_audit(
                    session, tenant_id=tenant_id, conversation_id=conversation_id,
                    event_type="comercial_retomada_auto", payload={"motivo": "janela_24h_fechada"},
                )  # fmt: skip
                retomado = True
            if recebida_em is not None and (anterior is None or recebida_em > anterior):
                conv.last_inbound_at = recebida_em
            pausado = conv.muted_until is not None and conv.muted_until > now
            if pausado:
                await session.execute(
                    update(ComercialInteressado)
                    .where(ComercialInteressado.conversation_id == conversation_id)
                    .values(ultima_mensagem_em=now)
                )
        fora = not em_horario_comercial(now)
        if retomado:
            log.info("comercial_retomada_auto")
            await self._livro(tenant_id, Evento.RETOMADA_AUTO, Regra.RETOMADA, fora)
        if pausado:
            log.info("comercial_takeover_silencio")
            await self._livro(tenant_id, Evento.TAKEOVER_HUMANO, Regra.TAKEOVER, fora, tk=True)
        return Portao(pausado=pausado, retomado=retomado)

    async def _livro(
        self, tenant_id: uuid.UUID, evento: Evento, regra: Regra, fora: bool, *, tk: bool = False
    ) -> None:
        if self.ledger is None:
            return
        await self.ledger.record(
            tenant_id,
            registro_comercial(
                correlation_id=str(uuid.uuid4()), evento=evento, regra=regra, fora_horario=fora,
                takeover=tk,
            ),
        )  # fmt: skip

    # --- Volta do atendimento ------------------------------------------------------------------

    async def handle(
        self, tenant_id: uuid.UUID, conversation_id: uuid.UUID, text: str, ids: list[str]
    ) -> DecisionRecord | None:
        now, catalogo = self.clock(), self.catalogo()
        async with tenant_session(self.sessions, tenant_id) as session:
            tenant = await session.get(Tenant, tenant_id)
            conv = await session.get(Conversation, conversation_id)
            if tenant is None or conv is None:
                return None
            contact = await session.get(Contact, conv.contact_id)
            row = await self._ficha_da_conversa(session, conversation_id)
            pedido = await checkout.pedido_pendente(session, conversation_id)
            respondida = await session.scalar(
                select(Message.id)
                .where(
                    Message.conversation_id == conversation_id,
                    Message.direction == Direction.OUTBOUND,
                )
                .limit(1)
            )
        ctx = Contexto(
            catalogo, now, tenant.responsavel_nome, self.vitrine_url,
            cobranca_ativa=self.checkout.ativa,
        )  # fmt: skip
        ficha = _ficha_dominio(row, pedido, primeira=row is None and respondida is None)
        resposta = responder(text, ficha, ctx)
        avisar = await self._persistir(tenant_id, conversation_id, resposta, now)
        if resposta.fechamento is not None and resposta.fechamento.gerar_cobranca:
            resposta, avisar = await self._com_cobranca(
                tenant_id, conversation_id, resposta, ctx, avisar
            )
        if tenant.status != TenantStatus.SHADOW:
            await send_reply(
                self.sessions, self.gateway, self.keyring,
                tenant_id=tenant_id, conversation_id=conversation_id, text=resposta.texto,
                event_type="comercial_response_sent",
                audit_payload=_audit_payload(resposta, catalogo, ids),
                snapshot_hash=None, now=now, telegram=self.telegram,
            )  # fmt: skip
        if avisar is not None:
            await self._avisar(tenant_id, [avisar], now)
        log.info(
            "comercial_turno", evento=resposta.evento.value, regra=resposta.regra.value,
            trava=[m.value for m in resposta.trava], fora_horario=resposta.fora_horario,
        )  # fmt: skip
        return registro_comercial(
            correlation_id=str(uuid.uuid4()), evento=resposta.evento, regra=resposta.regra,
            fora_horario=resposta.fora_horario, passagem=resposta.passagem,
            takeover=resposta.takeover, trava=resposta.trava,
            is_test_drive=is_simulated_phone(contact.phone_e164 if contact else None),
        )  # fmt: skip

    async def _com_cobranca(
        self, tenant_id: uuid.UUID, conversation_id: uuid.UUID, resposta: Resposta,
        ctx: Contexto, avisar: uuid.UUID | None,
    ) -> tuple[Resposta, uuid.UUID | None]:  # fmt: skip
        """Troca o marcador pelo link oficial; sem link, a cobrança vai ao responsável."""
        saida = resposta.fechamento
        nome = ctx.catalogo.kit_fisico_politica.nome(saida.plano) if saida and saida.plano else ""
        link = await self.checkout.gerar_link(
            tenant_id, conversation_id, descricao=f"Assistente Certo · plano {nome}", now=ctx.now
        )
        final = com_link(resposta, link, ctx) if link else cobranca_indisponivel(resposta, ctx)
        if final.passagem and not resposta.passagem:
            avisar = await self._marcar_passagem(tenant_id, conversation_id, ctx.now) or avisar
        return final, avisar

    async def _marcar_passagem(
        self, tenant_id: uuid.UUID, conversation_id: uuid.UUID, now: datetime
    ) -> uuid.UUID | None:
        fora = not em_horario_comercial(now)
        async with tenant_session(self.sessions, tenant_id) as session:
            row = await self._ficha_da_conversa(session, conversation_id, travar=True)
            if row is None:
                return None
            row.passagem_em = now
            row.notificacao_pendente = row.notificacao_pendente or fora
            return None if fora else row.id

    # --- Webhook de cobrança (D130) --------------------------------------------------------------

    async def pagamento(
        self, tenant_id: uuid.UUID, pedido_id: uuid.UUID, *, tipo: checkout.TipoEvento,
        evento_id: str, id_externo: str | None, valor_centavos: int | None,
    ) -> checkout.Aplicado:  # fmt: skip
        """Evento assinado do provedor. Só para o Tenant Zero; pago → ficha fechada, aviso no
        chat (se a janela de 24 h estiver aberta) e `COMERCIAL_PAGAMENTO_CONFIRMADO`."""
        now = self.clock()
        async with tenant_session(self.sessions, tenant_id) as session:
            tenant = await session.get(Tenant, tenant_id)
        if not is_comercial(tenant):
            return checkout.Aplicado(checkout.ResultadoEvento.IGNORADO)
        assert tenant is not None  # noqa: S101 (is_comercial)
        aplicado = await self.checkout.evento_pagamento(
            tenant_id, pedido_id, tipo=tipo, evento_id=evento_id, id_externo=id_externo,
            valor_centavos=valor_centavos, now=now,
        )  # fmt: skip
        log.info("comercial_evento_cobranca", tipo=tipo.value, resultado=aplicado.resultado.value)
        if aplicado.resultado is not checkout.ResultadoEvento.APLICADO:
            return aplicado
        if tipo is checkout.TipoEvento.PAGO:
            fora = not em_horario_comercial(now)
            await self._livro(tenant_id, Evento.PAGAMENTO_CONFIRMADO, Regra.PAGAMENTO, fora)
            if aplicado.conversation_id is not None:
                await self._avisar_pago(tenant, aplicado.conversation_id, aplicado.plano, now)
        return aplicado

    async def _avisar_pago(
        self, tenant: Tenant, conversation_id: uuid.UUID, plano: str | None, now: datetime
    ) -> None:
        if tenant.status == TenantStatus.SHADOW:
            return
        async with tenant_session(self.sessions, tenant.id) as session:
            conv = await session.get(Conversation, conversation_id)
            contact = await session.get(Contact, conv.contact_id) if conv else None
        if conv is None or contact is None or contact.opted_out_at is not None:
            return
        if not whatsapp_window(contact.channel, conv.last_inbound_at, now).can_send_freeform:
            log.info("comercial_pago_sem_janela")  # o responsável segue por outro caminho
            return
        ctx = Contexto(self.catalogo(), now, tenant.responsavel_nome, self.vitrine_url)
        try:
            await send_reply(
                self.sessions, self.gateway, self.keyring, tenant_id=tenant.id,
                conversation_id=conversation_id, text=texto_pago(ctx, plano),
                event_type="comercial_response_sent",
                audit_payload={"modo": TenantMode.COMERCIAL_SAAS.value, "evento": "pagamento"},
                snapshot_hash=None, now=now, telegram=self.telegram,
            )  # fmt: skip
        except (GatewayError, ChannelMissingError, RecipientUnavailableError) as exc:
            log.warning("comercial_pago_aviso_falhou", error_type=type(exc).__name__)

    @staticmethod
    async def _ficha_da_conversa(
        session: AsyncSession, conversation_id: uuid.UUID, *, travar: bool = False
    ) -> ComercialInteressado | None:
        query = select(ComercialInteressado).where(
            ComercialInteressado.conversation_id == conversation_id
        )
        row: ComercialInteressado | None = await session.scalar(
            query.with_for_update() if travar else query
        )
        return row

    async def _persistir(
        self, tenant_id: uuid.UUID, conversation_id: uuid.UUID, resposta: Resposta, now: datetime
    ) -> uuid.UUID | None:
        """Grava a ficha (e o Takeover pedido). Devolve a ficha a avisar agora, se houver."""
        async with tenant_session(self.sessions, tenant_id) as session:
            row = await self._ficha_da_conversa(session, conversation_id, travar=True)
            if row is None:
                if not resposta.abre_ficha:  # comprador final: sem fila comercial (DMN-C07)
                    return None
                row = ComercialInteressado(
                    tenant_id=tenant_id, conversation_id=conversation_id,
                    origem=(resposta.origem.value if resposta.origem else "outro"),
                    fora_horario=resposta.fora_horario, triagem_perguntas=[],
                    perfil_operacao=Perfil.INDEFINIDO.value,
                )  # fmt: skip
                session.add(row)
            _aplicar(row, resposta, now)
            if resposta.fechamento is not None:
                await session.flush()
                await checkout.salvar(
                    session, tenant_id=tenant_id, row=row, saida=resposta.fechamento,
                    catalogo=self.catalogo(),
                )  # fmt: skip
            avisar: uuid.UUID | None = None
            if resposta.passagem:
                row.passagem_em = now
                if row.status == InteressadoStatus.ENCERRADO:
                    row.status = InteressadoStatus.PENDENTE
                if resposta.fora_horario:
                    row.notificacao_pendente = True
            if resposta.takeover:
                await self._pausar(
                    session, tenant_id, conversation_id, now=now, user_id=None, via="interessado"
                )
            await session.flush()
            if resposta.passagem and not resposta.fora_horario:
                avisar = row.id
        return avisar

    @staticmethod
    async def _pausar(
        session: AsyncSession, tenant_id: uuid.UUID, conversation_id: uuid.UUID, *,
        now: datetime, user_id: uuid.UUID | None, via: str,
    ) -> None:  # fmt: skip
        await session.execute(
            update(Conversation)
            .where(Conversation.id == conversation_id)
            .values(
                muted_until=now + PAUSA,
                paused_by_user_id=user_id,
                status=ConversationStatus.HUMAN,
            )
        )
        await append_audit(
            session, tenant_id=tenant_id, conversation_id=conversation_id,
            event_type="comercial_takeover",
            payload={"via": via, "by": str(user_id) if user_id else None},
        )  # fmt: skip

    # --- Aviso amortecido (DMN-03) --------------------------------------------------------------

    async def _avisar(self, tenant_id: uuid.UUID, fichas: list[uuid.UUID], now: datetime) -> None:
        """E-mail aos gestores com o link da ficha (sem nome, telefone ou texto). Falhou → fica
        pendente para a próxima volta do scheduler."""
        async with tenant_session(self.sessions, tenant_id) as session:
            emails = list(
                (
                    await session.execute(
                        select(AppUser.email)
                        .join(TenantMember, TenantMember.user_id == AppUser.id)
                        .where(TenantMember.role == MemberRole.GESTOR, AppUser.is_active.is_(True))
                        .order_by(AppUser.email)
                    )
                ).scalars()
            )
        for ficha_id in fichas:
            link = f"{self.public_base_url}/painel/interessados/{ficha_id}"
            entregue = False
            for email in emails:
                try:
                    await self.mailer.send(email, ASSUNTO_AVISO, CORPO_AVISO.format(link=link))
                    entregue = True
                except MailError:
                    log.warning("comercial_aviso_falhou")
            async with tenant_session(self.sessions, tenant_id) as session:
                await session.execute(
                    update(ComercialInteressado)
                    .where(ComercialInteressado.id == ficha_id)
                    .values(
                        notificacao_pendente=not entregue,
                        notificado_em=now if entregue else None,
                    )
                )
            log.info("comercial_aviso", entregue=entregue, destinatarios=len(emails))

    async def enviar_avisos_pendentes(self, ops_engine: AsyncEngine) -> int:
        """Scheduler: na abertura do expediente (e a cada volta dentro dele), os avisos que
        ficaram pendentes fora do horário saem. Fora do horário não faz nada (sem alerta
        noturno)."""
        now = self.clock()
        if not em_horario_comercial(now):
            return 0
        async with ops_engine.connect() as conn:
            tenants = list(
                (
                    await conn.execute(
                        select(Tenant.id).where(
                            Tenant.tenant_mode == TenantMode.COMERCIAL_SAAS,
                            Tenant.status.not_in(list(OUT_OF_SERVICE)),
                        )
                    )
                ).scalars()
            )
        total = 0
        for tenant_id in tenants:
            async with tenant_session(self.sessions, tenant_id) as session:
                pendentes = list(
                    (
                        await session.execute(
                            select(ComercialInteressado.id).where(
                                ComercialInteressado.notificacao_pendente.is_(True)
                            )
                        )
                    ).scalars()
                )
            if pendentes:
                await self._avisar(tenant_id, pendentes, now)
                total += len(pendentes)
        return total


# --- Caixa de Interessados (painel) -------------------------------------------------------------


class PainelError(Exception):
    """Recusa com código fechado; a tela mostra a mensagem do código (`MENSAGENS_PAINEL`)."""

    def __init__(self, codigo: str) -> None:
        super().__init__(codigo)
        self.codigo = codigo


MENSAGENS_PAINEL: Final = {
    "janela": (
        "A janela de 24 h desta conversa fechou: o WhatsApp não aceita mais texto livre. "
        "Espere o interessado escrever de novo para retomar a conversa por aqui."
    ),
    "texto": "Escreva a mensagem (até 4096 caracteres) antes de enviar.",
    "parar": "Este contato pediu PARAR: nada mais sai para ele.",
    "inativo": "O atendimento ainda não está ativo: nada sai para o cliente.",
    "canal": "O número de WhatsApp está desconectado.",
    "contato": "Este contato não recebe mais mensagens.",
    "falhou": "O WhatsApp recusou o envio agora. Tente de novo em instantes.",
    "origem": "Origem inválida.",
    "status": "Situação inválida.",
}


@dataclass(frozen=True)
class CardInteressado:
    id: uuid.UUID
    contato: str
    status: str
    origem: str
    perfil: str
    dor: str | None
    cidade: str | None
    porte: str | None
    fora_horario: bool
    test_drive: bool
    contraproposta: bool
    janela: Janela
    urgente: bool
    pausado_ate: datetime | None
    triagem_completa: bool


@dataclass(frozen=True)
class FichaCompleta:
    card: CardInteressado
    conversation_id: uuid.UUID
    contraproposta_trecho: str | None
    passagem_em: datetime | None
    notificado_em: datetime | None
    retorno_em: datetime | None
    mensagens: list[tuple[str, str, datetime]]
    """(lado, texto, quando), da mais antiga para a mais nova."""
    pode_responder: bool
    cobranca: tuple[str, str] | None = None
    """(plano, situação) da cobrança de assinatura mais recente desta conversa, se houver."""


def _completa(row: ComercialInteressado) -> bool:
    return bool(row.cidade_regiao and row.porte_carteira and row.perfil_operacao != "indefinido")


def _card(
    row: ComercialInteressado, conv: Conversation, contact: Contact, now: datetime
) -> CardInteressado:
    j = janela(conv.last_inbound_at, now)
    pausa = conv.muted_until if conv.muted_until and conv.muted_until > now else None
    return CardInteressado(
        id=row.id,
        contato=guest_label(contact.channel, contact.phone_e164, contact.external_user_id)
        or "(apagado a pedido)",
        status=row.status, origem=row.origem, perfil=row.perfil_operacao, dor=row.dor_principal,
        cidade=row.cidade_regiao, porte=row.porte_carteira, fora_horario=row.fora_horario,
        test_drive=row.test_drive_solicitado, contraproposta=row.contraproposta_detectada,
        janela=j, urgente=urgente(row.status, j), pausado_ate=pausa,
        triagem_completa=_completa(row),
    )  # fmt: skip


def _resumo(row: ComercialInteressado, conv: Conversation) -> FichaResumo:
    return FichaResumo(
        row.status, row.created_at, conv.last_inbound_at, _completa(row), row.test_drive_solicitado
    )


class PainelComercial:
    """Atos da equipe do Tenant Zero na caixa de Interessados (sempre sob RLS do tenant)."""

    def __init__(
        self, *, sessions: async_sessionmaker[AsyncSession], gateway: WhatsAppGateway,
        keyring: Keyring, tenant: Tenant, user_id: uuid.UUID, now: datetime,
        ledger: DecisionLedgerWriter | None = None, telegram: TelegramGateway | None = None,
    ) -> None:  # fmt: skip
        self.sessions, self.gateway, self.keyring = sessions, gateway, keyring
        self.tenant, self.user_id, self.now = tenant, user_id, now
        self.ledger, self.telegram = ledger, telegram

    def _db(self) -> Any:
        return tenant_session(self.sessions, self.tenant.id, user_id=self.user_id)

    async def listar(self, filtro: str) -> tuple[list[CardInteressado], Funil]:
        desde = self.now - timedelta(days=PERIODO_DIAS)
        async with self._db() as session:
            rows = (
                await session.execute(
                    select(ComercialInteressado, Conversation, Contact)
                    .join(Conversation, Conversation.id == ComercialInteressado.conversation_id)
                    .join(Contact, Contact.id == Conversation.contact_id)
                )
            ).all()
        do_periodo = [_resumo(r, c) for r, c, _ in rows if r.created_at >= desde]
        escolhidos = [
            (_resumo(r, c), _card(r, c, ct, self.now))
            for r, c, ct in rows
            if r.status in FILTROS[filtro]
        ]
        return [card for _, card in ordenar(escolhidos, self.now)], funil(do_periodo)

    async def contagens(self) -> dict[str, int]:
        async with self._db() as session:
            rows = (
                await session.execute(
                    select(ComercialInteressado.status, func.count()).group_by(
                        ComercialInteressado.status
                    )
                )
            ).all()
        por_status = {str(s): int(n) for s, n in rows}
        return {nome: sum(por_status.get(s, 0) for s in grupo) for nome, grupo in FILTROS.items()}

    async def ficha(self, ficha_id: uuid.UUID) -> FichaCompleta | None:
        async with self._db() as session:
            achou = (
                await session.execute(
                    select(ComercialInteressado, Conversation, Contact)
                    .join(Conversation, Conversation.id == ComercialInteressado.conversation_id)
                    .join(Contact, Contact.id == Conversation.contact_id)
                    .where(ComercialInteressado.id == ficha_id)
                )
            ).first()
            if achou is None:
                return None
            row, conv, contact = achou
            mensagens = list(
                (
                    await session.execute(
                        select(Message.direction, Message.body, Message.created_at)
                        .where(Message.conversation_id == conv.id)
                        .order_by(Message.created_at.desc())
                        .limit(MENSAGENS_NA_FICHA)
                    )
                ).all()
            )
            pedido = await session.scalar(
                select(CheckoutOrder)
                .where(CheckoutOrder.conversation_id == conv.id)
                .order_by(CheckoutOrder.created_at.desc())
                .limit(1)
            )
        card = _card(row, conv, contact, self.now)
        return FichaCompleta(
            card=card, conversation_id=conv.id, contraproposta_trecho=row.contraproposta_trecho,
            passagem_em=row.passagem_em, notificado_em=row.notificado_em,
            retorno_em=row.retorno_em,
            mensagens=[(str(d), b or "", c) for d, b, c in reversed(mensagens)],
            pode_responder=self._bloqueio(contact, conv) is None,
            cobranca=(pedido.plano_tier, pedido.status) if pedido else None,
        )  # fmt: skip

    def _bloqueio(self, contact: Contact, conv: Conversation) -> str | None:
        if self.tenant.status in OUT_OF_SERVICE or self.tenant.status in NOT_ACTIVE:
            return "inativo"
        if contact.opted_out_at is not None:
            return "parar"
        if not whatsapp_window(contact.channel, conv.last_inbound_at, self.now).can_send_freeform:
            return "janela"
        return None

    async def _carregar(
        self, session: AsyncSession, ficha_id: uuid.UUID
    ) -> tuple[ComercialInteressado, Conversation, Contact]:
        achou = (
            await session.execute(
                select(ComercialInteressado, Conversation, Contact)
                .join(Conversation, Conversation.id == ComercialInteressado.conversation_id)
                .join(Contact, Contact.id == Conversation.contact_id)
                .where(ComercialInteressado.id == ficha_id)
                .with_for_update(of=ComercialInteressado)
            )
        ).first()
        if achou is None:
            raise LookupError("ficha não encontrada")
        return achou[0], achou[1], achou[2]

    async def assumir(self, ficha_id: uuid.UUID) -> None:
        async with self._db() as session:
            row, conv, _ = await self._carregar(session, ficha_id)
            await ComercialService._pausar(
                session, self.tenant.id, conv.id, now=self.now, user_id=self.user_id, via="painel"
            )
            if row.status == InteressadoStatus.PENDENTE:
                row.status = InteressadoStatus.EM_ATENDIMENTO
        await self._livro(Evento.TAKEOVER_HUMANO)

    async def devolver(self, ficha_id: uuid.UUID) -> None:
        async with self._db() as session:
            _, conv, _ = await self._carregar(session, ficha_id)
            await session.execute(
                update(Conversation)
                .where(Conversation.id == conv.id)
                .values(
                    muted_until=self.now,
                    paused_by_user_id=None,
                    status=ConversationStatus.ASSISTANT,
                )
            )
            await append_audit(
                session, tenant_id=self.tenant.id, conversation_id=conv.id,
                event_type="assistant_resumed", payload={"by": str(self.user_id), "via": "painel"},
            )  # fmt: skip

    async def editar(self, ficha_id: uuid.UUID, *, origem: str | None, status: str | None) -> None:
        if origem is not None and origem not in ORIGENS:
            raise PainelError("origem")
        if status is not None and status not in {s.value for s in InteressadoStatus}:
            raise PainelError("status")
        async with self._db() as session:
            row, conv, _ = await self._carregar(session, ficha_id)
            mudou: dict[str, str] = {}
            if origem is not None and origem != row.origem:
                row.origem, mudou["origem"] = origem, origem
            if status is not None and status != row.status:
                row.status, mudou["status"] = status, status
            if mudou:
                await append_audit(
                    session, tenant_id=self.tenant.id, conversation_id=conv.id,
                    event_type="comercial_ficha_editada",
                    payload={**mudou, "by": str(self.user_id)},
                )  # fmt: skip

    async def responder(self, ficha_id: uuid.UUID, texto: str) -> uuid.UUID:
        """Resposta humana pela Cloud API, só com a janela de 24 h aberta. Pausa o bot 24 h
        nesta conversa e registra quem respondeu."""
        texto = texto.strip()
        if text_problem(texto):
            raise PainelError("texto")
        async with self._db() as session:
            _, conv, contact = await self._carregar(session, ficha_id)
        bloqueio = self._bloqueio(contact, conv)
        if bloqueio is not None:
            raise PainelError(bloqueio)
        try:
            _, message_id = await deliver_reply(
                self.sessions, self.gateway, self.keyring, tenant_id=self.tenant.id,
                conversation_id=conv.id, text=texto, event_type="comercial_resposta_humana",
                audit_payload={"user_id": str(self.user_id), "via": "painel"},
                snapshot_hash=None, now=self.now, telegram=self.telegram,
                author=Author(self.user_id, origin=MessageOrigin.PANEL.value),
            )  # fmt: skip
        except RecipientUnavailableError as exc:
            raise PainelError("contato") from exc
        except ChannelMissingError as exc:
            raise PainelError("canal") from exc
        except GatewayError as exc:
            log.warning("comercial_resposta_humana_falhou", error_type=type(exc).__name__)
            raise PainelError("falhou") from exc
        async with self._db() as session:
            row, _, _ = await self._carregar(session, ficha_id)
            await ComercialService._pausar(
                session,
                self.tenant.id,
                conv.id,
                now=self.now,
                user_id=self.user_id,
                via="resposta_painel",
            )
            if row.status == InteressadoStatus.PENDENTE:
                row.status = InteressadoStatus.EM_ATENDIMENTO
            row.retorno_em = row.retorno_em or self.now
            row.ultima_resposta_humana_em, row.ultima_resposta_humana_por = self.now, self.user_id
        await self._livro(Evento.TAKEOVER_HUMANO, regra=Regra.PAINEL)
        return message_id

    async def _livro(self, evento: Evento, *, regra: Regra = Regra.TAKEOVER) -> None:
        if self.ledger is None:
            return
        await self.ledger.record(
            self.tenant.id,
            registro_comercial(
                correlation_id=str(uuid.uuid4()), evento=evento, regra=regra,
                fora_horario=not em_horario_comercial(self.now), takeover=True,
            ),
        )  # fmt: skip
