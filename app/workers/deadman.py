"""Dead-man ping dos ciclos de retencao e cota (Alerta 3).

Cada ciclo termina com um ping para uma URL de monitoramento configuravel. Sem URL
configurada o comportamento e no-op silencioso. Falha de rede nunca derruba o ciclo ja
concluido: vira log estruturado (fail-open) e o retorno do trabalho permanece intacto.
"""

from __future__ import annotations

import asyncio
import json
import urllib.request
from datetime import UTC, datetime

from structlog import get_logger

from app.core.config import get_settings

log = get_logger()


def _post(url: str, token: str, tipo: str) -> None:
    """Envio sincrono do ping (chamado fora da event loop via asyncio.to_thread)."""
    if not url.startswith(("http://", "https://")):
        raise ValueError("URL do dead-man deve usar http(s)")
    payload = json.dumps({"tipo": tipo, "quando": datetime.now(UTC).isoformat()}).encode("utf-8")
    request = urllib.request.Request(  # noqa: S310 -- esquema validado acima
        url,
        data=payload,
        method="POST",
        headers={"Content-Type": "application/json", "X-Ping-Token": token},
    )
    with urllib.request.urlopen(request, timeout=15) as response:  # noqa: S310 -- esquema validado; # nosec B310
        response.read(64)


async def alertar_deadman(tipo: str) -> None:
    """Ping apos conclusao bem-sucedida; falha aberta e nunca bloqueia o trabalho."""
    try:
        settings = get_settings()
        urls = {
            "retention": settings.deadman_ping_retention_url,
            "weekly_pilots": settings.deadman_ping_weekly_pilots_url,
        }
        url = urls.get(tipo, "")
        if not url:
            return
        token = (
            settings.deadman_ping_token.get_secret_value()
            if settings.deadman_ping_token is not None
            else ""
        )
        await asyncio.to_thread(_post, url, token, tipo)
    except Exception as exc:
        log.warning("deadman_ping_falhou", tipo=tipo, erro=type(exc).__name__)
