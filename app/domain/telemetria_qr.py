"""Telemetria limpa da Tela-Ponte `unidade_quarto` (D135). Puro, sem I/O.

Dois funis que nunca se somam:

- **Utilidade** (`utility`): o QR resolveu a vida do hóspede sem chamar a recepção.
- **Descoberta Comercial** (`discovery`): o hóspede foi a um parceiro curado.

Anti-inflação: robô, rastreador e gerador de prévia de link (classificador da D129) não contam
abertura; `qr_scan_opened` e os eventos de campo deduplicam em 30 min por um HMAC-SHA256 com sal
diário sobre IP + User-Agent + placement. O hash vive só no Redis, com TTL: nunca no Postgres nem
nos logs. No banco fica só a categoria do evento, a unidade, o vínculo e o instante.
"""

from __future__ import annotations

import hashlib
import hmac
from enum import StrEnum
from typing import Final

from app.domain.sharing import VisitorBucket, classify_visitor

RULE_VERSION: Final = "telemetria-qr-v1"
DEDUP_SEGUNDOS: Final = 30 * 60
SAL_SEGUNDOS: Final = 26 * 60 * 60
"""O sal do dia vive um pouco mais que 24 h para cobrir a virada; depois some do Redis."""


class Funil(StrEnum):
    UTILITY = "utility"
    DISCOVERY = "discovery"


class EventoQR(StrEnum):
    QR_SCAN_OPENED = "qr_scan_opened"
    WIFI_COPIED = "wifi_copied"
    RULES_VIEWED = "rules_viewed"
    RECEPTION_CLICKED = "reception_clicked"
    TOUR_CARD_CLICKED = "tour_card_clicked"
    WHATSAPP_HANDOFF_STARTED = "whatsapp_handoff_started"
    PARTNER_CLAIMED = "partner_claimed"
    BOOKING_CONFIRMED = "booking_confirmed"


FUNIL: Final = {
    EventoQR.QR_SCAN_OPENED: Funil.UTILITY,
    EventoQR.WIFI_COPIED: Funil.UTILITY,
    EventoQR.RULES_VIEWED: Funil.UTILITY,
    EventoQR.RECEPTION_CLICKED: Funil.UTILITY,
    EventoQR.TOUR_CARD_CLICKED: Funil.DISCOVERY,
    EventoQR.WHATSAPP_HANDOFF_STARTED: Funil.DISCOVERY,
    EventoQR.PARTNER_CLAIMED: Funil.DISCOVERY,
    EventoQR.BOOKING_CONFIRMED: Funil.DISCOVERY,
}
BEACON: Final = frozenset({EventoQR.WIFI_COPIED, EventoQR.RULES_VIEWED, EventoQR.TOUR_CARD_CLICKED})
"""Únicos eventos que a página pode mandar pelo beacon; o resto nasce no servidor (abertura e
redirects) ou no webhook assinado da ponte com o turismo, D136 (`partner_claimed`,
`booking_confirmed`)."""
COM_VINCULO: Final = frozenset(
    {EventoQR.TOUR_CARD_CLICKED, EventoQR.WHATSAPP_HANDOFF_STARTED,
     EventoQR.PARTNER_CLAIMED, EventoQR.BOOKING_CONFIRMED}
)  # fmt: skip


def parse_beacon(raw: str) -> EventoQR | None:
    """Lista fechada: qualquer outro nome (ou evento de servidor) é recusado."""
    try:
        evento = EventoQR(raw)
    except ValueError:
        return None
    return evento if evento in BEACON else None


def humano(user_agent: str | None) -> bool:
    """Só navegador de gente conta. WhatsApp, facebookexternalhit, Slackbot, Googlebot, curl,
    HeadlessChrome, monitores de uptime... ficam de fora (classificador da D129)."""
    return classify_visitor(user_agent) is VisitorBucket.HUMANO


def chave_dedup(sal: bytes, ip: str, user_agent: str, placement: str, evento: EventoQR) -> str:
    """HMAC-SHA256 efêmero (sal diário); a chave só existe no Redis por 30 min."""
    corpo = "\x1f".join((ip, user_agent[:512], placement, evento.value)).encode()
    return hmac.new(sal, corpo, hashlib.sha256).hexdigest()
