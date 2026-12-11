"""Modelos de mensagem ao cliente que a equipe envia pelo app (D098).

No WhatsApp, passadas 24 h da última mensagem do cliente, só sai texto submetido e aprovado
na Meta. Estes são os textos a submeter (pendência humana: `docs/runbook.md`); o parâmetro é
só o nome da imobiliária. Nenhum valor, data ou código passa por aqui.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from app.domain.notices import Template


@dataclass(frozen=True)
class GuestTemplate:
    template: Template
    label: str

    @property
    def name(self) -> str:
        return self.template.name

    def preview(self, tenant_name: str) -> str:
        return self.template.body.replace("{{1}}", tenant_name)


RESUME_SERVICE: Final = GuestTemplate(
    Template(
        name="retomada_atendimento",
        body=(
            "Olá! Aqui é da {{1}}. Vimos sua mensagem e queremos continuar seu atendimento. "
            "Podemos falar por aqui?"
        ),
        params=("nome da imobiliária",),
    ),
    label="Retomar o atendimento",
)
VISIT_FOLLOW_UP: Final = GuestTemplate(
    Template(
        name="retomada_visita",
        body=(
            "Olá! Aqui é da {{1}}. Queremos combinar a sua visita. Responda esta mensagem "
            "para escolhermos o melhor horário."
        ),
        params=("nome da imobiliária",),
    ),
    label="Combinar a visita",
)

GUEST_TEMPLATES: Final = (RESUME_SERVICE, VISIT_FOLLOW_UP)
BY_NAME: Final = {t.name: t for t in GUEST_TEMPLATES}


def for_channel(channel: str) -> tuple[GuestTemplate, ...]:
    """Só o WhatsApp tem janela de 24 h e template; Telegram e site aceitam texto livre."""
    return GUEST_TEMPLATES if channel == "whatsapp" else ()
