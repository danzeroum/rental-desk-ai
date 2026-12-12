"""Contrato do app móvel: `mobile/docs/contrato-api.md` conferido contra a API real (D098).

O documento é a fonte que o app Flutter segue. Este teste lê dele:
- as tabelas de rotas (`| \\`MÉTODO /rota\\` ...`) e compara com as rotas montadas;
- a tabela de códigos de erro e compara com `app/api/app/errors.CODES` (código e HTTP);
- os formatos (`TokenPair`, `Me`, `Handoff`, `ChatMessage`, `ConversationDetail`, `Visit`,
  `whatsapp_window`) e compara os campos com respostas reais, nos dois sentidos.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from app.api.app import router
from app.api.app.errors import CODES
from app.core import app_events
from app.core.config import Settings
from tests.integration.app_client import (
    AppClient,
    Sessions,
    Team,
    app_client,
    create_chat,
    create_team,
    seed_catalog,
)
from tests.integration.test_app_gestao import _visit

pytestmark = pytest.mark.integration
DOC = Path(__file__).resolve().parents[2] / "mobile" / "docs" / "contrato-api.md"
PREFIX = "/api/v1/app"


def _doc() -> str:
    return DOC.read_text(encoding="utf-8")


def _normalize(path: str) -> str:
    return re.sub(r"\{[^}]+\}", "{}", path.split("?", maxsplit=1)[0])


def documented_routes(text: str) -> set[tuple[str, str]]:
    found = re.findall(r"^\| `(GET|POST|PUT|DELETE|PATCH) (/[^`\s]*)", text, re.MULTILINE)
    found += re.findall(r"^## .*`(GET) (/[^`\s]*)`", text, re.MULTILINE)  # título do SSE
    return {(method, _normalize(path)) for method, path in found}


def mounted_routes() -> set[tuple[str, str]]:
    def walk(routes: Any, prefix: str, owner: str) -> Iterator[tuple[str, str]]:
        for route in routes:
            sub = getattr(route, "original_router", None)
            if sub is not None:  # incluído: o prefixo do dono vale para ele
                outer = getattr(route, "prefix", "") or ""
                yield from walk(sub.routes, prefix + owner + outer, getattr(sub, "prefix", ""))
            elif getattr(route, "methods", None):  # direto: o caminho já traz o prefixo do dono
                for method in route.methods - {"HEAD", "OPTIONS"}:
                    yield method, _normalize(prefix + route.path).removeprefix(PREFIX)

    return set(walk(router.routes, "", router.prefix))


def documented_codes(text: str) -> dict[str, int]:
    return {
        code: int(status)
        for status, code in re.findall(r"^\| (\d{3}) \| `([A-Z_]+)` \|", text, re.MULTILINE)
    }


def _fields(raw: str) -> set[str]:
    """`id, status (open|closed), guest_contact?, assumed_by? {id, name}` → nomes do topo."""
    depth, top, current = 0, [], ""
    for char in raw:
        if char in "({[":
            depth += 1
        elif char in ")}]":
            depth -= 1
        elif char == "," and depth == 0:
            top.append(current)
            current = ""
            continue
        if depth == 0:
            current += char
    top.append(current)
    names = {re.match(r"\s*([a-z_]+)", part) for part in top}
    return {m.group(1) for m in names if m}


def documented_shape(text: str, name: str) -> set[str]:
    braces = re.search(rf"`{name} = \{{(.+?)\}}`", text, re.DOTALL)
    if braces:  # `Me = {user: {...}, ...}`: casa as chaves externas
        start = text.index(f"`{name} = {{") + len(name) + 5
        depth, end = 1, start
        while depth:
            depth += {"{": 1, "}": -1}.get(text[end], 0)
            end += 1
        return _fields(text[start : end - 1])
    inline = re.search(rf"^`{name}`: `\{{(.+?)\}}`", text, re.MULTILINE)
    if inline:  # `whatsapp_window`: `{applies, ...}`
        return _fields(inline.group(1))
    listed = re.search(rf"^`{name}`: `(.+?)`", text, re.MULTILINE | re.DOTALL)
    assert listed, f"formato {name} não encontrado em {DOC.name}"
    return _fields(listed.group(1))


# --- Sem banco: documento x código -----------------------------------------------------------


def test_every_route_in_doc_exists_and_vice_versa() -> None:
    doc, mounted = documented_routes(_doc()), mounted_routes()
    assert doc - mounted == set(), "rotas no contrato que a API não tem"
    assert mounted - doc == set(), "rotas da API que o contrato não descreve"


def test_error_codes_match_doc() -> None:
    doc = documented_codes(_doc())
    assert doc, "tabela de códigos não encontrada"
    assert {code: CODES[code][0] for code in doc if code in CODES} == doc
    assert set(doc) - set(CODES) == set(), "código documentado que a API não emite"
    assert set(CODES) - set(doc) == set(), "código da API fora do contrato"


def test_shape_parser_reads_doc() -> None:
    text = _doc()
    assert documented_shape(text, "TokenPair") == {
        "access_token", "refresh_token", "expires_in", "session",
    }  # fmt: skip
    assert documented_shape(text, "Me") == {"user", "tenant", "role", "duty_status"}
    assert "assumed_by" in documented_shape(text, "Handoff")


# --- Com a API real -------------------------------------------------------------------------


@pytest.fixture
def client(settings: Settings) -> Iterator[AppClient]:
    with app_client(settings) as c:
        yield c


@pytest.fixture
async def team(app_sessions: Sessions, ops_sessions: Sessions) -> Team:
    return await create_team(ops_sessions, app_sessions)


def _same(name: str, actual: dict[str, Any]) -> None:
    expected = documented_shape(_doc(), name)
    assert set(actual) == expected, f"{name}: sobrando {set(actual) - expected}, " + (
        f"faltando {expected - set(actual)}"
    )


async def test_responses_follow_documented_shapes(
    client: AppClient, team: Team, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    await seed_catalog(ops_sessions, app_sessions, team.tenant_id)
    chat = await create_chat(app_sessions, team.tenant_id)
    await _visit(app_sessions, team, team.corretor.user_id)

    pair = client.login(team.corretor)
    _same("TokenPair", pair)
    _same("Me", pair["session"])
    _same("Me", client.get("/auth/me").json())
    _same("Me", client.put("/me/plantao", {"status": "online"}).json())

    page = client.get("/passagens").json()
    assert set(page) == {"items", "counts", "next_cursor"}
    assert set(page["counts"]) == {"abertas", "sem_desfecho", "todas"}
    _same("Handoff", page["items"][0])
    _same("Handoff", client.post(f"/passagens/{chat.handoff_id}/assumir").json())

    detail = client.get(f"/conversas/{chat.conversation_id}").json()
    _same("ConversationDetail", detail)
    _same("whatsapp_window", detail["whatsapp_window"])
    history = client.get(f"/conversas/{chat.conversation_id}/mensagens").json()
    assert set(history) == {"items", "has_more"}
    _same("ChatMessage", history["items"][0])
    body = {"text": "Oi!", "client_id": str(uuid.uuid4())}
    sent = client.post(f"/conversas/{chat.conversation_id}/mensagens", body).json()
    _same("ChatMessage", sent)
    assert sent["kind"] in {"text", "template"}
    card = client.post(f"/conversas/{chat.conversation_id}/fichas", {"property_code": "CASA01"})
    assert card.json()["kind"] == "text"
    templates = client.get(f"/conversas/{chat.conversation_id}/templates").json()
    assert all(set(t) == {"name", "label", "preview"} for t in templates)

    visits = client.get("/visitas", params={"periodo": "semana"}).json()
    _same("Visit", visits[0])

    catalog = client.get("/imoveis").json()
    assert set(catalog) == {"items", "neighborhoods"}
    month = client.get("/imoveis/CASA01/disponibilidade", params={"mes": "2026-12"}).json()
    assert set(month) == {"code", "month", "days", "blocks", "stale", "updated_at", "can_block"}
    assert all(set(day) == {"date", "status"} for day in month["days"])
    assert {day["status"] for day in month["days"]} <= {"free", "blocked"}

    results = client.get("/resultados").json()
    assert results["scope"] == "me"
    client.login(team.gestor)
    assert client.get("/resultados").json()["scope"] == "tenant"
    settings = client.get("/configuracoes").json()
    assert set(settings) == {
        "assistant_paused", "assistant_name", "broker_hours", "human_takeover_minutes", "channels",
    }  # fmt: skip


async def test_error_envelope_and_status_follow_table(client: AppClient, team: Team) -> None:
    table = documented_codes(_doc())
    response = client.get("/auth/me")
    assert response.status_code == table["UNAUTHENTICATED"]
    assert set(response.json()) == {"error"}
    assert set(response.json()["error"]) == {"code", "message"}
    client.login(team.corretor)
    forbidden = client.get("/equipe")
    assert forbidden.status_code == table["FORBIDDEN"]
    missing = client.get(f"/conversas/{uuid.uuid4()}")
    assert missing.status_code == table["NOT_FOUND"]
    invalid = client.get("/passagens", params={"filtro": "nada"})
    assert invalid.status_code == table["VALIDATION_ERROR"]
    assert invalid.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_stream_events_are_documented() -> None:
    text = _doc()
    documented = set(re.findall(r"^\| `([a-z_]+\.[a-z_]+)` \|", text, re.MULTILINE))
    assert documented == app_events.TYPES


# --- Sem banco: cliente Flutter x API (bateria do piloto, pilar 6) ---------------------------

CLIENT = DOC.parents[1] / "lib" / "data" / "http_app_api.dart"


def client_routes(source: str) -> set[tuple[str, str]]:
    """Rotas que o `HttpAppApi` chama: `_dio.verbo<T>('/caminho/$x', ...)` e os atalhos."""
    calls = re.findall(r"_dio\.(get|post|put|delete|patch)<[^(]*?>\(\s*'(/[^']*)'", source)
    calls += [("post", path) for path in re.findall(r"_handoffPost\(\s*'(/[^']*)'", source)]
    return {
        (method.upper(), re.sub(r"\$\{[^}]*\}|\$[A-Za-z_]\w*", "{}", path))
        for method, path in calls
    }


def test_client_routes_parser_reads_every_call() -> None:
    source = CLIENT.read_text(encoding="utf-8")
    found = client_routes(source)
    assert ("POST", "/auth/refresh") in found
    assert ("GET", "/midias/{}") in found  # genérico `List<int>` no meio
    assert ("POST", "/passagens/{}/assumir") in found  # atalho `_handoffPost`
    direct = len(re.findall(r"_dio\.(?:get|post|put|delete|patch)<", source))
    assert direct + source.count("_handoffPost('") >= len(found)


def test_flutter_client_only_calls_routes_the_api_has() -> None:
    """O app nunca chama rota que não existe nem com o verbo errado (achado vira 404/405)."""
    missing = client_routes(CLIENT.read_text(encoding="utf-8")) - mounted_routes()
    assert missing == set(), "o app chama rotas que a API não tem"
