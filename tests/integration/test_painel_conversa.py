"""Chat embutido no painel (D100): ler e responder o cliente pelo navegador, com as mesmas regras
do app móvel (mesma mesa de conversa), sessão por cookie + CSRF, RBAC, FORCE RLS e tempo real."""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx2 import Response
from sqlalchemy import select, update
from structlog.testing import capture_logs

from app.adapters.whatsapp import FakeWhatsAppGateway
from app.core import app_events
from app.core.config import Settings
from app.core.rls import tenant_session
from app.domain.modality import Modality
from app.domain.render import LEGAL_NOTICE, render_brief
from app.models import AuditLog, Conversation, Handoff, Message, Property, Tenant
from app.models.enums import Direction, HandoffStatus, MessageKind, MessageOrigin, TenantStatus
from app.workers.responder import Author, Delivery, record_outbound
from tests.integration.app_client import (
    Chat,
    Person,
    Sessions,
    Team,
    create_chat,
    create_team,
    seed_catalog,
)
from tests.integration.panel_client import PanelClient, panel_client

pytestmark = pytest.mark.integration
HX = {"HX-Request": "true"}
REAL_PHONE = "+5511977776655"


@pytest.fixture
def panel(settings: Settings) -> Iterator[PanelClient]:
    with panel_client(settings) as client:
        client.clock.now = datetime.now(UTC)
        state: Any = client.app.state
        state.gateway = FakeWhatsAppGateway()
        state.handoffs.gateway = state.gateway
        state.app_api.ping_seconds = 0.2
        state.app_api.stream_seconds = 2.0
        yield client


@pytest.fixture
async def team(app_sessions: Sessions, ops_sessions: Sessions) -> Team:
    return await create_team(ops_sessions, app_sessions)


def enter(panel: PanelClient, person: Person) -> None:
    """Troca de pessoa no mesmo navegador: sai e entra de novo (senha + TOTP)."""
    panel.http.cookies.clear()
    assert panel.login(person.email, person.totp_secret).status_code == 303


def assume(panel: PanelClient, chat: Chat) -> Response:
    return panel.post(f"/painel/passagens/{chat.handoff_id}/assumir")


def send(
    panel: PanelClient, chat: Chat, text: str = "Oi! Já te ajudo.", *,
    client_id: uuid.UUID | None = None, htmx: bool = False,
) -> Response:  # fmt: skip
    body = {"text": text, "client_id": str(client_id or uuid.uuid4())}
    headers = HX if htmx else None
    return panel.post(f"/painel/conversas/{chat.conversation_id}/mensagens", body, headers=headers)


async def _set_tenant(ops: Sessions, tenant_id: uuid.UUID, **values: object) -> None:
    async with ops() as session, session.begin():
        await session.execute(update(Tenant).where(Tenant.id == tenant_id).values(**values))


async def _outbound(
    app: Sessions, tenant_id: uuid.UUID, conversation_id: uuid.UUID
) -> list[Message]:
    async with tenant_session(app, tenant_id) as session:
        return list(await session.scalars(
            select(Message).where(
                Message.conversation_id == conversation_id, Message.direction == Direction.OUTBOUND
            ).order_by(Message.created_at)
        ))  # fmt: skip


async def _audit(app: Sessions, tenant_id: uuid.UUID, event_type: str) -> list[dict[str, Any]]:
    async with tenant_session(app, tenant_id) as session:
        rows = await session.scalars(select(AuditLog).where(AuditLog.event_type == event_type))
        return [dict(row.payload) for row in rows]


async def _assumed_by(app: Sessions, tenant_id: uuid.UUID, chat: Chat, person: Person) -> None:
    async with tenant_session(app, tenant_id) as session:
        await session.execute(
            update(Handoff).where(Handoff.id == chat.handoff_id).values(
                status=HandoffStatus.ASSUMED, assumed_by=person.user_id,
                assumed_at=datetime.now(UTC), assumed_via="panel",
            )
        )  # fmt: skip


# --- Histórico e assumir ------------------------------------------------------------------------


async def test_history_separates_authors_and_follows_roles(
    panel: PanelClient, team: Team, app_sessions: Sessions
) -> None:
    chat = await create_chat(app_sessions, team.tenant_id)
    async with tenant_session(app_sessions, team.tenant_id) as session:
        for origin, body, author in (
            (MessageOrigin.ASSISTANT, "Resposta do assistente", None),
            (MessageOrigin.PANEL, "Resposta da gestora", team.gestor.user_id),
            (MessageOrigin.BUSINESS_APP, "Resposta pelo celular", None),
        ):
            session.add(Message(
                tenant_id=team.tenant_id, conversation_id=chat.conversation_id, body=body,
                direction=Direction.OUTBOUND, kind="text", origin=origin, sent_by_user_id=author,
            ))  # fmt: skip
    enter(panel, team.gestor)
    page = panel.get(f"/painel/passagens/{chat.handoff_id}")
    assert page.status_code == 200, page.text
    for css, text in (
        ("fala cliente", "Quero falar com alguém"), ("fala ia", "Resposta do assistente"),
        ("fala equipe", "Resposta da gestora"), ("fala business", "Resposta pelo celular"),
    ):  # fmt: skip
        assert css in page.text and text in page.text
    assert "Gestora Ana" in page.text and "Pelo app WhatsApp Business" in page.text
    assert "data-mesa" in page.text and 'id="fila"' in page.text  # layout dividido

    enter(panel, team.corretor)  # passagem aberta: o pedido e Assumir, sem o histórico
    pending = panel.get(f"/painel/passagens/{chat.handoff_id}")
    assert pending.status_code == 200
    assert "Assuma a passagem para ver o histórico" in pending.text
    assert "Resposta da gestora" not in pending.text

    enter(panel, team.outro)
    assert assume(panel, chat).status_code == 303
    enter(panel, team.corretor)  # agora é da colega: 403 em tudo da conversa
    assert panel.get(f"/painel/passagens/{chat.handoff_id}").status_code == 403
    assert panel.get(f"/painel/conversas/{chat.conversation_id}/linha").status_code == 403
    assert str(chat.handoff_id) not in panel.get("/painel/passagens?show=todas").text


async def test_assume_from_pane_applies_takeover_minutes_and_shows_conflict(
    panel: PanelClient, team: Team, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    await _set_tenant(ops_sessions, team.tenant_id, human_takeover_minutes=30)
    chat = await create_chat(app_sessions, team.tenant_id)
    enter(panel, team.corretor)
    pane = panel.post(
        f"/painel/passagens/{chat.handoff_id}/assumir", {"onde": "conversa"}, headers=HX
    )
    assert pane.status_code == 200, pane.text
    assert 'name="text"' in pane.text and "Assumida por você" in pane.text
    async with tenant_session(app_sessions, team.tenant_id) as session:
        conversation = await session.get(Conversation, chat.conversation_id)
    assert conversation is not None and conversation.muted_until is not None
    expected = panel.clock() + timedelta(minutes=30)
    assert abs((conversation.muted_until - expected).total_seconds()) < 120  # D087, não 24 h

    enter(panel, team.gestor)  # perdeu a corrida: vê quem assumiu, na própria conversa
    late = panel.post(
        f"/painel/passagens/{chat.handoff_id}/assumir", {"onde": "conversa"}, headers=HX
    )
    assert late.status_code == 409
    assert "Corretor Bruno assumiu esta passagem antes." in late.text
    enter(panel, team.outro)  # corretor que perdeu e não vê mais a passagem
    lost = panel.post(
        f"/painel/passagens/{chat.handoff_id}/assumir", {"onde": "conversa"}, headers=HX
    )
    assert lost.status_code == 409 and "Corretor Bruno assumiu esta passagem antes." in lost.text


# --- Responder ----------------------------------------------------------------------------------


async def test_reply_is_idempotent_audited_and_keeps_pii_out_of_logs(
    panel: PanelClient, team: Team, app_sessions: Sessions
) -> None:
    chat = await create_chat(app_sessions, team.tenant_id)
    enter(panel, team.corretor)
    assume(panel, chat)
    client_id, text = uuid.uuid4(), "Olá! A casa tem garagem para dois carros."
    with capture_logs() as logs:
        first = send(panel, chat, text, client_id=client_id, htmx=True)
        again = send(panel, chat, text, client_id=client_id, htmx=True)
    assert first.status_code == 200 and again.status_code == 200, first.text
    assert "Mensagem enviada." in first.text and text in first.text
    sent = await _outbound(app_sessions, team.tenant_id, chat.conversation_id)
    assert [m.body for m in sent] == [text]  # o mesmo client_id não duplica
    assert sent[0].client_id == client_id and sent[0].origin == MessageOrigin.PANEL
    assert sent[0].sent_by_user_id == team.corretor.user_id
    audit = await _audit(app_sessions, team.tenant_id, "panel_message_sent")
    assert (
        audit and audit[0]["via"] == "panel" and audit[0]["user_id"] == str(team.corretor.user_id)
    )
    dumped = repr(logs)
    assert text not in dumped and "Cliente Teste" not in dumped  # nada de texto ou nome no log

    plain = send(panel, chat, "Sem JS também funciona.")
    assert plain.status_code == 303
    assert (
        plain.headers["location"] == f"/painel/passagens/{chat.handoff_id}?show=abertas&ok=enviada"
    )
    empty = send(panel, chat, "   ", htmx=True)
    assert empty.status_code == 422 and "Escreva a mensagem antes de enviar." in empty.text


async def test_failed_delivery_is_shown_in_the_timeline(
    panel: PanelClient, team: Team, app_sessions: Sessions
) -> None:
    from app.adapters.whatsapp import GatewayError  # noqa: PLC0415 - só neste teste
    from app.models import WhatsAppAccount  # noqa: PLC0415
    from app.workers.channel import seal_token  # noqa: PLC0415
    from tests.integration.app_client import KEYRING  # noqa: PLC0415

    async with tenant_session(app_sessions, team.tenant_id) as session:
        session.add(WhatsAppAccount(
            tenant_id=team.tenant_id, phone_number_id=uuid.uuid4().hex,
            display_phone="+551130000000",
            access_token_enc=seal_token(KEYRING, team.tenant_id, "token"),
        ))  # fmt: skip
    state: Any = panel.app.state
    state.gateway.fail_with = GatewayError(
        "recipient phone +5511977776655 not on WhatsApp", retryable=False
    )
    chat = await create_chat(app_sessions, team.tenant_id, phone=REAL_PHONE)
    enter(panel, team.corretor)
    assume(panel, chat)
    pane = send(panel, chat, "Vai falhar", htmx=True)
    assert pane.status_code == 200
    assert "Não entregue" in pane.text and "fala equipe falhou" in pane.text
    assert "O canal recusou a mensagem" in pane.text
    assert REAL_PHONE not in pane.text.split("Não entregue", 1)[1]  # motivo mascarado
    [message] = await _outbound(app_sessions, team.tenant_id, chat.conversation_id)
    assert message.delivery_status == "failed"


async def test_whatsapp_window_offers_only_approved_templates(
    panel: PanelClient, team: Team, app_sessions: Sessions
) -> None:
    old = datetime.now(UTC) - timedelta(hours=24, minutes=1)
    chat = await create_chat(app_sessions, team.tenant_id, last_inbound=old)
    enter(panel, team.corretor)
    assume(panel, chat)
    page = panel.get(f"/painel/passagens/{chat.handoff_id}")
    assert "Janela de 24 h encerrada" in page.text and 'name="text"' not in page.text
    assert "retomada_atendimento" in page.text and "retomada_visita" in page.text
    refused = send(panel, chat, "Ainda quer a casa?", htmx=True)
    assert refused.status_code == 422
    assert "só modelo aprovado" in refused.text
    bad = panel.post(
        f"/painel/conversas/{chat.conversation_id}/modelo",
        {"template": "inventado", "client_id": str(uuid.uuid4())}, headers=HX,
    )  # fmt: skip
    assert bad.status_code == 422 and "Modelo indisponível" in bad.text
    ok = panel.post(
        f"/painel/conversas/{chat.conversation_id}/modelo",
        {"template": "retomada_atendimento", "client_id": str(uuid.uuid4())},
    )  # fmt: skip
    assert ok.status_code == 303 and ok.headers["location"].endswith("ok=modelo")
    [message] = await _outbound(app_sessions, team.tenant_id, chat.conversation_id)
    assert message.kind == MessageKind.TEMPLATE.value
    assert message.delivery_status == "simulated"  # número do simulador nunca sai para a Meta
    audit = await _audit(app_sessions, team.tenant_id, "panel_template_sent")
    assert audit[0]["template"] == "retomada_atendimento"


async def test_property_card_comes_only_from_the_server_template(
    panel: PanelClient, team: Team, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    await seed_catalog(ops_sessions, app_sessions, team.tenant_id)
    chat = await create_chat(app_sessions, team.tenant_id)
    enter(panel, team.corretor)
    assume(panel, chat)
    found = panel.get(
        f"/painel/conversas/{chat.conversation_id}/imoveis", params={"property_code": "casa0"}
    )
    assert found.status_code == 200 and "CASA01" in found.text
    sent = panel.post(
        f"/painel/conversas/{chat.conversation_id}/ficha",
        {"property_code": "casa01", "client_id": str(uuid.uuid4())},
    )  # fmt: skip
    assert sent.status_code == 303 and sent.headers["location"].endswith("ok=ficha")
    async with tenant_session(app_sessions, team.tenant_id) as session:
        tenant = await session.get(Tenant, team.tenant_id)
        assert tenant is not None
        prop = await session.scalar(
            select(Property).where(
                Property.snapshot_id == tenant.active_snapshot_id, Property.code == "CASA01"
            )
        )
        assert prop is not None
        expected = render_brief(prop.to_data(), [Modality(m) for m in tenant.modalities])
    [message] = await _outbound(app_sessions, team.tenant_id, chat.conversation_id)
    assert message.body == expected and LEGAL_NOTICE in message.body
    assert await _audit(app_sessions, team.tenant_id, "panel_property_card_sent")
    missing = panel.post(
        f"/painel/conversas/{chat.conversation_id}/ficha",
        {"property_code": "NADA", "client_id": str(uuid.uuid4())},
    )  # fmt: skip
    assert missing.status_code == 404


async def test_contact_shows_only_after_assuming_and_opt_out_blocks(
    panel: PanelClient, team: Team, app_sessions: Sessions
) -> None:
    chat = await create_chat(
        app_sessions, team.tenant_id, phone=REAL_PHONE, opted_out=datetime.now(UTC)
    )
    enter(panel, team.corretor)
    assert REAL_PHONE not in panel.get("/painel/passagens").text  # D071: só depois de assumir
    assert REAL_PHONE not in panel.get(f"/painel/passagens/{chat.handoff_id}").text
    assume(panel, chat)
    page = panel.get(f"/painel/passagens/{chat.handoff_id}")
    assert REAL_PHONE in page.text
    assert (
        "pediu para não receber mensagens (PARAR)" in page.text and 'name="text"' not in page.text
    )
    refused = send(panel, chat, htmx=True)
    assert refused.status_code == 409 and "PARAR" in refused.text
    assert await _outbound(app_sessions, team.tenant_id, chat.conversation_id) == []


# --- RBAC, desfecho, reatribuir, devolver ------------------------------------------------------


async def test_broker_acts_only_on_own_conversations_manager_on_all(
    panel: PanelClient, team: Team, app_sessions: Sessions
) -> None:
    chat = await create_chat(app_sessions, team.tenant_id)
    enter(panel, team.outro)
    assume(panel, chat)
    enter(panel, team.corretor)
    conv, handoff = chat.conversation_id, chat.handoff_id
    assert send(panel, chat).status_code == 403
    assert (
        panel.post(f"/painel/passagens/{handoff}/desfecho", {"outcome": "won"}).status_code == 403
    )
    assert panel.post(f"/painel/conversas/{conv}/devolver").status_code == 403
    assert panel.post(
        f"/painel/passagens/{handoff}/reatribuir", {"user_id": str(team.corretor.user_id)}
    ).status_code == 403  # fmt: skip
    assert (
        panel.get(f"/painel/conversas/{conv}/imoveis", params={"property_code": "x"}).status_code
        == 403
    )

    enter(panel, team.gestor)
    moved = panel.post(
        f"/painel/passagens/{handoff}/reatribuir", {"user_id": str(team.corretor.user_id)}
    )
    assert moved.status_code == 303 and moved.headers["location"].endswith("ok=reatribuida")
    [audit] = await _audit(app_sessions, team.tenant_id, "handoff_reassigned")
    assert audit["via"] == "panel" and audit["to"] == str(team.corretor.user_id)
    stranger = panel.post(f"/painel/passagens/{handoff}/reatribuir", {"user_id": str(uuid.uuid4())})
    assert stranger.status_code == 422

    enter(panel, team.corretor)  # agora é dele: responde, devolve à IA e marca o desfecho
    assert panel.get(f"/painel/passagens/{handoff}").status_code == 200
    assert send(panel, chat).status_code == 303
    back = panel.post(
        f"/painel/conversas/{conv}/devolver", {"next": f"/painel/passagens/{handoff}"}
    )
    assert back.status_code == 303 and back.headers["location"] == f"/painel/passagens/{handoff}"
    assert await _audit(app_sessions, team.tenant_id, "assistant_resumed")
    won = panel.post(f"/painel/passagens/{handoff}/desfecho", {"outcome": "won"})
    assert won.status_code == 303
    again = panel.post(f"/painel/passagens/{handoff}/desfecho", {"outcome": "lost"})
    assert again.status_code == 409  # já encerrada com desfecho: mesma regra do app


async def test_open_handoff_needs_assuming_before_outcome(
    panel: PanelClient, team: Team, app_sessions: Sessions
) -> None:
    chat = await create_chat(app_sessions, team.tenant_id)
    enter(panel, team.gestor)
    response = panel.post(f"/painel/passagens/{chat.handoff_id}/desfecho", {"outcome": "won"})
    assert response.status_code == 409
    assert "Assuma a passagem antes" in response.text
    assert send(panel, chat).status_code == 409  # gestor também precisa assumir para responder


# --- Situação da imobiliária -------------------------------------------------------------------


async def test_out_of_service_is_read_only(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    team = await create_team(ops_sessions, app_sessions, TenantStatus.SUSPENDED)
    chat = await create_chat(app_sessions, team.tenant_id)
    await _assumed_by(app_sessions, team.tenant_id, chat, team.corretor)
    enter(panel, team.corretor)
    page = panel.get(f"/painel/passagens/{chat.handoff_id}")
    assert page.status_code == 200
    assert "Quero falar com alguém" in page.text  # histórico continua à vista
    assert "fora de serviço" in page.text and 'name="text"' not in page.text
    assert "só para consulta" in page.text  # aviso da casca (D097)
    assert send(panel, chat).status_code == 403
    assert panel.post(
        f"/painel/conversas/{chat.conversation_id}/ficha",
        {"property_code": "CASA01", "client_id": str(uuid.uuid4())},
    ).status_code == 403  # fmt: skip
    assert await _outbound(app_sessions, team.tenant_id, chat.conversation_id) == []


@pytest.mark.parametrize("status", [TenantStatus.ONBOARDING, TenantStatus.SHADOW])
async def test_onboarding_and_shadow_block_sending_with_guidance(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions, status: TenantStatus
) -> None:
    team = await create_team(ops_sessions, app_sessions, status)
    chat = await create_chat(app_sessions, team.tenant_id)
    enter(panel, team.corretor)
    assert assume(panel, chat).status_code == 303  # assumir continua possível (D098)
    page = panel.get(f"/painel/passagens/{chat.handoff_id}")
    assert "ainda não atende clientes" in page.text and "Modo sombra" in page.text
    assert 'name="text"' not in page.text
    refused = send(panel, chat, htmx=True)
    assert refused.status_code == 409 and "ainda não atende clientes" in refused.text
    assert await _outbound(app_sessions, team.tenant_id, chat.conversation_id) == []


# --- Isolamento e CSRF --------------------------------------------------------------------------


async def test_other_tenant_reaches_nothing(
    panel: PanelClient, team: Team, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    await seed_catalog(ops_sessions, app_sessions, team.tenant_id)
    chat = await create_chat(app_sessions, team.tenant_id)
    await _assumed_by(app_sessions, team.tenant_id, chat, team.corretor)
    rival = await create_team(ops_sessions, app_sessions)
    enter(panel, rival.gestor)
    conv, handoff, member = chat.conversation_id, chat.handoff_id, team.corretor.user_id
    reads = [
        f"/painel/passagens/{handoff}", f"/painel/passagens/{handoff}/conversa",
        f"/painel/conversas/{conv}/linha", f"/painel/conversas/{conv}/imoveis?property_code=CASA",
    ]  # fmt: skip
    for url in reads:
        assert panel.get(url).status_code == 404, url
    writes: list[tuple[str, dict[str, str]]] = [
        (f"/painel/conversas/{conv}/mensagens", {"text": "oi", "client_id": str(uuid.uuid4())}),
        (f"/painel/conversas/{conv}/modelo",
         {"template": "retomada_atendimento", "client_id": str(uuid.uuid4())}),
        (f"/painel/conversas/{conv}/ficha",
         {"property_code": "CASA01", "client_id": str(uuid.uuid4())}),
        (f"/painel/passagens/{handoff}/reatribuir", {"user_id": str(member)}),
        (f"/painel/conversas/{conv}/devolver", {}),
        (f"/painel/passagens/{handoff}/desfecho", {"outcome": "won"}),
        (f"/painel/passagens/{handoff}/assumir", {}),
    ]  # fmt: skip
    for url, body in writes:
        assert panel.post(url, body).status_code == 404, url
        assert panel.post(url, body, headers=HX).status_code == 404, url
    assert "Quero falar com alguém" not in panel.get("/painel/passagens?show=todas").text
    assert await _outbound(app_sessions, team.tenant_id, conv) == []
    async with tenant_session(app_sessions, team.tenant_id) as session:
        h = await session.get(Handoff, handoff)
    assert h is not None and h.assumed_by == member and h.outcome is None


async def test_every_new_post_requires_csrf(
    panel: PanelClient, team: Team, app_sessions: Sessions
) -> None:
    chat = await create_chat(app_sessions, team.tenant_id)
    await _assumed_by(app_sessions, team.tenant_id, chat, team.gestor)
    enter(panel, team.gestor)
    conv, handoff = chat.conversation_id, chat.handoff_id
    urls = [
        f"/painel/conversas/{conv}/mensagens", f"/painel/conversas/{conv}/modelo",
        f"/painel/conversas/{conv}/ficha", f"/painel/passagens/{handoff}/reatribuir",
        f"/painel/conversas/{conv}/devolver", f"/painel/passagens/{handoff}/assumir",
        f"/painel/passagens/{handoff}/desfecho",
    ]  # fmt: skip
    body = {"text": "oi", "client_id": str(uuid.uuid4()), "outcome": "won",
            "template": "retomada_atendimento", "property_code": "CASA01",
            "user_id": str(team.corretor.user_id)}  # fmt: skip
    for url in urls:
        forged = panel.http.post(url, data=body, follow_redirects=False)
        assert forged.status_code == 403, url
        wrong = panel.http.post(url, data={**body, "csrf": "x" * 32}, follow_redirects=False)
        assert wrong.status_code == 403, url
    assert await _outbound(app_sessions, team.tenant_id, conv) == []


# --- Tempo real ---------------------------------------------------------------------------------


def _stream(panel: PanelClient) -> str:
    response = panel.http.get("/painel/stream")
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/event-stream")
    return response.text


def _while_streaming(panel: PanelClient, action: Callable[[], Any], delay: float = 0.6) -> str:
    """Abre o stream do painel e, com ele aberto, executa `action` noutro fio."""

    def later() -> Any:
        time.sleep(delay)
        return action()

    with ThreadPoolExecutor(max_workers=2) as pool:
        stream = pool.submit(_stream, panel)
        done = pool.submit(later)
        done.result()
        return stream.result()


def _message(panel: PanelClient, team: Team, chat: Chat, author: Person) -> Callable[[], Any]:
    state: Any = panel.app.state

    def act() -> Any:
        return panel.run(lambda: record_outbound(
            state.sessions, team.tenant_id, chat.conversation_id, "texto que não vai no evento",
            Delivery(f"test:{uuid.uuid4()}", "sent"), now=datetime.now(UTC),
            event_type="panel_message_sent", audit_payload={}, snapshot_hash=None,
            audit_text=None, author=Author(author.user_id),
        ))  # fmt: skip

    return act


async def _subscribers(panel: PanelClient, tenant_id: uuid.UUID) -> int:
    state: Any = panel.app.state
    numsub = await state.redis.pubsub_numsub(app_events.channel(tenant_id))
    return int(numsub[0][1])


async def test_stream_filters_by_role_and_never_carries_text(
    panel: PanelClient, team: Team, app_sessions: Sessions
) -> None:
    visible = await create_chat(app_sessions, team.tenant_id)
    hidden = await create_chat(app_sessions, team.tenant_id)
    await _assumed_by(app_sessions, team.tenant_id, hidden, team.outro)
    state: Any = panel.app.state
    enter(panel, team.corretor)

    def act() -> None:
        panel.run(lambda: state.handoffs.assume(
            team.tenant_id, visible.handoff_id, team.corretor.user_id, via="panel"
        ))  # fmt: skip
        _message(panel, team, hidden, team.outro)()

    text = _while_streaming(panel, act)
    assert text.startswith(": conectado")
    assert "event: passagem.atualizada" in text and str(visible.handoff_id) in text
    assert str(hidden.conversation_id) not in text  # conversa da colega: nada
    assert ": ping" in text

    enter(panel, team.gestor)
    text = _while_streaming(panel, _message(panel, team, hidden, team.outro))
    assert "event: mensagem.nova" in text and str(hidden.conversation_id) in text
    assert "texto que não vai no evento" not in text  # o evento só avisa; o HTML vem da rota
    assert panel.run(_subscribers, panel, team.tenant_id) == 0  # assinatura fechada no fim


async def test_stream_of_other_tenant_hears_nothing_and_logout_closes(
    panel: PanelClient, team: Team, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    chat = await create_chat(app_sessions, team.tenant_id)
    rival = await create_team(ops_sessions, app_sessions)
    enter(panel, rival.gestor)
    text = _while_streaming(panel, _message(panel, team, chat, team.gestor))
    assert "event:" not in text and ": ping" in text

    enter(panel, team.gestor)
    started = time.monotonic()
    text = _while_streaming(panel, lambda: panel.post("/sair"), delay=0.3)
    assert "event: sessao.revogada" in text  # sessão do painel encerrada: o stream fecha
    assert time.monotonic() - started < 3.0
    assert panel.get("/painel/stream").status_code == 303  # sem sessão: login


async def test_fragments_refresh_queue_counts_and_timeline(
    panel: PanelClient, team: Team, app_sessions: Sessions
) -> None:
    first = await create_chat(app_sessions, team.tenant_id)
    second = await create_chat(app_sessions, team.tenant_id)
    enter(panel, team.gestor)
    assume(panel, first)
    queue = panel.get(
        "/painel/passagens/fila", params={"show": "todas", "atual": str(first.handoff_id)}
    )
    assert queue.status_code == 200
    assert 'data-contagem="abertas">2<' in queue.text and 'data-contagem="todas">2<' in queue.text
    assert 'data-contagem="sem-desfecho">1<' in queue.text
    assert f'id="passagem-{first.handoff_id}"' in queue.text and 'aria-current="true"' in queue.text
    assert str(second.handoff_id) in queue.text
    send(panel, first, "Nova resposta")
    timeline = panel.get(f"/painel/conversas/{first.conversation_id}/linha")
    assert timeline.status_code == 200 and "Nova resposta" in timeline.text
    assert "<html" not in timeline.text  # só o pedaço, sem a casca

    enter(panel, team.corretor)  # corretor: só as abertas e as dele nas contagens
    queue = panel.get("/painel/passagens/fila", params={"show": "todas"})
    assert 'data-contagem="todas">1<' in queue.text and str(first.handoff_id) not in queue.text


async def test_unknown_messages_in_redis_are_ignored(panel: PanelClient, team: Team) -> None:
    """Só os 6 tipos do contrato passam; lixo no canal não chega ao navegador."""
    enter(panel, team.gestor)
    state: Any = panel.app.state

    def junk() -> Any:
        return panel.run(
            state.redis.publish, app_events.channel(team.tenant_id), '{"type": "script.injetado"}'
        )

    text = _while_streaming(panel, junk)
    assert "script.injetado" not in text and "event:" not in text
