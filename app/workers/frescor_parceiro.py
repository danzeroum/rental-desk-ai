"""Alimentação sem atrito da DMN-07: iCal do parceiro e comando `OK HOJE` / `AGENDA OK` (D136).

- **iCal**: a cada 15 min, cada vínculo ativo com link iCal é lido pelo mesmo `Fetcher` e pelo
  mesmo `parse_ics` da RF26. Leitura válida → `last_freshness_at = agora` e `freshness_ok = true`.
  Falha (link fora, conteúdo que não é calendário) → `freshness_ok = false` na hora e a falha
  conta, salvo se houver confirmação humana mais nova que a última leitura válida. Sem
  sucesso há mais de 24 h, o job da DMN-07 (`manutencao_unidade.refresh_freshness`) também
  rebaixa; e enquanto houver falha seguida ele **não** reabilita o vínculo.
- **WhatsApp, sem LLM**: o parceiro (pelo número cadastrado no vínculo) ou o gestor escreve o
  comando exato ao número da hospedagem. A decisão é do domínio (`frescor_comando`), a resposta é
  fixa, sai por `send_reply` (com `audit_log`) e a trilha recebe `partner_freshness_confirmed`
  com números do painel e a via: nenhum telefone, nome ou texto livre.

O endereço iCal fica cifrado (contexto preso ao vínculo) e nunca vai para log ou tela; o LLM não
participa de nada aqui (CLAUDE.md, regra 1).
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from typing import Final

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.adapters.http_fetch import Fetcher, FetchError
from app.adapters.telegram import TelegramGateway
from app.adapters.whatsapp import WhatsAppGateway
from app.core.audit import append_audit
from app.core.crypto import CryptoError, Keyring
from app.core.logging import get_logger
from app.core.rls import tenant_session
from app.domain import frescor_comando as fc
from app.domain.ical import CalendarError, parse_ics
from app.models import PartnerCuratedLink
from app.models.enums import MemberRole
from app.workers.brokers import member_by_phone
from app.workers.responder import send_reply
from app.workers.unidade_quarto import contexto_ical

log = get_logger(__name__)

SYNC_EVERY_SECONDS: Final = 15 * 60
Clock = Callable[[], datetime]


def _utcnow() -> datetime:
    return datetime.now(UTC)


def mesmo_numero(phone_e164: str, whatsapp: str) -> bool:
    """O remetente é o WhatsApp do vínculo (gravado com ou sem o 55 do Brasil)."""
    digitos = re.sub(r"\D", "", phone_e164)
    return digitos in {whatsapp, f"55{whatsapp}"}


def _confirmacao_humana_mais_nova(row: PartnerCuratedLink) -> bool:
    """`OK HOJE` depois da última leitura válida do iCal vale até vencer a janela de 24 h."""
    if row.last_freshness_at is None:
        return False
    return row.ical_last_success_at is None or row.last_freshness_at > row.ical_last_success_at


class FrescorParceiroService:
    def __init__(
        self,
        *,
        sessions: async_sessionmaker[AsyncSession],
        keyring: Keyring,
        fetcher: Fetcher | None = None,
        clock: Clock = _utcnow,
    ) -> None:
        self.sessions, self.keyring, self.fetcher, self.clock = sessions, keyring, fetcher, clock

    # --- Confirmação (WhatsApp) ------------------------------------------------------------

    async def confirmar(
        self, session: AsyncSession, tenant_id: uuid.UUID, numeros: Sequence[int], *,
        via: fc.Via, user_id: uuid.UUID | None,
    ) -> None:  # fmt: skip
        agora = self.clock()
        await session.execute(
            update(PartnerCuratedLink)
            .where(
                PartnerCuratedLink.tenant_id == tenant_id,
                PartnerCuratedLink.numero.in_(list(numeros)),
                PartnerCuratedLink.active.is_(True),
            )
            .values(last_freshness_at=agora, freshness_ok=True)
        )
        await append_audit(
            session, tenant_id=tenant_id, event_type="partner_freshness_confirmed",
            payload={"numeros": sorted(numeros), "via": via.value, "at": agora.isoformat(),
                     "user_id": str(user_id) if user_id else None,
                     "rule_version": fc.RULE_VERSION},
        )  # fmt: skip
        log.info("frescor_parceiro_confirmado", via=via.value, parceiros=len(numeros))

    # --- iCal -------------------------------------------------------------------------------

    async def sync_tenant(self, tenant_id: uuid.UUID) -> int:
        """Lê o iCal de cada vínculo ativo com link; devolve quantos deram certo."""
        async with tenant_session(self.sessions, tenant_id) as session:
            ids = list(
                await session.scalars(
                    select(PartnerCuratedLink.id).where(
                        PartnerCuratedLink.tenant_id == tenant_id,
                        PartnerCuratedLink.active.is_(True),
                        PartnerCuratedLink.ical_url_enc.is_not(None),
                    )
                )
            )
        return sum([await self.sync_link(tenant_id, link_id) for link_id in ids])

    async def sync_link(self, tenant_id: uuid.UUID, link_id: uuid.UUID) -> bool:
        if self.fetcher is None:
            return False
        agora = self.clock()
        async with tenant_session(self.sessions, tenant_id) as session:
            row = await session.get(PartnerCuratedLink, link_id)
            if row is None or row.ical_url_enc is None:
                return False
            try:
                url = self.keyring.decrypt(row.ical_url_enc, context=contexto_ical(link_id))
            except CryptoError:
                url = ""
        try:  # rede fora de qualquer transação
            if not url:
                raise CalendarError("link iCal ilegível")
            parse_ics((await self.fetcher.fetch(url)).decode("utf-8", errors="replace"))
        except (FetchError, CalendarError) as exc:
            await self._registrar(tenant_id, link_id, agora, ok=False)
            log.warning("parceiro_ical_falhou", link_id=str(link_id), error_type=type(exc).__name__)
            return False
        await self._registrar(tenant_id, link_id, agora, ok=True)
        return True

    async def _registrar(
        self, tenant_id: uuid.UUID, link_id: uuid.UUID, agora: datetime, *, ok: bool
    ) -> None:
        async with tenant_session(self.sessions, tenant_id) as session:
            row = await session.get(PartnerCuratedLink, link_id, with_for_update=True)
            if row is None:
                return
            row.ical_last_attempt_at = agora
            if ok:
                row.ical_last_success_at = row.last_freshness_at = agora
                row.ical_consecutive_failures, row.freshness_ok = 0, True
            else:
                row.ical_consecutive_failures += 1
                row.freshness_ok = row.freshness_ok and _confirmacao_humana_mais_nova(row)


class FrescorCommands:
    """Comando de frescor no número da hospedagem. `False`: não é comando (segue o fluxo)."""

    def __init__(
        self,
        service: FrescorParceiroService,
        *,
        gateway: WhatsAppGateway,
        telegram: TelegramGateway | None = None,
    ) -> None:
        self.service, self.gateway, self.telegram = service, gateway, telegram

    async def handle_member_message(
        self, tenant_id: uuid.UUID, conversation_id: uuid.UUID, phone_e164: str, text: str
    ) -> bool:
        comando = fc.parse(text)
        if comando is None:
            return False
        async with tenant_session(self.service.sessions, tenant_id) as session:
            ativos = (
                await session.execute(
                    select(PartnerCuratedLink.numero, PartnerCuratedLink.whatsapp).where(
                        PartnerCuratedLink.tenant_id == tenant_id,
                        PartnerCuratedLink.active.is_(True),
                    )
                )
            ).all()
            do_parceiro = [n for n, w in ativos if mesmo_numero(phone_e164, w)]
            member = None if do_parceiro else await member_by_phone(session, phone_e164)
            if not do_parceiro and (member is None or member.role != MemberRole.GESTOR):
                return False
            via = fc.Via.PARCEIRO if do_parceiro else fc.Via.GESTOR
            escolha = fc.escolher(
                comando, ativos=[n for n, _ in ativos],
                do_remetente=do_parceiro if do_parceiro else None,
            )  # fmt: skip
            user_id = member.user_id if member is not None else None
            if escolha.resultado is fc.Resultado.CONFIRMADO:
                await self.service.confirmar(
                    session, tenant_id, escolha.numeros, via=via, user_id=user_id
                )
        await send_reply(
            self.service.sessions, self.gateway, self.service.keyring,
            tenant_id=tenant_id, conversation_id=conversation_id, text=fc.resposta(escolha),
            event_type="partner_freshness_reply",
            audit_payload={"resultado": escolha.resultado.value, "via": via.value,
                           "numeros": list(escolha.numeros)},
            snapshot_hash=None, now=self.service.clock(), telegram=self.telegram,
        )  # fmt: skip
        return True
