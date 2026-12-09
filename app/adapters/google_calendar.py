"""Google Agenda (D089): OAuth 2.0 por corretor, free/busy e eventos da visita confirmada.

Só a API oficial (`oauth2.googleapis.com`, `www.googleapis.com/calendar/v3`). Tokens chegam
aqui já decifrados e nunca vão para log, exceção ou resposta ao painel: os erros levam só o
status e o tipo. `FakeGoogleCalendar` é a implementação dos testes e de quem ainda não
configurou o cliente OAuth (`GOOGLE_OAUTH_CLIENT_ID` vazio).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Final, Protocol
from urllib.parse import urlencode

import httpx2

from app.domain.agenda import Interval
from app.domain.calendar_sync import CalendarAuthError, CalendarUnavailableError, VisitEvent

AUTH_URL: Final = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL: Final = "https://oauth2.googleapis.com/token"  # noqa: S105 - URL pública, não segredo
REVOKE_URL: Final = "https://oauth2.googleapis.com/revoke"
API_URL: Final = "https://www.googleapis.com/calendar/v3"
SCOPES: Final = (
    "https://www.googleapis.com/auth/calendar.freebusy",
    "https://www.googleapis.com/auth/calendar.events",
)
"""Mínimo para ler ocupado e gravar a visita; sem leitura do conteúdo dos eventos."""
TIMEOUT_SECONDS: Final = 5.0
AUTH_STATUSES: Final = frozenset({400, 401, 403})


@dataclass(frozen=True)
class Tokens:
    access_token: str = field(repr=False)
    expires_at: datetime
    scopes: tuple[str, ...]
    refresh_token: str | None = field(default=None, repr=False)

    def missing_scopes(self) -> list[str]:
        return [scope for scope in SCOPES if scope not in self.scopes]


class GoogleCalendarApi(Protocol):
    def authorize_url(self, *, state: str, redirect_uri: str) -> str: ...

    async def exchange_code(self, code: str, *, redirect_uri: str) -> Tokens: ...

    async def refresh(self, refresh_token: str) -> Tokens: ...

    async def free_busy(
        self, access_token: str, calendar_id: str, window: Interval
    ) -> list[Interval]: ...

    async def insert_event(self, access_token: str, calendar_id: str, event: VisitEvent) -> str: ...

    async def delete_event(self, access_token: str, calendar_id: str, event_id: str) -> None: ...

    async def revoke(self, token: str) -> None: ...


def _tokens(body: Any, now: datetime, previous_refresh: str | None = None) -> Tokens:
    if not isinstance(body, dict) or not isinstance(body.get("access_token"), str):
        raise CalendarAuthError("resposta de token sem access_token")
    expires_in = body.get("expires_in")
    seconds = expires_in if isinstance(expires_in, int) and expires_in > 0 else 3600
    scope = body.get("scope")
    refresh = body.get("refresh_token")
    return Tokens(
        access_token=body["access_token"],
        expires_at=now + timedelta(seconds=seconds),
        scopes=tuple(str(scope).split()) if isinstance(scope, str) else (),
        refresh_token=refresh if isinstance(refresh, str) else previous_refresh,
    )


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _parse(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else None


class HttpGoogleCalendar:
    """Cliente HTTP. Erros 400/401/403 = credencial (reconectar); rede, 429 e 5xx = fora do ar."""

    def __init__(
        self, *, client_id: str, client_secret: str,
        transport: httpx2.AsyncBaseTransport | None = None, timeout: float = TIMEOUT_SECONDS,
    ) -> None:  # fmt: skip
        self._client_id, self._client_secret = client_id, client_secret
        self._transport, self._timeout = transport, timeout

    def authorize_url(self, *, state: str, redirect_uri: str) -> str:
        query = urlencode({
            "client_id": self._client_id, "redirect_uri": redirect_uri, "response_type": "code",
            "scope": " ".join(SCOPES), "access_type": "offline", "prompt": "consent",
            "include_granted_scopes": "true", "state": state,
        })  # fmt: skip
        return f"{AUTH_URL}?{query}"

    async def _request(
        self, method: str, url: str, *, token: str | None = None,
        json: dict[str, Any] | None = None, data: dict[str, str] | None = None,
    ) -> Any:  # fmt: skip
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        try:
            async with httpx2.AsyncClient(
                transport=self._transport, timeout=self._timeout
            ) as client:
                response = await client.request(method, url, headers=headers, json=json, data=data)
        except httpx2.TransportError as exc:
            raise CalendarUnavailableError(f"rede: {type(exc).__name__}") from None
        if response.status_code in AUTH_STATUSES:
            raise CalendarAuthError(f"Google recusou a credencial ({response.status_code})")
        if response.status_code >= 400:  # noqa: PLR2004
            raise CalendarUnavailableError(f"Google respondeu {response.status_code}")
        if response.status_code == 204 or not response.content:  # noqa: PLR2004
            return None
        try:
            return response.json()
        except ValueError:
            raise CalendarUnavailableError("resposta do Google não é JSON") from None

    async def exchange_code(self, code: str, *, redirect_uri: str) -> Tokens:
        body = await self._request("POST", TOKEN_URL, data={
            "code": code, "client_id": self._client_id, "client_secret": self._client_secret,
            "redirect_uri": redirect_uri, "grant_type": "authorization_code",
        })  # fmt: skip
        return _tokens(body, datetime.now(UTC))

    async def refresh(self, refresh_token: str) -> Tokens:
        body = await self._request("POST", TOKEN_URL, data={
            "refresh_token": refresh_token, "client_id": self._client_id,
            "client_secret": self._client_secret, "grant_type": "refresh_token",
        })  # fmt: skip
        return _tokens(body, datetime.now(UTC), previous_refresh=refresh_token)

    async def free_busy(
        self, access_token: str, calendar_id: str, window: Interval
    ) -> list[Interval]:
        body = await self._request("POST", f"{API_URL}/freeBusy", token=access_token, json={
            "timeMin": _iso(window.start), "timeMax": _iso(window.end),
            "items": [{"id": calendar_id}],
        })  # fmt: skip
        calendars = body.get("calendars") if isinstance(body, dict) else None
        entry = calendars.get(calendar_id) if isinstance(calendars, dict) else None
        if not isinstance(entry, dict) or entry.get("errors"):
            raise CalendarUnavailableError("free/busy sem a agenda pedida")
        busy = []
        for item in entry.get("busy") or []:
            start, end = _parse(item.get("start")), _parse(item.get("end"))
            if start and end and start < end:
                busy.append(Interval(start, end))
        return busy

    async def insert_event(self, access_token: str, calendar_id: str, event: VisitEvent) -> str:
        body = await self._request(
            "POST", f"{API_URL}/calendars/{calendar_id}/events", token=access_token,
            json={"summary": event.title, "description": event.description,
                  "start": {"dateTime": _iso(event.start)}, "end": {"dateTime": _iso(event.end)},
                  "transparency": "opaque"},
        )  # fmt: skip
        event_id = body.get("id") if isinstance(body, dict) else None
        if not isinstance(event_id, str):
            raise CalendarUnavailableError("evento criado sem id")
        return event_id

    async def delete_event(self, access_token: str, calendar_id: str, event_id: str) -> None:
        url = f"{API_URL}/calendars/{calendar_id}/events/{event_id}"
        try:
            await self._request("DELETE", url, token=access_token)
        except CalendarUnavailableError as exc:
            if "410" not in str(exc) and "404" not in str(exc):
                raise  # já apagado no Google: nada a fazer

    async def revoke(self, token: str) -> None:
        await self._request("POST", REVOKE_URL, data={"token": token})


@dataclass
class FakeGoogleCalendar:
    """Google Agenda em memória: ocupado por token, eventos criados e falhas programáveis."""

    busy_by_token: dict[str, list[Interval]] = field(default_factory=dict)
    events: dict[str, VisitEvent] = field(default_factory=dict)
    fail_with: Exception | None = None
    revoked: list[str] = field(default_factory=list)
    granted: tuple[str, ...] = SCOPES
    calls: list[str] = field(default_factory=list)
    _counter: int = 0

    def authorize_url(self, *, state: str, redirect_uri: str) -> str:
        return f"{AUTH_URL}?{urlencode({'state': state, 'redirect_uri': redirect_uri})}"

    def _check(self, call: str) -> None:
        self.calls.append(call)
        if self.fail_with is not None:
            raise self.fail_with

    def _next(self, prefix: str) -> str:
        self._counter += 1
        return f"{prefix}-{self._counter}"

    async def exchange_code(self, code: str, *, redirect_uri: str) -> Tokens:
        self._check("exchange_code")
        if code == "negado":
            raise CalendarAuthError("código recusado")
        return Tokens(f"access-{code}", datetime.now(UTC) + timedelta(hours=1), self.granted,
                      refresh_token=f"refresh-{code}")  # fmt: skip

    async def refresh(self, refresh_token: str) -> Tokens:
        self._check("refresh")
        code = refresh_token.removeprefix("refresh-")
        return Tokens(f"access-{code}", datetime.now(UTC) + timedelta(hours=1), self.granted,
                      refresh_token=refresh_token)  # fmt: skip

    async def free_busy(
        self, access_token: str, calendar_id: str, window: Interval
    ) -> list[Interval]:
        self._check("free_busy")
        return [b for b in self.busy_by_token.get(access_token, []) if b.overlaps(window)]

    async def insert_event(self, access_token: str, calendar_id: str, event: VisitEvent) -> str:
        self._check("insert_event")
        event_id = self._next("evt")
        self.events[event_id] = event
        return event_id

    async def delete_event(self, access_token: str, calendar_id: str, event_id: str) -> None:
        self._check("delete_event")
        self.events.pop(event_id, None)

    async def revoke(self, token: str) -> None:
        self._check("revoke")
        self.revoked.append(token)
