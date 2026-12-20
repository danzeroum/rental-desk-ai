"""Webhook de pagamento da cobrança oficial do Tenant Zero (D130).

`POST /webhooks/cobranca` com o corpo JSON assinado:

- `X-Cobranca-Timestamp`: segundos Unix do envio (tolerância de 5 minutos, contra reenvio);
- `X-Cobranca-Assinatura`: `sha256=<hex>` do HMAC-SHA256 de `"{timestamp}." + corpo bruto`
  com `COBRANCA_WEBHOOK_SECRET`.

Corpo: `evento_id`, `tipo` (`pagamento_confirmado` | `cobranca_expirada` |
`cobranca_cancelada`), `referencia` (`{tenant}.{pedido}`, que o próprio sistema mandou ao
criar a cobrança), `id_externo` e `valor_centavos`. Sem segredo configurado, tudo é recusado.
Idempotente: a mesma confirmação reenviada responde `ja_processado` sem efeito.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from typing import Any, Final

from fastapi import APIRouter, HTTPException, Request, status

from app.core.config import Settings
from app.core.logging import get_logger
from app.workers.checkout import ResultadoEvento, TipoEvento, ler_referencia
from app.workers.comercial import ComercialService

MAX_BODY_BYTES: Final = 64_000
TOLERANCIA_SEGUNDOS: Final = 300

router = APIRouter(prefix="/webhooks/cobranca", tags=["webhook"])
log = get_logger(__name__)


def assinatura_valida(segredo: str, timestamp: str, corpo: bytes, cabecalho: str | None) -> bool:
    if not segredo or not cabecalho or not cabecalho.startswith("sha256="):
        return False
    esperado = hmac.new(segredo.encode(), timestamp.encode() + b"." + corpo, hashlib.sha256)
    return hmac.compare_digest(esperado.hexdigest(), cabecalho.removeprefix("sha256="))


def _no_prazo(timestamp: str, agora: float) -> bool:
    try:
        return abs(agora - int(timestamp)) <= TOLERANCIA_SEGUNDOS
    except ValueError:
        return False


def _campos(payload: Any) -> tuple[TipoEvento, str, str, str | None, int | None]:
    if not isinstance(payload, dict):
        raise ValueError("corpo precisa ser objeto JSON")
    tipo = TipoEvento(str(payload.get("tipo", "")))
    evento_id = str(payload.get("evento_id") or "")
    ref = str(payload.get("referencia") or "")
    externo = payload.get("id_externo")
    valor = payload.get("valor_centavos")
    if not evento_id or len(evento_id) > 80 or len(ref) > 80:  # noqa: PLR2004
        raise ValueError("evento_id ou referencia inválidos")
    if valor is not None and (not isinstance(valor, int) or isinstance(valor, bool)):
        raise ValueError("valor_centavos precisa ser inteiro")
    return tipo, evento_id, ref, (str(externo)[:80] if externo else None), valor


@router.post("")
async def receber(request: Request) -> dict[str, str]:
    settings: Settings = request.app.state.settings
    corpo = await request.body()
    if len(corpo) > MAX_BODY_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "corpo grande demais")
    segredo = settings.cobranca_webhook_secret
    timestamp = request.headers.get("x-cobranca-timestamp", "")
    if not assinatura_valida(
        segredo.get_secret_value() if segredo else "", timestamp, corpo,
        request.headers.get("x-cobranca-assinatura"),
    ):  # fmt: skip
        log.warning("cobranca_webhook_assinatura_invalida", bytes=len(corpo))
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "assinatura inválida")
    if not _no_prazo(timestamp, time.time()):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "fora da janela de tempo")
    try:
        tipo, evento_id, ref, externo, valor = _campos(json.loads(corpo))
    except ValueError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "corpo inválido") from None
    ids = ler_referencia(ref)
    if ids is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "referência inválida")
    comercial: ComercialService = request.app.state.comercial
    aplicado = await comercial.pagamento(
        ids[0], ids[1], tipo=tipo, evento_id=evento_id, id_externo=externo,
        valor_centavos=valor,
    )  # fmt: skip
    if aplicado.resultado is ResultadoEvento.DIVERGENTE:
        raise HTTPException(status.HTTP_409_CONFLICT, "evento diverge do pedido")
    return {"status": aplicado.resultado.value}
