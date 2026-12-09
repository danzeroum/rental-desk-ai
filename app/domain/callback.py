"""Contato de retorno na passagem ao corretor (D083). Puro, sem I/O.

No WhatsApp o corretor continua a conversa pelo próprio número do hóspede. No chat do site e no
Telegram não há como o corretor chamar o cliente depois: a passagem não promete retorno "por
aqui" e pede um WhatsApp ou telefone, usado só para esse retorno. O número é lido aqui, sem IA
(a IA nunca recebe telefone: SPEC, seção 7, item 8), e vai para a passagem.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Final

from app.domain.phones import InvalidPhoneError, to_e164

RETURN_HERE_CHANNELS: Final = frozenset({"whatsapp"})
"""Canais em que o corretor alcança o cliente pela própria conversa."""
PURPOSE: Final = "retorno do corretor ao atendimento solicitado"

_CANDIDATE = re.compile(r"\+?\(?\d[\d\s().\-]{6,20}\d")
_MIN_DIGITS: Final = 8
MOBILE_DIGITS: Final = 9
LANDLINE_DIGITS: Final = 8
_DECLINE: Final = (
    "nao quero passar", "nao quero informar", "nao quero dar", "prefiro nao", "nao vou passar",
    "nao vou informar", "nao tenho whatsapp", "nao tenho telefone", "sem telefone",
    "nao precisa", "dispenso", "por aqui mesmo", "so por aqui",
)  # fmt: skip

# Frases dos nossos próprios textos que prometem retorno pela conversa → versão sem a promessa.
# Lista fechada e testada (tests/unit/domain/test_callback.py): nenhum texto de passagem sai
# com "por aqui" num canal sem retorno.
_WITHOUT_RETURN: Final = (
    (", que continua o atendimento por aqui.", "."),
    (" Um corretor vai continuar a conversa com você por aqui.",
     " Um corretor vai continuar o atendimento."),
    (", que continua por aqui.", "."),
    (" e continua por aqui.", "."),
    ("um corretor continua a conversa por aqui assim que o plantão começar.",
     "um corretor continua o atendimento assim que o plantão começar."),
    ("um corretor responde por aqui assim que assumir.",
     "um corretor fala com você assim que assumir."),
    ("um corretor vai confirmar com você por aqui.", "um corretor vai confirmar com você."),
    ("Seu pedido está com um corretor, que responde por aqui.", "Seu pedido está com um corretor."),
    ("um deles vai falar com você em breve, por aqui.", "um deles vai falar com você em breve."),
)  # fmt: skip


def returns_here(channel: str | None) -> bool:
    """O corretor consegue continuar pela conversa? Sem canal conhecido (simulador): sim."""
    return channel is None or channel in RETURN_HERE_CHANNELS


def without_return_here(text: str) -> str:
    for promise, plain in _WITHOUT_RETURN:
        text = text.replace(promise, plain)
    return text


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def find_phone(text: str) -> str | None:
    """Primeiro telefone válido do texto, em E.164 (`+5511988887777`); `None` sem nenhum."""
    for match in _CANDIDATE.finditer(text):
        raw = match.group(0)
        if len(re.sub(r"\D", "", raw)) < _MIN_DIGITS:
            continue
        try:
            phone = to_e164(raw)
        except InvalidPhoneError:
            continue
        if _plausible(phone):
            return phone
    return None


def _plausible(phone: str) -> bool:
    """Brasil: celular com 9 dígitos começa com 9; fixo com 8 começa com 2 a 5 (assim um CPF
    digitado não vira telefone). Número estrangeiro (`+` e outro DDI) passa como veio."""
    if not phone.startswith("+55"):
        return True
    local = phone[5:]
    mobile = len(local) == MOBILE_DIGITS and local[0] == "9"
    return mobile or (len(local) == LANDLINE_DIGITS and local[0] in "2345")


def looks_like_phone_attempt(text: str) -> bool:
    """Muitos dígitos sem telefone válido (faltou o DDD, sobrou dígito): pede de novo."""
    return find_phone(text) is None and len(re.sub(r"\D", "", text)) >= _MIN_DIGITS


def declines(text: str) -> bool:
    folded = _fold(text)
    return any(cue in folded for cue in _DECLINE)
