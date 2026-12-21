"""Assinatura HMAC-SHA256 dos webhooks de entrada (cobrança D130, atribuição D136).

O emissor assina `"{timestamp}." + corpo bruto` com o segredo do webhook e manda
`sha256=<hex>`. A comparação é sempre em tempo constante (`hmac.compare_digest`) e o
timestamp (segundos Unix) só vale numa janela de 5 minutos, contra reenvio.
"""

from __future__ import annotations

import hashlib
import hmac
from typing import Final

TOLERANCIA_SEGUNDOS: Final = 300
PREFIXO: Final = "sha256="


def assinar(segredo: str, timestamp: str, corpo: bytes) -> str:
    """Cabeçalho de assinatura que o emissor manda (usado também na documentação e nos testes)."""
    digest = hmac.new(segredo.encode(), timestamp.encode() + b"." + corpo, hashlib.sha256)
    return PREFIXO + digest.hexdigest()


def assinatura_valida(segredo: str, timestamp: str, corpo: bytes, cabecalho: str | None) -> bool:
    if not segredo or not cabecalho or not cabecalho.startswith(PREFIXO):
        return False
    return hmac.compare_digest(assinar(segredo, timestamp, corpo), cabecalho)


def no_prazo(timestamp: str, agora: float, tolerancia: int = TOLERANCIA_SEGUNDOS) -> bool:
    try:
        return abs(agora - int(timestamp)) <= tolerancia
    except ValueError:
        return False
