"""Test-drive por link (D106): regras puras, sem I/O.

O operador gera, para uma imobiliária real atendendo ou em implantação (D117), um link que
qualquer pessoa abre no celular para conversar com o assistente daquela imobiliária, pelo
caminho do produto. Este módulo decide o que o link pode ser (validade, limite, modo), quem
pode receber um link, que telefone fictício cada visitante ganha e o que a tela diz sobre a cota.

**Telefones.** Cada visitante ganha um número na sub-faixa `TEST_DRIVE_PREFIX`, dentro da
faixa do simulador (`SIMULATED_PREFIX`, DDD 00, que não existe). Toda resposta a esses números
é gravada como `simulated` e nunca vai à Meta (`is_simulated_phone`). Os números têm 15
dígitos (o máximo do E.164) e não colidem com as personas do simulador, que têm 13.
"""

from __future__ import annotations

import enum
import re
import secrets
from collections.abc import Callable, Collection
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final

from app.domain.lifecycle import ACTIVE, ONBOARDING, OUT_OF_SERVICE, SHADOW
from app.domain.simulation import SIMULATED_PREFIX

TEST_DRIVE_PREFIX: Final = f"{SIMULATED_PREFIX}9"
"""Sub-faixa do test-drive: +55 00 99999-09xxxx. Testes automatizados não usam números aqui."""
_SUFFIX_DIGITS: Final = 4
PHONE_ATTEMPTS: Final = 40
MIN_MESSAGES: Final = 10
MAX_MESSAGES: Final = 2000
DEFAULT_MESSAGES: Final = 200
WARN_AT: Final = 0.8
"""A partir de 80% da cota, a tela diz quantas mensagens restam."""
MAX_LABEL: Final = 120
_SPACES: Final = re.compile(r"\s+")
_DIGITS: Final = re.compile(r"\D")


class Mode(enum.StrEnum):
    CLIENTE = "cliente"
    """Conversa limpa, como o cliente final veria no WhatsApp."""
    APRESENTACAO = "apresentacao"
    """Conversa + painel "O que o assistente anotou" (pedido, decisão, imóveis, passagens)."""


MODE_LABELS: Final = {
    Mode.CLIENTE: "Cliente (conversa limpa)",
    Mode.APRESENTACAO: "Apresentação (conversa + o que o assistente anotou)",
}


@dataclass(frozen=True)
class Validity:
    key: str
    label: str
    duration: timedelta


VALIDITIES: Final = (
    Validity("4h", "4 horas", timedelta(hours=4)),
    Validity("3d", "3 dias", timedelta(days=3)),
    Validity("7d", "7 dias", timedelta(days=7)),
)
DEFAULT_VALIDITY: Final = "4h"


class LinkError(ValueError):
    """Mensagem pronta para a tela do operador."""


@dataclass(frozen=True)
class LinkSettings:
    label: str
    validity: Validity
    max_messages: int
    mode: Mode

    def expires_at(self, now: datetime) -> datetime:
        return now + self.validity.duration


def clean_label(raw: str) -> str:
    return _SPACES.sub(" ", raw).strip()[:MAX_LABEL]


def parse_settings(label: str, validity: str, max_messages: str, mode: str) -> LinkSettings:
    """Formulário do operador → configuração válida, ou `LinkError` com o motivo."""
    clean = clean_label(label)
    if not clean:
        raise LinkError("Dê um rótulo ao link (ex.: visita à Imobiliária Exemplo, 20/12).")
    chosen = next((v for v in VALIDITIES if v.key == validity), None)
    if chosen is None:
        raise LinkError("Escolha a validade: 4 horas, 3 dias ou 7 dias.")
    try:
        limit = int(str(max_messages).strip() or DEFAULT_MESSAGES)
    except ValueError:
        raise LinkError("O limite de mensagens precisa ser um número.") from None
    if not MIN_MESSAGES <= limit <= MAX_MESSAGES:
        raise LinkError(f"O limite de mensagens vai de {MIN_MESSAGES} a {MAX_MESSAGES}.")
    try:
        chosen_mode = Mode(mode)
    except ValueError:
        raise LinkError("Escolha o modo: Cliente ou Apresentação.") from None
    return LinkSettings(clean, chosen, limit, chosen_mode)


# --- Quem pode receber um link ---------------------------------------------------------------


TEST_DRIVE_STATUSES: Final = frozenset({ACTIVE, ONBOARDING})
"""Situações que recebem test-drive (D117). Em implantação a imobiliária ainda não tem número na
Meta, mas o test-drive não usa número nenhum: basta a planilha aprovada."""


def eligibility_problem(*, status: str, has_catalog: bool) -> str | None:
    """`None` se a imobiliária pode receber um test-drive; senão, o motivo para a tela.

    Imobiliária atendendo ou em implantação (D117), sempre com planilha aprovada: o visitante
    precisa ver respostas reais, com o catálogo dela. Suspensa ou arquivada fecha. Em modo sombra
    o assistente não responde ao cliente (a resposta fica só no registro), então o visitante
    ficaria sem resposta: fecha também.
    """
    if status in OUT_OF_SERVICE:
        return "A imobiliária está suspensa ou arquivada: o test-drive fica fechado."
    if status == SHADOW:
        return (
            "A imobiliária está em modo sombra: o assistente não responde ao cliente, então o "
            "test-drive fica fechado."
        )
    if status not in TEST_DRIVE_STATUSES:
        return "A imobiliária não pode receber test-drive nesta situação."
    if not has_catalog:
        return "A imobiliária ainda não tem planilha aprovada."
    return None


# --- Situação do link ------------------------------------------------------------------------


class LinkStatus(enum.StrEnum):
    ACTIVE = "ativo"
    EXPIRED = "vencido"
    REVOKED = "revogado"
    EXHAUSTED = "esgotado"
    PURGED = "expurgado"


STATUS_LABELS: Final = {
    LinkStatus.ACTIVE: "Ativo",
    LinkStatus.EXPIRED: "Vencido",
    LinkStatus.REVOKED: "Revogado",
    LinkStatus.EXHAUSTED: "Cota esgotada",
    LinkStatus.PURGED: "Conversas apagadas",
}


def link_status(
    *, now: datetime, expires_at: datetime, revoked_at: datetime | None,
    purged_at: datetime | None, used: int, limit: int,
) -> LinkStatus:  # fmt: skip
    if purged_at is not None:
        return LinkStatus.PURGED
    if revoked_at is not None:
        return LinkStatus.REVOKED
    if now >= expires_at:
        return LinkStatus.EXPIRED
    if used >= limit:
        return LinkStatus.EXHAUSTED
    return LinkStatus.ACTIVE


def opens(status: LinkStatus) -> bool:
    """O link ainda abre a conversa (com cota esgotada abre, mas não envia)."""
    return status in {LinkStatus.ACTIVE, LinkStatus.EXHAUSTED}


@dataclass(frozen=True)
class Quota:
    used: int
    limit: int

    @property
    def left(self) -> int:
        return max(self.limit - self.used, 0)

    @property
    def warning(self) -> str | None:
        """Aviso da tela a partir de 80% da cota (compartilhada por todos os visitantes)."""
        if self.left == 0:
            return "Este link chegou ao limite de mensagens. Peça um novo link a quem enviou."
        if self.used < self.limit * WARN_AT:
            return None
        noun = "mensagem" if self.left == 1 else "mensagens"
        return f"Restam {self.left} {noun} neste link (o limite vale para todos os visitantes)."


# --- Telefone do visitante -------------------------------------------------------------------


def is_test_drive_phone(phone: str | None) -> bool:
    return bool(phone) and _DIGITS.sub("", phone or "").startswith(TEST_DRIVE_PREFIX)


ANSWERING_STATUSES: Final = frozenset({ACTIVE, SHADOW})
"""Situações em que o worker processa qualquer conversa (em sombra, sem enviar ao cliente)."""


def worker_answers(*, status: str, phone: str | None) -> bool:
    """O worker processa esta conversa? Atendendo ou em sombra, sim. Em implantação, só a do
    visitante do test-drive (D117): o número dele é fictício, a resposta é gravada como
    `simulated` e nunca vai à Meta. O cliente real de quem está em implantação continua sem
    resposta, e suspensa ou arquivada não atende ninguém."""
    if status in ANSWERING_STATUSES:
        return True
    return status == ONBOARDING and is_test_drive_phone(phone)


def visitor_phone(
    taken: Collection[str], choice: Callable[[str], str] = secrets.choice
) -> str | None:
    """Telefone fictício livre na sub-faixa (E.164 com `+`); `None` se não achar um livre."""
    for _ in range(PHONE_ATTEMPTS):
        suffix = "".join(choice("0123456789") for _ in range(_SUFFIX_DIGITS))
        phone = f"+{TEST_DRIVE_PREFIX}{suffix}"
        if phone not in taken:
            return phone
    return None


HANDOFF_NOTICE: Final = (
    "Simulação: aqui o assistente passaria a conversa a um corretor da imobiliária. "
    "Neste test-drive ninguém foi chamado; pode continuar conversando."
)


SUGGESTIONS: Final = (
    "Quero uma casa para 6 pessoas de 27/12 a 02/01",
    "Tem alguma opção mais barata?",
    "Me mostra outras opções",
    "Aceita animal de estimação?",
    "Quero alugar por ano, até 3 mil por mês",
    "Quero comprar um apartamento de 2 quartos",
    "Quero agendar uma visita",
    "Quero falar com um corretor",
)
"""Frases que o apresentador pode tocar no painel da Apresentação (o clique só preenche o campo;
quem envia é a pessoa). O modo Cliente não mostra sugestões: a conversa fica limpa, como no
WhatsApp."""
