"""Canal Telegram (Bot API oficial) — entrada pelo webhook, saída por `sendMessage` (D061).

O token do bot fica cifrado no banco (`tenant_channel`) e só passa por aqui já decifrado; ele
faz parte da URL da Bot API, então nenhum erro, log ou exceção daqui leva a URL ou o token.
"""

from __future__ import annotations

import asyncio
import hmac
import html
import re
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Final, Protocol

import httpx2

from app.adapters.whatsapp import RETRYABLE_STATUS, GatewayError
from app.core.logging import get_logger
from app.core.masking import mask_pii

log = get_logger(__name__)

API_BASE_URL: Final = "https://api.telegram.org"
TIMEOUT_SECONDS: Final = 15.0
MAX_ATTEMPTS: Final = 3
MAX_TEXT: Final = 4096
TELEGRAM_CAPTION_LIMIT: Final = 1024
"""Limite do Telegram por mensagem; texto maior vai em partes."""
MAX_SECRET: Final = 256
START_COMMAND: Final = "/start"
UNSUPPORTED_KINDS: Final = (
    "voice", "audio", "photo", "video", "video_note", "document", "sticker", "location",
    "contact",
)  # fmt: skip
ALLOWED_UPDATES: Final = ("message",)
MAX_PHOTO_BYTES: Final = 5 * 1024 * 1024
"""D102: foto recebida acima disto nem é baixada (o mesmo teto da imagem enviada)."""
MAX_FILE_PATH: Final = 300

Sleep = Callable[[float], Awaitable[None]]


# --- Entrada ------------------------------------------------------------------------


@dataclass(frozen=True)
class TelegramUpdate:
    """Mensagem de chat privado, já normalizada para o modelo interno."""

    update_id: int
    chat_id: int = field(repr=False)
    message_id: int
    timestamp: datetime
    text: str | None = field(default=None, repr=False)
    first_name: str | None = field(default=None, repr=False)
    username: str | None = field(default=None, repr=False)
    """Lido do Telegram, mas não guardado (só o primeiro nome vira `profile_name`)."""
    unsupported: str | None = None
    """Tipo que o assistente não lê (foto, voz…): responde pedindo texto."""
    photo_file_id: str | None = field(default=None, repr=False)
    """D102: a maior versão da foto que cabe em 5 MB; a legenda vem em `text`."""


def _int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _photo_file_id(photo: Any) -> str | None:
    """A maior versão da foto (`PhotoSize`) dentro do teto; sem tamanho informado, a última."""
    if not isinstance(photo, list):
        return None
    sizes = [p for p in photo if isinstance(p, Mapping) and isinstance(p.get("file_id"), str)]
    fitting = [p for p in sizes if (_int(p.get("file_size")) or 0) <= MAX_PHOTO_BYTES]
    if not fitting:
        return None
    best = max(fitting, key=lambda p: (_int(p.get("width")) or 0) * (_int(p.get("height")) or 0))
    return str(best["file_id"])


def parse_update(payload: Mapping[str, Any]) -> TelegramUpdate | None:
    """Só `message` de chat privado com remetente humano; o resto (grupos, canais, edições,
    bots) é ignorado. `/start` (com ou sem parâmetro) chega como `/start`: o motor responde as
    boas-vindas e o aviso de privacidade sem IA e sem mexer no pedido (D062)."""
    message = payload.get("message")
    update_id = _int(payload.get("update_id"))
    if not isinstance(message, Mapping) or update_id is None:
        return None
    chat = message.get("chat") or {}
    sender = message.get("from") or {}
    chat_id, message_id, date = (
        _int(chat.get("id")),
        _int(message.get("message_id")),
        _int(message.get("date")),
    )
    if chat.get("type") != "private" or sender.get("is_bot") is True:
        return None
    if chat_id is None or message_id is None or date is None:
        return None
    text = message.get("text")
    if text is None and "photo" in message:
        text = message.get("caption")
    text = text.replace("\x00", "").strip() if isinstance(text, str) else None
    if text and text.split("@", 1)[0].split(" ", 1)[0].lower() == START_COMMAND:
        text = START_COMMAND  # sem parâmetro (link de convite): o motor dá as boas-vindas, D062
    unsupported = None if text else next((k for k in UNSUPPORTED_KINDS if k in message), "other")
    photo_file_id = _photo_file_id(message.get("photo"))
    first_name = sender.get("first_name")
    username = sender.get("username")
    return TelegramUpdate(
        update_id=update_id, chat_id=chat_id, message_id=message_id,
        timestamp=datetime.fromtimestamp(date, tz=UTC), text=text or None,
        first_name=first_name[:120] if isinstance(first_name, str) else None,
        username=username if isinstance(username, str) else None, unsupported=unsupported,
        photo_file_id=photo_file_id,
    )  # fmt: skip


def secret_matches(expected: str | None, received: str | None) -> bool:
    """Cabeçalho `X-Telegram-Bot-Api-Secret-Token`, em tempo constante."""
    if not expected or not received or len(received) > MAX_SECRET:
        return False
    return hmac.compare_digest(expected.encode(), received.encode())


def parse_chat_ids(raw: str) -> list[int]:
    """ "123, -456" → [123, -456]. Valor que não é número levanta `ValueError` com o trecho."""
    ids: list[int] = []
    for part in re.split(r"[,;\s]+", raw.strip()):
        if not part:
            continue
        if not re.fullmatch(r"-?\d{1,20}", part):
            raise ValueError(f"chat id inválido: {part[:20]!r}")
        ids.append(int(part))
    return list(dict.fromkeys(ids))


def chat_allowed(config: Mapping[str, Any], chat_id: int) -> bool:
    """Piloto: com `allowed_chat_ids` preenchido, só esses chats recebem resposta."""
    allowed = config.get("allowed_chat_ids") or []
    return not allowed or chat_id in {int(x) for x in allowed}


def external_id(route_id: object, chat_id: int, message_id: int) -> str:
    """Chave de idempotência da mensagem recebida (única por imobiliária, D057/RF01)."""
    return f"telegram:{route_id}:{chat_id}:{message_id}"


def outbound_id(route_id: object, chat_id: int, message_id: int) -> str:
    return f"telegram-out:{route_id}:{chat_id}:{message_id}"


# --- Saída: formatação ----------------------------------------------------------------

_BOLD: Final = re.compile(r"\*([^*\n]{1,200})\*")


def to_html(text: str) -> str:
    """Textos do assistente usam `*negrito*` (formato do WhatsApp). No Telegram vão como HTML:
    tudo é escapado e só os pares de `*` viram <b>; asterisco solto fica como texto, então
    nenhum caractere do cadastro quebra a formatação."""
    return _BOLD.sub(lambda m: f"<b>{m.group(1)}</b>", html.escape(text, quote=False))


def split_text(text: str, limit: int = MAX_TEXT) -> list[str]:
    """Partes de até `limit` caracteres, cortando em parágrafo ou linha quando dá."""
    parts: list[str] = []
    rest = text
    while len(rest) > limit:
        cut = max(rest.rfind("\n\n", 0, limit), rest.rfind("\n", 0, limit))
        cut = cut if cut > 0 else limit
        parts.append(rest[:cut].rstrip())
        rest = rest[cut:].lstrip("\n")
    return [*parts, rest] if rest else parts


def chunks_html(text: str) -> list[str]:
    """Corta o texto original e só depois converte: uma tag nunca fica partida."""
    return [to_html(part) for part in split_text(text, MAX_TEXT - 200)]


# --- Saída: Bot API -------------------------------------------------------------------


@dataclass(frozen=True)
class BotInfo:
    id: int
    username: str

    @property
    def link(self) -> str:
        return f"https://t.me/{self.username}"


class TelegramGateway(Protocol):
    async def get_me(self, token: str) -> BotInfo: ...

    async def set_webhook(self, token: str, url: str, secret: str) -> None: ...

    async def delete_webhook(self, token: str) -> None: ...

    async def send_message(self, token: str, chat_id: int, text: str) -> int:
        """Envia (em partes, se preciso) e devolve o `message_id` da última parte."""
        ...

    async def send_photo(
        self, token: str, chat_id: int, content: bytes, mime_type: str, caption: str | None
    ) -> int:
        """D101: foto (já sem metadados) com legenda opcional; devolve o `message_id`."""
        ...

    async def download_file(self, token: str, file_id: str) -> bytes:
        """D102: os bytes de um arquivo recebido (`getFile` + download), até 5 MB."""
        ...


def _description(response: httpx2.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return ""
    text = body.get("description") if isinstance(body, dict) else None
    return mask_pii(str(text))[:160] if text else ""


class BotApiGateway:
    def __init__(
        self,
        *,
        base_url: str = API_BASE_URL,
        transport: httpx2.AsyncBaseTransport | None = None,
        sleep: Sleep = asyncio.sleep,
        timeout: float = TIMEOUT_SECONDS,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._transport, self._sleep, self._timeout = transport, sleep, timeout

    async def _call(
        self, token: str, method: str, payload: dict[str, Any],
        files: dict[str, tuple[str, bytes, str]] | None = None,
    ) -> Any:  # fmt: skip
        delay = 0.5
        url = f"{self._base_url}/bot{token}/{method}"
        for attempt in range(1, MAX_ATTEMPTS + 1):
            error = await self._attempt(url, method, payload, files)
            if isinstance(error, GatewayError):
                log.warning(
                    "telegram_api_erro", method=method, attempt=attempt, status=error.status,
                    retryable=error.retryable, motivo=str(error),
                )  # fmt: skip
                if not error.retryable or attempt == MAX_ATTEMPTS:
                    raise error
                await self._sleep(delay)
                delay *= 2
                continue
            return error
        raise GatewayError("tentativas esgotadas", retryable=True)  # pragma: no cover

    async def _attempt(
        self, url: str, method: str, payload: dict[str, Any],
        files: dict[str, tuple[str, bytes, str]] | None = None,
    ) -> Any:  # fmt: skip
        """Resultado da Bot API, ou o `GatewayError` (nunca com a URL, que leva o token).
        Com `files`, vai como multipart (campos de `payload` viram texto)."""
        try:
            async with httpx2.AsyncClient(
                transport=self._transport, timeout=self._timeout
            ) as client:
                if files:
                    form = {key: str(value) for key, value in payload.items()}
                    response = await client.post(url, data=form, files=files)
                else:
                    response = await client.post(url, json=payload)
        except httpx2.TransportError as exc:
            return GatewayError(f"falha de rede no {method}: {type(exc).__name__}", retryable=True)
        if response.status_code >= 400:  # noqa: PLR2004
            reason = _description(response)
            return GatewayError(
                f"Telegram respondeu {response.status_code}" + (f": {reason}" if reason else ""),
                retryable=response.status_code in RETRYABLE_STATUS,
                status=response.status_code,
            )
        try:
            body = response.json()
        except ValueError:
            return GatewayError("resposta do Telegram não é JSON", retryable=True)
        if not isinstance(body, dict) or body.get("ok") is not True:
            return GatewayError("Telegram recusou o pedido", retryable=False, status=200)
        return body.get("result")

    async def get_me(self, token: str) -> BotInfo:
        result = await self._call(token, "getMe", {})
        if not isinstance(result, dict) or not result.get("is_bot") or not result.get("username"):
            raise GatewayError("o token não é de um bot", retryable=False)
        return BotInfo(id=int(result["id"]), username=str(result["username"]))

    async def set_webhook(self, token: str, url: str, secret: str) -> None:
        await self._call(token, "setWebhook", {
            "url": url, "secret_token": secret, "allowed_updates": list(ALLOWED_UPDATES),
            "drop_pending_updates": True,
        })  # fmt: skip

    async def delete_webhook(self, token: str) -> None:
        await self._call(token, "deleteWebhook", {"drop_pending_updates": False})

    async def send_message(self, token: str, chat_id: int, text: str) -> int:
        message_id = 0
        for part in chunks_html(text):
            result = await self._call(token, "sendMessage", {
                "chat_id": chat_id, "text": part, "parse_mode": "HTML",
                "link_preview_options": {"is_disabled": True},
            })  # fmt: skip
            message_id = int(result["message_id"]) if isinstance(result, dict) else 0
        return message_id

    async def send_photo(
        self, token: str, chat_id: int, content: bytes, mime_type: str, caption: str | None
    ) -> int:
        payload: dict[str, Any] = {"chat_id": chat_id}
        if caption:
            payload["caption"] = caption[:TELEGRAM_CAPTION_LIMIT]
        extension = mime_type.rsplit("/", 1)[-1]
        result = await self._call(
            token,
            "sendPhoto",
            payload,
            files={"photo": (f"imagem.{extension}", content, mime_type)},
        )
        return int(result["message_id"]) if isinstance(result, dict) else 0

    async def download_file(self, token: str, file_id: str) -> bytes:
        result = await self._call(token, "getFile", {"file_id": file_id})
        path = result.get("file_path") if isinstance(result, dict) else None
        if not isinstance(path, str) or not path or len(path) > MAX_FILE_PATH or ".." in path:
            raise GatewayError("Telegram não devolveu o caminho do arquivo", retryable=False)
        if (_int(result.get("file_size")) or 0) > MAX_PHOTO_BYTES:
            raise GatewayError("arquivo grande demais", retryable=False)
        url = f"{self._base_url}/file/bot{token}/{path}"
        try:
            async with httpx2.AsyncClient(
                transport=self._transport, timeout=self._timeout
            ) as client:
                response = await client.get(url)
        except httpx2.TransportError as exc:
            raise GatewayError(
                f"falha de rede no download: {type(exc).__name__}", retryable=True
            ) from None
        if response.status_code >= 400:  # noqa: PLR2004
            raise GatewayError(
                f"Telegram respondeu {response.status_code} no download",
                retryable=response.status_code in RETRYABLE_STATUS,
                status=response.status_code,
            )
        if len(response.content) > MAX_PHOTO_BYTES:
            raise GatewayError("arquivo grande demais", retryable=False)
        return response.content


# --- Dublê ------------------------------------------------------------------------------


@dataclass(frozen=True)
class SentTelegram:
    token: str = field(repr=False)
    chat_id: int
    text: str
    photo: bytes | None = field(default=None, repr=False)


@dataclass
class FakeTelegramGateway:
    """Registra o que sairia para o Telegram; `fail_with` simula erro da API."""

    bot: BotInfo = field(default_factory=lambda: BotInfo(id=7_000_001, username="rita_teste_bot"))
    sent: list[SentTelegram] = field(default_factory=list)
    webhooks: dict[str, tuple[str, str]] = field(default_factory=dict, repr=False)
    fail_with: GatewayError | None = None
    bots: dict[str, BotInfo] = field(default_factory=dict, repr=False)
    """Token → bot (para testes com mais de uma imobiliária); sem entrada, `bot`."""
    files: dict[str, bytes] = field(default_factory=dict, repr=False)
    """`file_id` → bytes (D102), para a foto recebida."""
    _next_id: int = 100

    def _check(self) -> None:
        if self.fail_with is not None:
            raise self.fail_with

    async def get_me(self, token: str) -> BotInfo:
        self._check()
        return self.bots.get(token, self.bot)

    async def set_webhook(self, token: str, url: str, secret: str) -> None:
        self._check()
        self.webhooks[token] = (url, secret)

    async def delete_webhook(self, token: str) -> None:
        self._check()
        self.webhooks.pop(token, None)

    async def send_message(self, token: str, chat_id: int, text: str) -> int:
        self._check()
        self.sent.append(SentTelegram(token, chat_id, text))
        self._next_id += 1
        return self._next_id

    async def send_photo(
        self, token: str, chat_id: int, content: bytes, mime_type: str, caption: str | None
    ) -> int:
        self._check()
        self.sent.append(SentTelegram(token, chat_id, caption or "", content))
        self._next_id += 1
        return self._next_id

    async def download_file(self, token: str, file_id: str) -> bytes:
        self._check()
        if file_id not in self.files:
            raise GatewayError("arquivo não encontrado", retryable=False, status=400)
        return self.files[file_id]

    def texts_to(self, chat_id: int) -> list[str]:
        return [s.text for s in self.sent if s.chat_id == chat_id and s.photo is None]

    def photos_to(self, chat_id: int) -> list[SentTelegram]:
        return [s for s in self.sent if s.chat_id == chat_id and s.photo is not None]


def mask_chat_id(chat_id: int) -> str:
    """Para logs: só os 3 últimos dígitos."""
    text = str(chat_id)
    return f"…{text[-3:]}"


def masked_ids(ids: Iterable[int]) -> list[str]:
    return [mask_chat_id(i) for i in ids]
