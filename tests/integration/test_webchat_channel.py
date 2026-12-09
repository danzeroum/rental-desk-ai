# ruff: noqa: F811 - as fixtures `redis` e `keyring` vêm de test_pipeline
"""Chat do site ponta a ponta (D082): painel (sites autorizados, código, troca de chave) →
API pública com CORS por canal → mesmo pipeline (gravação idempotente, debounce, worker,
`audit_log`) → resposta buscada pelo navegador; limites, sessão, isolamento e titular."""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import pytest
from redis.asyncio import Redis
from sqlalchemy import select

from app.core.config import Settings
from app.core.crypto import Keyring
from app.core.rls import global_session, tenant_session
from app.demo import seed_demo, seed_listing_demo
from app.domain import render, webchat
from app.models import AppUser, AuditLog, Contact, Conversation, Handoff, Message, TenantChannel
from app.workers import tenant_admin
from tests.conftest import make_settings
from tests.integration.panel_client import PanelClient, panel_client
from tests.integration.test_live_simulator import Worker, _enter, _operator
from tests.integration.test_pipeline import (  # noqa: F401 - fixtures
    Sessions,
    keyring,
    redis,
)

pytestmark = pytest.mark.integration
NOW = datetime(2026, 12, 4, 15, 0, tzinfo=UTC)
SITE = "https://www.rita.com.br"
OTHER_SITE = "https://www.rodrigues.com.br"
SESSION = "X-Webchat-Sessao"


@pytest.fixture
def panel(settings: Settings) -> Iterator[PanelClient]:
    with panel_client(settings) as client:
        yield client


async def _setup(panel: PanelClient, app: Sessions, tenant_id: uuid.UUID, sites: str) -> str:
    """Pelo painel, como o gestor faria; devolve a chave pública do código para colar."""
    _enter(panel, await _operator(app), tenant_id)
    saved = panel.post("/painel/canais/web", {"enabled": "on", "allowed_origins": sites})
    assert saved.status_code == 303, saved.text
    assert saved.headers["location"] == "/painel/canais?ok=web#web"
    page = panel.get("/painel/canais?ok=web").text
    assert "Chat do site salvo." in page
    match = re.search(r"data-canal=&#34;(wc_[A-Za-z0-9_-]+)&#34;", page) or re.search(
        r'data-canal="(wc_[A-Za-z0-9_-]+)"', page
    )
    assert match, "o código para colar no site aparece no painel"
    assert "/static/webchat.js" in page
    return match.group(1)


def _api(panel: PanelClient, method: str, path: str, *, origin: str = SITE, **kw: Any) -> Any:
    headers = {"Origin": origin, **kw.pop("headers", {})}
    return panel.http.request(method, f"/api/webchat/{path}", headers=headers, **kw)


def _session(panel: PanelClient, key: str, origin: str = SITE) -> str:
    opened = _api(panel, "POST", f"{key}/sessao", origin=origin)
    assert opened.status_code == 201, opened.text
    assert opened.headers["access-control-allow-origin"] == origin
    token = str(opened.json()["sessao"])
    assert webchat.valid_session(token)
    return token


def _send(panel: PanelClient, key: str, token: str, text: str, client_id: str = "") -> Any:
    return _api(
        panel, "POST", f"{key}/mensagens", headers={SESSION: token},
        json={"texto": text, "id": client_id or str(uuid.uuid4())},
    )  # fmt: skip


def _poll(panel: PanelClient, key: str, token: str, after: str | None = None) -> dict[str, Any]:
    query = {"depois": after} if after else None
    got = _api(panel, "GET", f"{key}/mensagens", headers={SESSION: token}, params=query)
    assert got.status_code == 200, got.text
    return dict(got.json())


async def _contact(app: Sessions, tenant_id: uuid.UUID, token: str) -> Contact | None:
    async with tenant_session(app, tenant_id) as session:
        contact: Contact | None = await session.scalar(
            select(Contact).where(Contact.external_user_id == webchat.visitor_id(token))
        )
        return contact


async def _check_records(app_sessions: Sessions, tenant_id: uuid.UUID, contact: Contact) -> None:
    """Trilha, saídas, passagem com contato de retorno (D083) e canal, depois da conversa."""
    async with tenant_session(app_sessions, tenant_id) as session:
        conversation = await session.scalar(
            select(Conversation).where(Conversation.contact_id == contact.id)
        )
        assert conversation is not None
        events = list(await session.scalars(
            select(AuditLog.event_type).where(AuditLog.conversation_id == conversation.id)
        ))  # fmt: skip
        outbound = list(await session.scalars(
            select(Message).where(Message.conversation_id == conversation.id,
                                  Message.direction == "out")
        ))  # fmt: skip
        handoff = await session.scalar(
            select(Handoff).where(Handoff.conversation_id == conversation.id)
        )
        row = await session.scalar(select(TenantChannel).where(TenantChannel.channel == "web"))
    assert events.count("message_received") == 3 and "response_sent" in events
    assert {m.delivery_status for m in outbound} == {"sent"} and len(outbound) == 3
    assert handoff is not None and handoff.summary["casa_escolhida"] == "LT02"
    assert handoff.callback_phone == "+5511988887777" and handoff.callback_phone_at
    assert "handoff_callback_contact" in events
    async with tenant_session(app_sessions, tenant_id) as session:
        trail = await session.scalar(
            select(AuditLog).where(AuditLog.event_type == "handoff_callback_contact",
                                   AuditLog.conversation_id == conversation.id)
        )  # fmt: skip
    assert trail is not None and "98888" not in str(trail.payload)  # nunca o número na trilha
    assert row is not None and row.last_inbound_at and row.last_outbound_at


def _check_subject_by_callback(panel: PanelClient) -> None:
    """O titular do site também é achado pelo número de retorno que deixou (RF21, D083)."""
    found = panel.post("/painel/titular", {"phone": "(11) 98888-7777", "action": "exportar"})
    exported = found.json()
    assert exported["canal"] == "web"
    passagens = exported["conversas"][0]["passagens_ao_corretor"]
    assert passagens[0]["contato_de_retorno"] == "+5511988887777"


async def test_panel_api_worker_and_reply_by_polling(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions,
    redis: Redis, keyring: Keyring,
) -> None:  # fmt: skip
    demo = await seed_listing_demo(ops_sessions, app_sessions, now=NOW)
    _enter(panel, await _operator(app_sessions), demo.tenant_id)
    refused = panel.post("/painel/canais/web", {"enabled": "on", "allowed_origins": ""})
    assert refused.status_code == 400 and "pelo menos um site" in refused.text
    insecure = panel.post(
        "/painel/canais/web", {"enabled": "on", "allowed_origins": "http://x.com"}
    )
    assert insecure.status_code == 400 and "HTTPS" in insecure.text
    key = await _setup(panel, app_sessions, demo.tenant_id, f"{SITE}/\n{SITE}")
    page = panel.get("/painel/canais").text
    assert '<span class="selo ok">Ativo</span>' in page and str(demo.tenant_id) not in key

    token = _session(panel, key)
    opened = _api(panel, "POST", f"{key}/sessao").json()
    assert opened["privacidade"].startswith("https://") and "/privacidade/" in opened["privacidade"]
    assert opened["assistente"] and opened["imobiliaria"]
    assert _poll(panel, key, token) == {"mensagens": [], "cursor": None, "aguardando": False}

    worker = Worker(app_sessions, redis, keyring)
    client_id = str(uuid.uuid4())
    first = _send(panel, key, token, "Oi, quero alugar", client_id)
    assert first.status_code == 202 and first.json() == {"status": "recebida"}
    again = _send(panel, key, token, "Oi, quero alugar", client_id)  # reenvio do navegador
    assert again.json() == {"status": "duplicada"}
    waiting = _poll(panel, key, token)
    assert [m["de"] for m in waiting["mensagens"]] == ["voce"] and waiting["aguardando"] is True
    await worker.drain()

    got = _poll(panel, key, token, waiting["cursor"])
    assert [m["de"] for m in got["mensagens"]] == ["imobiliaria"] and got["aguardando"] is False
    assert "/privacidade/" in got["mensagens"][0]["texto"]  # aviso LGPD no 1º contato
    assert _poll(panel, key, token, got["cursor"])["mensagens"] == []
    assert worker.gateway.sent == []  # nada saiu pelo WhatsApp

    _send(panel, key, token, "Quero agendar uma visita no LT02 amanhã às 10h")
    await worker.drain()
    visit = _poll(panel, key, token, got["cursor"])
    answer = visit["mensagens"][-1]["texto"]
    assert answer.startswith("*Casa Indaiá Família* (LT02)") and render.LEGAL_NOTICE in answer
    # D083: no site o corretor não chama de volta pela conversa: pede um contato, sem prometer
    # retorno "por aqui"; o número volta sem passar pela IA e fica na passagem.
    assert answer.endswith(render.CALLBACK_REQUEST) and "por aqui" not in answer
    _send(panel, key, token, "meu whats é (11) 98888-7777")
    await worker.drain()
    thanks = _poll(panel, key, token, visit["cursor"])["mensagens"][-1]["texto"]
    assert thanks == render.CALLBACK_THANKS

    contact = await _contact(app_sessions, demo.tenant_id, token)
    assert contact is not None and contact.channel == "web" and contact.phone_e164 is None
    assert token not in (contact.external_user_id or "")
    await _check_records(app_sessions, demo.tenant_id, contact)
    code = webchat.subject_code(contact.external_user_id or "")
    cards = panel.get("/painel/passagens").text
    assert f"Chat do site ({code}) · retorno: +5511988887777" in cards
    _check_subject_by_callback(panel)
    assert "Chat do site ativo" in panel.get("/painel").text


async def test_origin_session_and_input_guards(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    demo = await seed_listing_demo(ops_sessions, app_sessions, now=NOW)
    key = await _setup(panel, app_sessions, demo.tenant_id, SITE)

    preflight = _api(panel, "OPTIONS", f"{key}/mensagens")
    assert preflight.status_code == 204
    assert preflight.headers["access-control-allow-origin"] == SITE
    assert "X-Webchat-Sessao" in preflight.headers["access-control-allow-headers"]
    assert _api(panel, "OPTIONS", f"{key}/mensagens", origin=OTHER_SITE).status_code == 403
    assert _api(panel, "OPTIONS", f"{key}/outra").status_code == 404
    stranger = _api(panel, "POST", f"{key}/sessao", origin=OTHER_SITE)
    assert stranger.status_code == 403 and "access-control-allow-origin" not in stranger.headers
    no_origin = panel.http.post(f"/api/webchat/{key}/sessao")
    assert no_origin.status_code == 403
    assert _api(panel, "POST", "wc_naoexiste_aaaaaaaaaaaaaaaa/sessao").status_code == 404
    assert _api(panel, "POST", "../../painel/sessao").status_code == 404

    token = _session(panel, key)
    assert _send(panel, key, "a" * 40, "Oi").status_code == 401  # sessão inventada
    assert _api(panel, "GET", f"{key}/mensagens").status_code == 401  # sem cabeçalho
    assert _send(panel, key, token, "   \x00  ").json() == {"erro": "mensagem vazia"}
    big = _api(panel, "POST", f"{key}/mensagens", headers={SESSION: token}, content=b"x" * 9000)
    assert big.status_code == 400
    assert (
        _api(
            panel, "GET", f"{key}/mensagens", headers={SESSION: token}, params={"depois": "ontem"}
        ).status_code
        == 400
    )
    long_text = _send(panel, key, token, "a" * 3000)
    assert long_text.status_code == 202
    contact = await _contact(app_sessions, demo.tenant_id, token)
    assert contact is not None
    async with tenant_session(app_sessions, demo.tenant_id) as session:
        body = await session.scalar(
            select(Message.body)
            .join(Conversation, Conversation.id == Message.conversation_id)
            .where(Conversation.contact_id == contact.id)
        )
    assert body is not None and len(body) == webchat.MAX_TEXT_CHARS


async def test_disabled_channel_and_key_rotation(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    demo = await seed_listing_demo(ops_sessions, app_sessions, now=NOW)
    key = await _setup(panel, app_sessions, demo.tenant_id, SITE)
    token = _session(panel, key)

    panel.post("/painel/canais/web", {"allowed_origins": SITE})  # sem "enabled": desliga
    page = panel.get("/painel/canais").text
    assert '<span class="selo sem-ponto">Desligado</span>' in page and key in page
    off = _send(panel, key, token, "Oi")
    assert off.status_code == 503 and off.json()["erro"] == "O chat está indisponível no momento."
    assert off.headers["access-control-allow-origin"] == SITE  # o widget consegue ler o erro
    assert await _contact(app_sessions, demo.tenant_id, token) is None

    panel.post("/painel/canais/web", {"enabled": "on", "allowed_origins": SITE})
    rotated = panel.post("/painel/canais/web/chave", {})
    assert rotated.status_code == 303 and rotated.headers["location"].endswith("ok=web-chave#web")
    page = panel.get("/painel/canais?ok=web-chave").text
    assert key not in page and "o anterior parou de funcionar" in page
    assert _api(panel, "POST", f"{key}/sessao").status_code == 404
    new_key = re.search(r"(wc_[A-Za-z0-9_-]{20,40})", page)
    assert new_key is not None
    assert _send(panel, new_key.group(1), token, "Oi").status_code == 202  # a sessão continua


async def test_two_tenants_are_isolated(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions, keyring: Keyring
) -> None:
    first = await seed_listing_demo(ops_sessions, app_sessions, now=NOW)
    second = await seed_demo(ops_sessions, app_sessions, keyring, now=NOW)
    key_a = await _setup(panel, app_sessions, first.tenant_id, SITE)
    key_b = await _setup(panel, app_sessions, second.tenant_id, OTHER_SITE)
    assert key_a != key_b
    token_a = _session(panel, key_a)
    # A sessão aberta no site A não vale no canal B (nem com a origem certa de B).
    assert _send(panel, key_b, token_a, "Oi", "").status_code == 403  # origem A no canal B
    cross = _api(
        panel, "POST", f"{key_b}/mensagens", origin=OTHER_SITE, headers={SESSION: token_a},
        json={"texto": "Oi"},
    )  # fmt: skip
    assert cross.status_code == 401
    assert _send(panel, key_a, token_a, "Oi").status_code == 202
    assert await _contact(app_sessions, second.tenant_id, token_a) is None
    assert await _contact(app_sessions, first.tenant_id, token_a) is not None


async def test_rate_limits_per_ip_and_subject_rights(
    app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    limited = make_settings(
        webchat_sessions_per_ip_per_hour=2, webchat_messages_per_ip_per_minute=2
    )
    with panel_client(limited) as panel:
        demo = await seed_listing_demo(ops_sessions, app_sessions, now=NOW)
        key = await _setup(panel, app_sessions, demo.tenant_id, SITE)
        token = _session(panel, key)
        _session(panel, key)
        too_many = _api(panel, "POST", f"{key}/sessao")
        assert too_many.status_code == 429 and "Tente mais tarde" in too_many.json()["erro"]
        assert _send(panel, key, token, "Oi").status_code == 202
        assert _send(panel, key, token, "Tudo bem?").status_code == 202
        assert _send(panel, key, token, "Alô").status_code == 429
        keys = panel.run(panel.app.state.redis.keys, "rd:webchat:ip:*")
        assert keys and all("testclient" not in str(k) for k in keys)  # IP só como hash

        contact = await _contact(app_sessions, demo.tenant_id, token)
        assert contact is not None and contact.external_user_id
        code = webchat.subject_code(contact.external_user_id)
        found = panel.post("/painel/titular", {"phone": code.upper().replace("SITE", "site")})
        assert found.status_code == 200 and "Nenhum dado" not in found.text
        exported = panel.post("/painel/titular", {"phone": code, "action": "exportar"})
        data = exported.json()
        assert data["canal"] == "web" and data["codigo_chat_do_site"] == code
        assert data["telegram_chat_id"] is None
        assert any(m["texto"] == "Oi" for m in data["conversas"][0]["mensagens"])
        erased = panel.post(
            "/painel/titular", {"phone": f"Chat do site ({code})", "action": "apagar",
                                "confirm": "APAGAR"},
        )  # fmt: skip
        assert erased.status_code == 200
        assert await _contact(app_sessions, demo.tenant_id, token) is None
        assert _poll(panel, key, token)["mensagens"] == []


async def test_suspended_tenant_chat_is_unavailable(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    """D084: imobiliária suspensa pelo operador: o widget mostra "indisponível" e nada é gravado."""
    demo = await seed_listing_demo(ops_sessions, app_sessions, now=NOW)
    key = await _setup(panel, app_sessions, demo.tenant_id, SITE)
    token = _session(panel, key)
    operator = uuid.uuid4()
    async with global_session(app_sessions) as session:
        session.add(AppUser(id=operator, email=f"op-{operator.hex[:8]}@exemplo.com",
                            display_name="Op", is_operator=True))  # fmt: skip
    await tenant_admin.suspend(app_sessions, operator, demo.tenant_id, reason="teste", now=NOW)
    try:
        off = _send(panel, key, token, "Oi")
        assert (
            off.status_code == 503 and off.json()["erro"] == "O chat está indisponível no momento."
        )
        assert await _contact(app_sessions, demo.tenant_id, token) is None
    finally:
        await tenant_admin.reactivate(app_sessions, operator, demo.tenant_id, reason="fim do teste")
