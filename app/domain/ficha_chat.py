"""Regras do chat embutido na Ficha Web (D139). Puro, sem I/O.

- **Disponível só em `galeria_chat`:** qualquer outro modo responde 404 nas rotas `/chat/*`.
- **Teto de turnos:** 12 mensagens digitadas por sessão. Chips não contam (não chamam o LLM).
  No teto, a sessão continua válida (chips e histórico seguem) e o visitante é convidado a
  seguir pelo WhatsApp da imobiliária.
- **Degradação graciosa:** com o LLM pausado (teto de custo, imobiliária pausada), o chat mostra
  uma frase fixa e o WhatsApp; a ficha, as fotos e os dados travados não dependem do chat.
- **Entrada única:** todo texto do visitante passa por `entrada()` antes do pipeline (canal
  `web`). É o ponto onde a normalização e os guardrails de entrada se acoplam.
- **Telemetria:** três eventos agregados no `share_counter`, só de visitante humano e sem
  DNT/GPC. Nenhum guarda IP, texto ou sessão.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Final

from app.domain import webchat
from app.domain.ficha_web import ModoFicha
from app.domain.sharing import VisitorBucket

CANAL: Final = webchat.CHANNEL
TETO_TURNOS: Final = 12
LIMITE_TEXTO: Final = (
    "Chegamos ao limite de mensagens por aqui. Para continuar, fale com a equipe pelo WhatsApp: "
    "as fotos e os dados desta ficha seguem valendo."
)
PAUSADO_TEXTO: Final = (
    "O chat está pausado agora. As fotos e os dados desta ficha continuam valendo; para "
    "perguntar, fale com a equipe pelo WhatsApp."
)


class EstadoChat(StrEnum):
    ATIVO = "ativo"
    LIMITE = "limite"
    PAUSADO = "pausado"


class EventoFicha(StrEnum):
    GALLERY_SWIPED = "gallery_swiped"
    FAQ_CHIP_CLICKED = "faq_chip_clicked"
    HANDOFF_CTA_CLICKED = "handoff_cta_clicked"


BEACON: Final = frozenset({EventoFicha.GALLERY_SWIPED})
"""Único evento que a página manda pelo beacon; chip e CTA são contados no servidor."""


def chat_ligado(modo: ModoFicha) -> bool:
    return modo is ModoFicha.GALERIA_CHAT


def estado(*, turnos_usados: int, llm_pausado: bool) -> EstadoChat:
    """Pausa vence o teto: o visitante vê o motivo honesto do momento."""
    if llm_pausado:
        return EstadoChat.PAUSADO
    return EstadoChat.LIMITE if turnos_usados >= TETO_TURNOS else EstadoChat.ATIVO


def turnos_restantes(turnos_usados: int) -> int:
    return max(TETO_TURNOS - turnos_usados, 0)


def entrada(texto: str) -> str:
    """Ponto único do texto do visitante: limpa controle/invisíveis e corta no limite do canal."""
    return webchat.clean_text(texto)


def parse_beacon(raw: str | None) -> EventoFicha | None:
    try:
        evento = EventoFicha((raw or "").strip())
    except ValueError:
        return None
    return evento if evento in BEACON else None


def conta(bucket: VisitorBucket, *, nao_rastrear: bool) -> bool:
    """Só gente conta; robô, prévia de link e quem pediu para não rastrear ficam de fora."""
    return bucket is VisitorBucket.HUMANO and not nao_rastrear
