"""Cliente HTTP do Google Agenda (D089) com transporte de mentira: free/busy, erros de
credencial e de disponibilidade, evento apagado que já sumiu e tokens fora das mensagens."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import httpx2
import pytest

from app.adapters.google_calendar import SCOPES, HttpGoogleCalendar
from app.domain.agenda import Interval
from app.domain.calendar_sync import CalendarAuthError, CalendarUnavailableError, VisitEvent

TOKEN = "ya29.segredo-do-corretor"
SECRET = "GOCSPX-segredo"
START = datetime(2026, 12, 15, 13, 0, tzinfo=UTC)
WINDOW = Interval(START, START + timedelta(days=1))
Handler = Callable[[httpx2.Request], httpx2.Response]


def client(handler: Handler) -> HttpGoogleCalendar:
    return HttpGoogleCalendar(client_id="cid", client_secret=SECRET,
                              transport=httpx2.MockTransport(handler))  # fmt: skip


def answer(status: int, body: object = None) -> Handler:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(status, json=body) if body is not None else httpx2.Response(status)

    return handler


def test_authorize_url_asks_minimal_scopes_offline() -> None:
    url = client(answer(200)).authorize_url(state="abc", redirect_uri="https://app/cb")
    assert url.startswith("https://accounts.google.com/")
    query = parse_qs(urlparse(url).query)
    assert query["scope"] == [" ".join(SCOPES)] and query["state"] == ["abc"]
    assert query["access_type"] == ["offline"] and query["redirect_uri"] == ["https://app/cb"]
    assert SECRET not in url


async def test_free_busy_reads_intervals_and_sends_the_bearer_token() -> None:
    seen: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(200, json={"calendars": {"primary": {"busy": [
            {"start": "2026-12-15T14:00:00Z", "end": "2026-12-15T15:00:00Z"},
            {"start": "2026-12-15T16:00:00Z", "end": "2026-12-15T16:00:00Z"},  # vazio: fora
            {"start": "sem data", "end": "2026-12-15T17:00:00Z"},  # inválido: fora
        ]}}})  # fmt: skip

    busy = await client(handler).free_busy(TOKEN, "primary", WINDOW)
    assert busy == [Interval(START + timedelta(hours=1), START + timedelta(hours=2))]
    [request] = seen
    assert request.headers["authorization"] == f"Bearer {TOKEN}"
    body = json.loads(request.content)
    assert body["timeMin"] == "2026-12-15T13:00:00Z" and body["items"] == [{"id": "primary"}]


async def test_free_busy_with_calendar_error_is_unavailable() -> None:
    body = {"calendars": {"primary": {"errors": [{"reason": "notFound"}]}}}
    with pytest.raises(CalendarUnavailableError):
        await client(answer(200, body)).free_busy(TOKEN, "primary", WINDOW)


@pytest.mark.parametrize("status", [400, 401, 403])
async def test_credential_refusal_is_auth_error_without_the_token(status: int) -> None:
    with pytest.raises(CalendarAuthError) as error:
        await client(answer(status, {"error": TOKEN})).free_busy(TOKEN, "primary", WINDOW)
    assert TOKEN not in str(error.value) and str(status) in str(error.value)


@pytest.mark.parametrize("status", [429, 500, 503])
async def test_server_errors_are_unavailable(status: int) -> None:
    with pytest.raises(CalendarUnavailableError) as error:
        await client(answer(status)).free_busy(TOKEN, "primary", WINDOW)
    assert TOKEN not in str(error.value)


async def test_network_failure_is_unavailable_without_secrets() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError(f"falhou {TOKEN}", request=request)

    with pytest.raises(CalendarUnavailableError) as error:
        await client(handler).refresh("1//refresh-segredo")
    assert str(error.value) == "rede: ConnectError"
    assert error.value.__cause__ is None and error.value.__suppress_context__


async def test_exchange_and_refresh_keep_the_refresh_token() -> None:
    sent: list[dict[str, list[str]]] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        sent.append(parse_qs(request.content.decode()))
        return httpx2.Response(200, json={
            "access_token": "novo", "expires_in": 3599, "scope": " ".join(SCOPES),
        })  # fmt: skip

    api = client(handler)
    tokens = await api.refresh("1//refresh-segredo")
    assert tokens.refresh_token == "1//refresh-segredo" and not tokens.missing_scopes()
    assert "novo" not in repr(tokens) and "refresh-segredo" not in repr(tokens)
    assert sent[0]["grant_type"] == ["refresh_token"]
    exchanged = await api.exchange_code("4/codigo", redirect_uri="https://app/cb")
    assert exchanged.refresh_token is None and sent[1]["grant_type"] == ["authorization_code"]


async def test_token_answer_without_access_token_is_auth_error() -> None:
    with pytest.raises(CalendarAuthError):
        await client(answer(200, {"error": "x"})).exchange_code("c", redirect_uri="https://a")


async def test_insert_event_returns_the_id() -> None:
    event = VisitEvent("Visita CASA03", "Imóvel: CASA03", START, START + timedelta(hours=1))
    seen: list[dict[str, object]] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(json.loads(request.content))
        return httpx2.Response(200, json={"id": "evt123"})

    assert await client(handler).insert_event(TOKEN, "primary", event) == "evt123"
    assert seen[0]["summary"] == "Visita CASA03"
    assert seen[0]["start"] == {"dateTime": "2026-12-15T13:00:00Z"}
    with pytest.raises(CalendarUnavailableError):
        await client(answer(200, {})).insert_event(TOKEN, "primary", event)


@pytest.mark.parametrize("status", [204, 404, 410])
async def test_delete_event_already_gone_is_fine(status: int) -> None:
    await client(answer(status)).delete_event(TOKEN, "primary", "evt123")


async def test_delete_event_other_errors_propagate() -> None:
    with pytest.raises(CalendarUnavailableError):
        await client(answer(503)).delete_event(TOKEN, "primary", "evt123")
    with pytest.raises(CalendarAuthError):
        await client(answer(401)).delete_event(TOKEN, "primary", "evt123")
