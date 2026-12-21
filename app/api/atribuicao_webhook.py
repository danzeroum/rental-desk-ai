"""Webhook assinado da ponte com o `assistente-certo-turismo` (D136).

`POST /api/webhooks/atribuicao-turismo`, corpo JSON `AtribuicaoTurismoV1` (Zero-PII,
`extra="forbid"`), assinado como o webhook de cobrança (D130):

- `X-Atribuicao-Timestamp`: segundos Unix do envio (janela de 5 minutos, contra reenvio);
- `X-Atribuicao-Assinatura`: `sha256=<hex>` do HMAC-SHA256 de `"{timestamp}." + corpo bruto`
  com `ATRIBUICAO_TURISMO_WEBHOOK_SECRET`. Sem segredo configurado, tudo é recusado.

Respostas: 200 `aplicado` | `ja_processado` (idempotente pelo `event_id`), 400 corpo fora do
contrato, 401 assinatura ou janela, 404 placement/vínculo desconhecido, 413 corpo grande.
O corpo recusado nunca vai para log; só o tamanho e o motivo.
"""

from __future__ import annotations

import time
from datetime import UTC, datetime
from typing import Final

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import ValidationError

from app.core.config import Settings
from app.core.logging import get_logger
from app.core.webhook_hmac import assinatura_valida, no_prazo
from app.domain import atribuicao
from app.workers import atribuicao as wa

MAX_BODY_BYTES: Final = 8_000

router = APIRouter(prefix="/api/webhooks/atribuicao-turismo", tags=["webhook"])
log = get_logger(__name__)


def _segredo(settings: Settings) -> str:
    segredo = settings.atribuicao_turismo_webhook_secret
    return segredo.get_secret_value() if segredo else ""


@router.post("")
async def receber(request: Request) -> dict[str, str]:
    settings: Settings = request.app.state.settings
    corpo = await request.body()
    if len(corpo) > MAX_BODY_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "corpo grande demais")
    timestamp = request.headers.get("x-atribuicao-timestamp", "")
    if not assinatura_valida(
        _segredo(settings), timestamp, corpo, request.headers.get("x-atribuicao-assinatura")
    ):
        log.warning("atribuicao_webhook_assinatura_invalida", bytes=len(corpo))
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "assinatura inválida")
    if not no_prazo(timestamp, time.time()):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "fora da janela de tempo")
    try:
        evento = atribuicao.AtribuicaoTurismoV1.model_validate_json(corpo)
    except ValidationError:
        log.warning("atribuicao_webhook_corpo_invalido", bytes=len(corpo))
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "corpo fora do contrato") from None
    if atribuicao.no_futuro(evento, datetime.now(UTC)):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "occurred_at no futuro")
    aplicado = await wa.registrar(request.app.state.sessions, evento)
    if aplicado.resultado is wa.Resultado.DESCONHECIDO:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "placement ou vínculo desconhecido")
    return {"status": aplicado.resultado.value}
