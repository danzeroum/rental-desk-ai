"""Regras da equipe sobre conversas (D098, D100), sem I/O: quem vê, quem responde, janela de 24 h.

Valem igual no app móvel e no painel. As mensagens daqui aparecem na tela como estão
(português, sem dado pessoal).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final

from app.domain.lifecycle import OUT_OF_SERVICE
from app.models.enums import HandoffStatus, TenantStatus

WHATSAPP_WINDOW: Final = timedelta(hours=24)
MAX_TEXT: Final = 4096
NOT_ACTIVE: Final = frozenset({TenantStatus.ONBOARDING.value, TenantStatus.SHADOW.value})

MSG_NOT_ACTIVE: Final = (
    "A imobiliária ainda não atende clientes (implantação ou modo sombra): o envio ao cliente "
    "começa quando ela entrar em atendimento."
)
MSG_OUT_OF_SERVICE: Final = "Imobiliária fora de serviço: só consulta, sem envio ao cliente."
MSG_NOT_ASSUMED: Final = "Assuma a passagem para responder ao cliente."
MSG_CLOSED: Final = "Esta passagem já foi encerrada."
MSG_NOT_YOURS: Final = "Só quem assumiu a passagem ou o gestor responde nesta conversa."
MSG_OPTED_OUT: Final = (
    "O cliente pediu para não receber mensagens (PARAR). Não é possível enviar por aqui."
)
MSG_WINDOW: Final = (
    "Passaram 24 h da última mensagem do cliente no WhatsApp: só modelo aprovado pela Meta."
)


@dataclass(frozen=True)
class Window:
    applies: bool
    can_send_freeform: bool
    expires_at: datetime | None = None


def whatsapp_window(channel: str, last_inbound: datetime | None, now: datetime) -> Window:
    """Cloud API: texto livre só até 24 h depois da última mensagem do cliente. Telegram e
    chat do site não têm essa regra."""
    if channel != "whatsapp":
        return Window(applies=False, can_send_freeform=True)
    if last_inbound is None:
        return Window(applies=True, can_send_freeform=False)
    expires = last_inbound + WHATSAPP_WINDOW
    return Window(applies=True, can_send_freeform=now < expires, expires_at=expires)


@dataclass(frozen=True)
class Denied:
    """Recusa com o código do contrato e a mensagem pronta para a tela."""

    code: str
    status: int
    message: str


STATUS: Final = {
    "NOT_FOUND": 404, "FORBIDDEN": 403, "CONFLICT": 409, "VALIDATION_ERROR": 422,
    "HANDOFF_ALREADY_ASSUMED": 409, "HANDOFF_NOT_ASSUMED": 409, "TENANT_OUT_OF_SERVICE": 403,
    "TENANT_NOT_ACTIVE": 409, "WHATSAPP_WINDOW_EXPIRED": 422,
    "MEDIA_TOO_LARGE": 413, "MEDIA_UNSUPPORTED_TYPE": 415,
}  # fmt: skip
"""HTTP de cada recusa da mesa de conversa (o mesmo do contrato do app)."""


def refusal(code: str, message: str) -> Denied:
    return Denied(code, STATUS[code], message)


def reply_denied(
    *,
    tenant_status: str,
    handoff_status: str | None,
    is_manager: bool,
    assumed_by_me: bool,
    opted_out: bool,
) -> Denied | None:
    """Por que esta pessoa não pode responder ao cliente agora (`None` = pode).

    Ordem: imobiliária fora de serviço → ainda não atendendo → passagem → dono → opt-out.
    O opt-out segue a regra do painel (mais restritiva): nada sai para quem pediu PARAR.
    """
    rules = (
        (tenant_status in OUT_OF_SERVICE, Denied("TENANT_OUT_OF_SERVICE", 403, MSG_OUT_OF_SERVICE)),
        (tenant_status in NOT_ACTIVE, Denied("TENANT_NOT_ACTIVE", 409, MSG_NOT_ACTIVE)),
        (handoff_status == HandoffStatus.CLOSED.value, Denied("CONFLICT", 409, MSG_CLOSED)),
        (
            handoff_status != HandoffStatus.ASSUMED.value,
            Denied("HANDOFF_NOT_ASSUMED", 409, MSG_NOT_ASSUMED),
        ),
        (not (is_manager or assumed_by_me), Denied("FORBIDDEN", 403, MSG_NOT_YOURS)),
        (opted_out, Denied("CONFLICT", 409, MSG_OPTED_OUT)),
    )
    return next((denied for refused, denied in rules if refused), None)


def freeform_denied(window: Window) -> Denied | None:
    if window.applies and not window.can_send_freeform:
        return Denied("WHATSAPP_WINDOW_EXPIRED", 422, MSG_WINDOW)
    return None


def can_see_handoff(*, is_manager: bool, status: str, assumed_by_me: bool) -> bool:
    """Corretor vê as abertas (para assumir) e as que ele assumiu; gestor vê todas."""
    return is_manager or status == HandoffStatus.OPEN.value or assumed_by_me


def can_see_conversation(*, is_manager: bool, assumed_by_me: bool) -> bool:
    """Conversa (mensagens): gestor, ou o corretor que assumiu a passagem dela."""
    return is_manager or assumed_by_me


INVALID_CHARACTER: Final = "A mensagem tem um caractere inválido. Apague e escreva de novo."


def text_problem(text: str) -> str | None:
    """Texto livre do app: não vazio e até 4096 caracteres (limite da Cloud API)."""
    if not text.strip():
        return "Escreva a mensagem antes de enviar."
    if "\x00" in text:  # o Postgres recusa; antes virava erro 500
        return INVALID_CHARACTER
    if len(text) > MAX_TEXT:
        return f"Mensagem longa demais (máximo de {MAX_TEXT} caracteres)."
    return None
