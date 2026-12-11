"""Escalonamento da passagem sem resposta (RF12): a regra, pura e sem I/O.

É a mesma regra da tabela DMN-02.5 (`docs/processos/02-atender-o-hospede/`), e um teste roda a
tabela contra esta função (D098): mudou um lado, o outro tem de mudar junto. Os tempos são
comerciais (só contam no horário da equipe, `BusinessHours.elapsed`); a comparação é "a partir
de" (>=), como nas células da tabela.
"""

from __future__ import annotations

from datetime import timedelta
from enum import StrEnum
from typing import Final

ROTATE_AFTER: Final = timedelta(minutes=10)
"""Sem assumir desde o último aviso → próximo corretor do rodízio (e de novo a cada intervalo)."""
ALERT_AFTER: Final = timedelta(minutes=15)
"""Desde o início do relógio → alerta ao gestor (WhatsApp) e ao operador (e-mail), uma vez."""
GUEST_AFTER: Final = timedelta(minutes=60)
"""Desde o início do relógio → aviso de demora ao hóspede, uma vez (D096: só na janela de 24 h)."""


class EscalationStep(StrEnum):
    NOTIFY_FIRST = "notify_first"
    ROTATE = "rotate"
    ALERT = "alert"
    TELL_GUEST = "tell_guest"


def escalation_steps(
    *,
    notified: bool,
    since_notice: timedelta,
    since_start: timedelta,
    manager_alerted: bool,
    guest_notified: bool,
) -> list[EscalationStep]:
    """Ações vencidas nesta volta, na ordem em que o escalonamento as executa (DMN-02.5,
    política R: valem todas as que casarem)."""
    steps: list[EscalationStep] = []
    if not notified:
        steps.append(EscalationStep.NOTIFY_FIRST)
    elif since_notice >= ROTATE_AFTER:
        steps.append(EscalationStep.ROTATE)
    if since_start >= ALERT_AFTER and not manager_alerted:
        steps.append(EscalationStep.ALERT)
    if since_start >= GUEST_AFTER and not guest_notified:
        steps.append(EscalationStep.TELL_GUEST)
    return steps
