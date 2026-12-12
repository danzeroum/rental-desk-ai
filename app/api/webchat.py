"""API pública do chat do site (D082), chamada pelo `webchat.js` embutido no site da imobiliária.

Mesmo caminho do WhatsApp e do Telegram: a mensagem é gravada de forma idempotente, passa pelo
debounce de mensagens picadas, pelo limite anti-abuso por conversa (RF20) e pela cota da
imobiliária (D066), e o worker responde; a resposta gravada pelo `responder` (com `audit_log`)
é o que o navegador busca aqui, por consulta periódica.

- `POST /api/webchat/{chave}/sessao`: abre uma sessão do visitante (token aleatório; no banco
  fica só o hash). Também devolve o nome do assistente e o link do aviso de privacidade.
- `POST /api/webchat/{chave}/mensagens`: envia uma mensagem (cabeçalho `X-Webchat-Sessao`).
- `GET  /api/webchat/{chave}/mensagens?depois=<cursor>`: mensagens novas da conversa.

Proteções: a chave pública endereça o canal (nunca o id interno da imobiliária); só origens da
lista do painel são aceitas (CORS por canal, sem `*`); limites por IP (hash, nunca o IP cru)
para abrir sessão e para enviar; corpo pequeno; texto limpo e cortado.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Final

from fastapi import APIRouter, Request, status
from fastapi.responses import JSONResponse, Response
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.media_storage import MediaStorageError
from app.adapters.whatsapp_webhook import InboundMessage
from app.api.media_http import image_response
from app.core.logging import bind_context, get_logger
from app.core.rls import tenant_session
from app.domain import webchat
from app.domain.lifecycle import OUT_OF_SERVICE
from app.domain.media import PURGED_NOTICE
from app.models import (
    Contact,
    Conversation,
    ConversationMedia,
    Message,
    PrivacyNotice,
    Tenant,
    TenantChannel,
)
from app.models.enums import Direction, MessageKind
from app.workers.channels import WEB, WebChannel, route_web_tenant, web_channel
from app.workers.ingest import ChannelContact, ingest_channel_message
from app.workers.pipeline import privacy_url

router = APIRouter(prefix="/api/webchat", tags=["webchat"])
log = get_logger(__name__)

SESSION_HEADER: Final = "x-webchat-sessao"
MAX_BODY_BYTES: Final = 8_000
PAGE_SIZE: Final = 50
SESSION_KEY: Final = "rd:webchat:sess:{visitor}"
IP_KEY: Final = "rd:webchat:ip:{kind}:{ip}:{window}"
CORS_MAX_AGE: Final = "600"
UNAVAILABLE: Final = "O chat está indisponível no momento."
ACTIONS: Final = frozenset({"sessao", "mensagens"})


def _json(
    payload: dict[str, Any], status_code: int = 200, origin: str | None = None
) -> JSONResponse:
    response = JSONResponse(payload, status_code=status_code)
    if origin is not None:
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Vary"] = "Origin"
    return response


def _error(status_code: int, message: str, origin: str | None = None) -> JSONResponse:
    return _json({"erro": message}, status_code, origin)


@dataclass(frozen=True)
class _Channel:
    tenant_id: uuid.UUID
    channel: WebChannel
    origin: str


async def _resolve(request: Request, key: str) -> _Channel | JSONResponse:
    """Chave → imobiliária → canal (sob RLS) → origem conferida. Erro já vem pronto."""
    origin = request.headers.get("origin")
    sessions = request.app.state.sessions
    tenant_id = await route_web_tenant(sessions, key)
    if tenant_id is None:
        return _error(status.HTTP_404_NOT_FOUND, "canal desconhecido")
    bind_context(tenant_id=str(tenant_id))
    async with tenant_session(sessions, tenant_id) as session:
        channel = await web_channel(session, key)
        tenant_status = await session.scalar(select(Tenant.status).where(Tenant.id == tenant_id))
    if channel is None:
        return _error(status.HTTP_404_NOT_FOUND, "canal desconhecido")
    if origin is None or not webchat.origin_allowed(origin, channel.allowed_origins):
        log.info("webchat_origem_recusada", tem_origem=origin is not None)
        return _error(status.HTTP_403_FORBIDDEN, "site não autorizado para este chat")
    if not channel.enabled or tenant_status in OUT_OF_SERVICE:  # D084/D097: suspensa ou arquivada
        return _error(status.HTTP_503_SERVICE_UNAVAILABLE, UNAVAILABLE, origin)
    return _Channel(tenant_id, channel, origin.lower().rstrip("/"))


def _ip_hash(request: Request) -> str:
    """O IP só entra na chave do Redis como hash curto (nada de IP cru em lugar nenhum)."""
    ip = request.client.host if request.client else "desconhecido"
    return hashlib.sha256(ip.encode()).hexdigest()[:16]


async def _ip_allowed(request: Request, kind: str, limit: int, window_seconds: int) -> bool:
    """Janela fixa por IP no Redis (INCR + EXPIRE)."""
    window = int(datetime.now(UTC).timestamp()) // window_seconds
    key = IP_KEY.format(kind=kind, ip=_ip_hash(request), window=window)
    redis = request.app.state.redis
    count = int(await redis.incr(key))
    if count == 1:
        await redis.expire(key, window_seconds)
    return count <= limit


async def _visitor(request: Request, resolved: _Channel) -> str | None:
    """Sessão válida deste canal → id do visitante (hash); `None` se ausente ou vencida."""
    token = request.headers.get(SESSION_HEADER)
    if not webchat.valid_session(token):
        return None
    visitor = webchat.visitor_id(token or "")
    redis = request.app.state.redis
    key = SESSION_KEY.format(visitor=visitor)
    stored = await redis.get(key)
    stored_text = stored.decode() if isinstance(stored, bytes) else stored
    if stored_text != str(resolved.channel.id):
        return None
    ttl = timedelta(days=request.app.state.settings.webchat_session_ttl_days)
    await redis.expire(key, int(ttl.total_seconds()))
    return visitor


async def _body(request: Request) -> dict[str, Any] | None:
    body = await request.body()
    if len(body) > MAX_BODY_BYTES:
        return None
    try:
        payload = json.loads(body or b"{}")
    except ValueError:
        return None
    return payload if isinstance(payload, dict) else None


@router.options("/{key}/{action}")
async def preflight(request: Request, key: str, action: str) -> Response:
    """CORS: só origens da lista do canal; métodos e cabeçalhos mínimos."""
    if action not in ACTIONS:
        return _error(status.HTTP_404_NOT_FOUND, "endereço desconhecido")
    return await _preflight(request, key)


@router.options("/{key}/midias/{media_id}")
async def preflight_media(request: Request, key: str, media_id: str) -> Response:
    return await _preflight(request, key)


async def _preflight(request: Request, key: str) -> Response:
    resolved = await _resolve(request, key)
    if (
        isinstance(resolved, JSONResponse)
        and resolved.status_code != status.HTTP_503_SERVICE_UNAVAILABLE
    ):
        return resolved
    origin = str(request.headers.get("origin", "")).lower().rstrip("/")
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    response.headers.update({
        "Access-Control-Allow-Origin": origin,
        "Access-Control-Allow-Methods": "GET, POST",
        "Access-Control-Allow-Headers": "Content-Type, X-Webchat-Sessao",
        "Access-Control-Max-Age": CORS_MAX_AGE,
        "Vary": "Origin",
    })  # fmt: skip
    return response


async def _intro(request: Request, tenant_id: uuid.UUID) -> dict[str, str]:
    async with tenant_session(request.app.state.sessions, tenant_id) as session:
        tenant = await session.get(Tenant, tenant_id)
        version = await session.scalar(
            select(PrivacyNotice.version).order_by(PrivacyNotice.version.desc()).limit(1)
        )
    if tenant is None:  # pragma: no cover - rota aponta para imobiliária existente (FK)
        return {}
    base = request.app.state.settings.public_base_url
    return {
        "imobiliaria": tenant.name,
        "assistente": tenant.assistant_name,
        "privacidade": privacy_url(base, tenant.slug, version),
    }


@router.post("/{key}/sessao")
async def open_session(request: Request, key: str) -> Response:
    resolved = await _resolve(request, key)
    if isinstance(resolved, JSONResponse):
        return resolved
    settings = request.app.state.settings
    if not await _ip_allowed(request, "sessao", settings.webchat_sessions_per_ip_per_hour, 3600):
        log.warning("webchat_limite_sessoes")
        return _error(429, "Muitas conversas abertas daqui. Tente mais tarde.", resolved.origin)
    token = webchat.new_session_token()
    ttl = timedelta(days=settings.webchat_session_ttl_days)
    await request.app.state.redis.set(
        SESSION_KEY.format(visitor=webchat.visitor_id(token)),
        str(resolved.channel.id),
        ex=int(ttl.total_seconds()),
    )
    intro = await _intro(request, resolved.tenant_id)
    return _json({"sessao": token, **intro}, status.HTTP_201_CREATED, resolved.origin)


@router.post("/{key}/mensagens")
async def send_message(request: Request, key: str) -> Response:
    resolved = await _resolve(request, key)
    if isinstance(resolved, JSONResponse):
        return resolved
    visitor = await _visitor(request, resolved)
    if visitor is None:
        return _error(status.HTTP_401_UNAUTHORIZED, "sessão expirada", resolved.origin)
    settings = request.app.state.settings
    if not await _ip_allowed(request, "msg", settings.webchat_messages_per_ip_per_minute, 60):
        log.warning("webchat_limite_mensagens")
        return _error(429, "Muitas mensagens seguidas. Aguarde um pouco.", resolved.origin)
    payload = await _body(request)
    if payload is None:
        return _error(status.HTTP_400_BAD_REQUEST, "pedido inválido", resolved.origin)
    text = webchat.clean_text(str(payload.get("texto") or ""))
    if not text:
        return _error(status.HTTP_400_BAD_REQUEST, "mensagem vazia", resolved.origin)
    client_id = str(payload.get("id") or "")
    if not webchat.CLIENT_ID_FORMAT.match(client_id):
        client_id = str(uuid.uuid4())
    now = datetime.now(UTC)
    channel_id = resolved.channel.id
    message = InboundMessage(
        phone_number_id=WEB, wa_id="", kind=MessageKind.TEXT, timestamp=now, text=text,
        external_id=f"web:{channel_id}:{visitor[:16]}:{client_id}",
    )  # fmt: skip
    result = await ingest_channel_message(
        message, ChannelContact(WEB, channel_id, visitor), tenant_id=resolved.tenant_id,
        sessions=request.app.state.sessions, queue=request.app.state.queue, now=now,
    )  # fmt: skip
    async with tenant_session(request.app.state.sessions, resolved.tenant_id) as session:
        await session.execute(
            update(TenantChannel).where(TenantChannel.id == channel_id).values(last_inbound_at=now)
        )
    state = "duplicada" if result.duplicates else "recebida"
    return _json({"status": state}, status.HTTP_202_ACCEPTED, resolved.origin)


def _cursor(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


@router.get("/{key}/mensagens")
async def list_messages(request: Request, key: str, depois: str | None = None) -> Response:
    resolved = await _resolve(request, key)
    if isinstance(resolved, JSONResponse):
        return resolved
    visitor = await _visitor(request, resolved)
    if visitor is None:
        return _error(status.HTTP_401_UNAUTHORIZED, "sessão expirada", resolved.origin)
    after = _cursor(depois)
    if depois and after is None:
        return _error(status.HTTP_400_BAD_REQUEST, "cursor inválido", resolved.origin)
    async with tenant_session(request.app.state.sessions, resolved.tenant_id) as session:
        rows, waiting = await _conversation(session, resolved.channel.id, visitor, after)
        images = await _images(session, [m.id for m in rows])
    items = [
        {
            "id": str(m.id),
            "de": "voce" if m.direction == Direction.INBOUND else "imobiliaria",
            "texto": m.body or "",
            "em": m.created_at.isoformat(),
            "imagem": _image_item(images.get(m.id)),
        }
        for m in rows
    ]
    cursor = items[-1]["em"] if items else (after.isoformat() if after else None)
    return _json(
        {"mensagens": items, "cursor": cursor, "aguardando": waiting}, origin=resolved.origin
    )


async def _conversation(
    session: AsyncSession, channel_id: uuid.UUID, visitor: str, after: datetime | None
) -> tuple[list[Message], bool]:
    """Mensagens da conversa mais recente do visitante (as duas direções, em ordem) e se há
    mensagem dele ainda sem resposta (o widget mostra "digitando…")."""
    conversation_id = await session.scalar(
        select(Conversation.id)
        .join(Contact, Contact.id == Conversation.contact_id)
        .where(Contact.channel_id == channel_id, Contact.external_user_id == visitor)
        .order_by(Conversation.created_at.desc())
        .limit(1)
    )
    if conversation_id is None:
        return [], False
    query = (
        select(Message)
        .where(
            Message.conversation_id == conversation_id,
            Message.body.is_not(None),
            (Message.delivery_status.is_(None)) | (Message.delivery_status != "failed"),
        )
        .order_by(Message.created_at)
        .limit(PAGE_SIZE)
    )
    if after is not None:
        query = query.where(Message.created_at > after)
    rows: list[Message] = list((await session.scalars(query)).all())
    waiting = await session.scalar(
        select(Message.id)
        .where(
            Message.conversation_id == conversation_id,
            Message.direction == Direction.INBOUND,
            Message.processed_at.is_(None),
        )
        .limit(1)
    )
    return rows, waiting is not None


# --- Imagens da equipe (D101) --------------------------------------------------------------------


def _image_item(record: ConversationMedia | None) -> dict[str, Any] | None:
    """Caminho relativo ao endereço do canal; o widget busca com a sessão no cabeçalho."""
    if record is None:
        return None
    return {"caminho": f"/midias/{record.id}", "expirada": record.purged_at is not None}


async def _images(
    session: AsyncSession, message_ids: list[uuid.UUID]
) -> dict[uuid.UUID, ConversationMedia]:
    if not message_ids:
        return {}
    rows = await session.scalars(
        select(ConversationMedia).where(ConversationMedia.message_id.in_(message_ids))
    )
    return {row.message_id: row for row in rows}


@router.get("/{key}/midias/{media_id}")
async def media_file(request: Request, key: str, media_id: str) -> Response:
    """A imagem só para o visitante dono da conversa (sessão do widget + RLS), sem cache.

    O id chega como texto: chave e origem são conferidas antes de qualquer validação
    do caminho, para que um 422 nunca responda a uma origem não autorizada.
    """
    resolved = await _resolve(request, key)
    if isinstance(resolved, JSONResponse):
        return resolved
    visitor = await _visitor(request, resolved)
    if visitor is None:
        return _error(status.HTTP_401_UNAUTHORIZED, "sessão expirada", resolved.origin)
    record = await _visitor_media(request, resolved, visitor, media_id)
    if record is None:
        return _error(status.HTTP_404_NOT_FOUND, "imagem não encontrada", resolved.origin)
    if record.purged_at is not None:
        return _error(status.HTTP_410_GONE, PURGED_NOTICE, resolved.origin)
    try:
        content = await request.app.state.media.load(resolved.tenant_id, record.storage_key)
    except MediaStorageError:
        return _error(status.HTTP_404_NOT_FOUND, "imagem não encontrada", resolved.origin)
    response = image_response(content, record.mime_type)
    response.headers["Access-Control-Allow-Origin"] = resolved.origin
    response.headers["Vary"] = "Origin"
    response.headers["Cross-Origin-Resource-Policy"] = "cross-origin"
    return response


async def _visitor_media(
    request: Request, resolved: _Channel, visitor: str, media_id: str
) -> ConversationMedia | None:
    """A mídia da conversa deste visitante; id inválido conta como inexistente (404)."""
    try:
        media_uuid = uuid.UUID(media_id)
    except ValueError:
        return None
    async with tenant_session(request.app.state.sessions, resolved.tenant_id) as session:
        return await session.scalar(
            select(ConversationMedia)
            .join(Conversation, Conversation.id == ConversationMedia.conversation_id)
            .join(Contact, Contact.id == Conversation.contact_id)
            .where(
                ConversationMedia.id == media_uuid,
                Contact.channel_id == resolved.channel.id,
                Contact.external_user_id == visitor,
            )
        )
