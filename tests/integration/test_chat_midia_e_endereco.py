"""D101: imagem no chat (app, painel e chat do site) e endereço privado do imóvel.

Cobre o caminho inteiro: magic bytes, 5 MB, EXIF/GPS fora do arquivo gravado e do despachado,
RBAC entre corretores, FORCE RLS entre imobiliárias, estados do tenant, janela de 24 h,
`client_id` idempotente, audit_log sem PII, rota sem cache, expurgo por retenção e o endereço
que nunca chega ao cliente (só à equipe e ao link do mapa)."""

from __future__ import annotations

import io
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from httpx2 import Response
from PIL import Image
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncEngine
from structlog.testing import capture_logs

from app.adapters.media_storage import MediaStorage, MediaStorageError
from app.adapters.whatsapp import FakeWhatsAppGateway
from app.core.config import Settings
from app.core.rls import tenant_session
from app.domain import media, webchat
from app.domain.catalog import maps_query
from app.domain.modality import Modality
from app.domain.render import render_brief
from app.models import (
    AuditLog,
    Booking,
    Conversation,
    ConversationMedia,
    Message,
    Property,
    Resource,
    Tenant,
    TenantMember,
    WhatsAppAccount,
)
from app.models.enums import Direction, MessageKind, MessageOrigin, TenantStatus
from app.workers.channel import seal_token
from app.workers.media_purge import purge_tenant, tenants_with_expired_media
from tests.integration.app_client import (
    API,
    KEYRING,
    AppClient,
    Chat,
    Sessions,
    Team,
    app_client,
    create_chat,
    create_team,
    seed_catalog,
)
from tests.integration.panel_client import PanelClient, panel_client

pytestmark = pytest.mark.integration
REAL_PHONE = "+5511977770101"
GPS_IFD = 0x8825
MAKE, MODEL = 0x010F, 0x0110
HX = {"HX-Request": "true"}


@pytest.fixture
def client(settings: Settings) -> Iterator[AppClient]:
    with app_client(settings) as c:
        yield c


@pytest.fixture
def panel(settings: Settings) -> Iterator[PanelClient]:
    with panel_client(settings) as client:
        client.clock.now = datetime.now(UTC)
        state: Any = client.app.state
        state.gateway = FakeWhatsAppGateway()
        state.handoffs.gateway = state.gateway
        yield client


@pytest.fixture
async def team(app_sessions: Sessions, ops_sessions: Sessions) -> Team:
    return await create_team(ops_sessions, app_sessions)


# --- Ajudantes ----------------------------------------------------------------------------------


def photo(size: tuple[int, int] = (64, 48)) -> bytes:
    """JPEG de celular: câmera, modelo e coordenadas GPS no EXIF."""
    exif = Image.Exif()
    exif[MAKE], exif[MODEL] = "CameraEspia", "Modelo X"
    exif.get_ifd(GPS_IFD).update({1: "S", 2: (23.0, 33.0, 1.0), 3: "W", 4: (46.0, 37.0, 59.0)})
    buffer = io.BytesIO()
    Image.new("RGB", size, (20, 120, 200)).save(buffer, format="JPEG", exif=exif)
    return buffer.getvalue()


def assert_clean(content: bytes) -> None:
    with Image.open(io.BytesIO(content)) as image:
        image.load()
        exif = image.getexif()
        assert MAKE not in exif and MODEL not in exif
        assert not exif.get_ifd(GPS_IFD)
        assert "exif" not in image.info


def _code(response: Response) -> str:
    return str(response.json()["error"]["code"])


def upload(
    client: AppClient, conversation_id: uuid.UUID, content: bytes, *,
    caption: str | None = None, client_id: uuid.UUID | None = None,
    name: str = "foto.jpg", mime: str = "image/jpeg", token: str | None = None,
) -> Response:  # fmt: skip
    data = {"client_id": str(client_id or uuid.uuid4())}
    if caption is not None:
        data["caption"] = caption
    return client.http.post(
        f"{API}/conversas/{conversation_id}/mensagens/imagem", data=data,
        files={"file": (name, content, mime)}, headers=client._headers(token),
    )  # fmt: skip


def storage_of(http: Any) -> MediaStorage:
    storage: MediaStorage = http.app.state.media
    return storage


async def _whatsapp(app: Sessions, tenant_id: uuid.UUID) -> None:
    async with tenant_session(app, tenant_id) as session:
        session.add(WhatsAppAccount(
            tenant_id=tenant_id, phone_number_id=uuid.uuid4().hex, display_phone="+551130000000",
            access_token_enc=seal_token(KEYRING, tenant_id, "token"),
        ))  # fmt: skip


async def _media(app: Sessions, tenant_id: uuid.UUID) -> list[ConversationMedia]:
    async with tenant_session(app, tenant_id) as session:
        return list(await session.scalars(select(ConversationMedia)))


async def _audit(app: Sessions, tenant_id: uuid.UUID, event: str) -> list[dict[str, Any]]:
    async with tenant_session(app, tenant_id) as session:
        rows = await session.scalars(select(AuditLog).where(AuditLog.event_type == event))
        return [dict(row.payload) for row in rows]


async def _set_tenant(ops: Sessions, tenant_id: uuid.UUID, **values: object) -> None:
    async with ops() as session, session.begin():
        await session.execute(update(Tenant).where(Tenant.id == tenant_id).values(**values))


async def _assumed_chat(client: AppClient, app: Sessions, team: Team, **kw: Any) -> Chat:
    chat = await create_chat(app, team.tenant_id, **kw)
    client.login(team.corretor)
    assert client.post(f"/passagens/{chat.handoff_id}/assumir").status_code == 200
    return chat


# --- Envio pelo app ----------------------------------------------------------------------------


async def test_image_goes_out_without_metadata_and_is_served_privately(
    client: AppClient, team: Team, app_sessions: Sessions
) -> None:
    await _whatsapp(app_sessions, team.tenant_id)
    chat = await _assumed_chat(client, app_sessions, team, phone=REAL_PHONE)
    original = photo()
    with capture_logs() as logs:
        sent = upload(client, chat.conversation_id, original, caption="Fachada da casa")
    assert sent.status_code == 200, sent.text
    body = sent.json()
    assert body["kind"] == "image" and body["text"] == "Fachada da casa"
    image = body["image"]
    assert image["mime_type"] == "image/jpeg" and image["expired"] is False
    assert image["url"] == f"{API}/midias/{image['id']}"

    dispatched = client.gateway.images
    assert len(dispatched) == 1 and dispatched[0].to == REAL_PHONE.lstrip("+")
    assert dispatched[0].image is not None
    assert_clean(dispatched[0].image.content)  # o que sai para a Meta já vai limpo

    got = client.http.get(image["url"], headers=client._headers(None))
    assert got.status_code == 200
    assert got.headers["cache-control"].startswith("private, no-store")
    assert got.headers["content-type"] == "image/jpeg"
    assert got.headers["x-content-type-options"] == "nosniff"
    assert_clean(got.content)
    assert got.content == dispatched[0].image.content

    [record] = await _media(app_sessions, team.tenant_id)
    assert record.storage_key.startswith(f"{team.tenant_id}/")
    assert record.size_bytes == len(got.content)
    expected = datetime.now(UTC) + timedelta(days=90)
    assert abs((record.expires_at - expected).total_seconds()) < 300
    [audit] = await _audit(app_sessions, team.tenant_id, "app_image_sent")
    assert audit["media_id"] == str(record.id) and audit["sha256"] == record.sha256
    assert audit["user_id"] == str(team.corretor.user_id)
    phone = REAL_PHONE.lstrip("+")
    assert phone not in repr(audit) and "Cliente Teste" not in repr(audit)  # sem PII na trilha
    dumped = repr(logs)
    for secret in (phone, "Fachada da casa", "Cliente Teste", "CameraEspia"):
        assert secret not in dumped  # nada de telefone, nome ou texto no log da aplicação

    history = client.get(f"/conversas/{chat.conversation_id}/mensagens").json()
    item = next(m for m in history["items"] if m["kind"] == "image")
    assert item["image"]["id"] == image["id"]


async def test_fake_jpeg_and_oversize_are_refused_before_storing(
    client: AppClient, team: Team, app_sessions: Sessions
) -> None:
    chat = await _assumed_chat(client, app_sessions, team)
    script = b"<html><script>alert('x')</script></html>"
    fake = upload(client, chat.conversation_id, script, name="foto.jpg", mime="image/jpeg")
    assert fake.status_code == 415 and _code(fake) == "MEDIA_UNSUPPORTED_TYPE"
    gif = upload(client, chat.conversation_id, b"GIF89a" + b"\0" * 64, mime="image/gif")
    assert gif.status_code == 415
    big = b"\xff\xd8\xff" + b"\0" * media.MAX_BYTES
    too_big = upload(client, chat.conversation_id, big)
    assert too_big.status_code == 413 and _code(too_big) == "MEDIA_TOO_LARGE"
    empty = upload(client, chat.conversation_id, b"")
    assert empty.status_code == 422
    long_caption = upload(client, chat.conversation_id, photo(), caption="x" * 1025)
    assert long_caption.status_code == 422 and _code(long_caption) == "VALIDATION_ERROR"
    assert await _media(app_sessions, team.tenant_id) == []
    assert await _audit(app_sessions, team.tenant_id, "app_image_sent") == []


async def test_same_client_id_sends_once(
    client: AppClient, team: Team, app_sessions: Sessions
) -> None:
    chat = await _assumed_chat(client, app_sessions, team)
    client_id = uuid.uuid4()
    first = upload(client, chat.conversation_id, photo(), client_id=client_id)
    again = upload(client, chat.conversation_id, photo(), client_id=client_id)
    assert first.status_code == 200 and again.status_code == 200, again.text
    assert first.json()["id"] == again.json()["id"]
    assert len(await _media(app_sessions, team.tenant_id)) == 1


async def test_window_and_stop_rules_apply_to_images(
    client: AppClient, team: Team, app_sessions: Sessions
) -> None:
    old = datetime.now(UTC) - timedelta(hours=24, minutes=1)
    closed = await _assumed_chat(client, app_sessions, team, last_inbound=old)
    expired = upload(client, closed.conversation_id, photo())
    assert expired.status_code == 422 and _code(expired) == "WHATSAPP_WINDOW_EXPIRED"
    stopped = await _assumed_chat(client, app_sessions, team, opted_out=datetime.now(UTC))
    assert upload(client, stopped.conversation_id, photo()).status_code == 409
    assert await _media(app_sessions, team.tenant_id) == []


async def test_broker_cannot_send_or_read_a_colleagues_conversation(
    client: AppClient, team: Team, app_sessions: Sessions
) -> None:
    chat = await create_chat(app_sessions, team.tenant_id)
    client.login(team.gestor)
    not_assumed = upload(client, chat.conversation_id, photo())
    assert not_assumed.status_code == 409 and _code(not_assumed) == "HANDOFF_NOT_ASSUMED"
    client.login(team.corretor)
    client.post(f"/passagens/{chat.handoff_id}/assumir")
    url = upload(client, chat.conversation_id, photo()).json()["image"]["url"]

    other = client.login(team.outro)["access_token"]
    assert upload(client, chat.conversation_id, photo(), token=other).status_code == 403
    assert client.http.get(url, headers=client._headers(other)).status_code == 403
    manager = client.login(team.gestor)["access_token"]
    assert client.http.get(url, headers=client._headers(manager)).status_code == 200
    assert client.http.get(url).status_code == 401  # sem Bearer, nada
    assert len(await _media(app_sessions, team.tenant_id)) == 1


async def test_other_tenant_reaches_no_image(
    client: AppClient, team: Team, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    chat = await _assumed_chat(client, app_sessions, team)
    url = upload(client, chat.conversation_id, photo()).json()["image"]["url"]
    rival = await create_team(ops_sessions, app_sessions)
    token = client.login(rival.gestor)["access_token"]
    stolen = client.http.get(url, headers=client._headers(token))
    assert stolen.status_code == 404
    pushed = upload(client, chat.conversation_id, photo(), token=token)
    assert pushed.status_code == 404
    assert await _media(app_sessions, rival.tenant_id) == []
    assert len(await _media(app_sessions, team.tenant_id)) == 1


@pytest.mark.parametrize("status", [TenantStatus.SUSPENDED, TenantStatus.ARCHIVED])
async def test_out_of_service_reads_but_does_not_send(
    client: AppClient, team: Team, app_sessions: Sessions, ops_sessions: Sessions,
    status: TenantStatus,
) -> None:  # fmt: skip
    chat = await _assumed_chat(client, app_sessions, team)
    url = upload(client, chat.conversation_id, photo()).json()["image"]["url"]
    await _set_tenant(ops_sessions, team.tenant_id, status=status)
    refused = upload(client, chat.conversation_id, photo())
    assert refused.status_code == 403 and _code(refused) == "TENANT_OUT_OF_SERVICE"
    assert client.http.get(url, headers=client._headers(None)).status_code == 200
    assert len(await _media(app_sessions, team.tenant_id)) == 1


@pytest.mark.parametrize("status", [TenantStatus.ONBOARDING, TenantStatus.SHADOW])
async def test_tenant_not_active_cannot_send_images(
    client: AppClient, app_sessions: Sessions, ops_sessions: Sessions, status: TenantStatus
) -> None:
    team = await create_team(ops_sessions, app_sessions, status=status)
    chat = await _assumed_chat(client, app_sessions, team)
    refused = upload(client, chat.conversation_id, photo())
    assert refused.status_code == 409 and _code(refused) == "TENANT_NOT_ACTIVE"
    assert await _media(app_sessions, team.tenant_id) == []


# --- Retenção -----------------------------------------------------------------------------------


async def test_retention_purge_removes_the_file_and_keeps_the_trail(
    client: AppClient, team: Team, app_sessions: Sessions, ops_engine: AsyncEngine
) -> None:
    chat = await _assumed_chat(client, app_sessions, team)
    image = upload(client, chat.conversation_id, photo()).json()["image"]
    [record] = await _media(app_sessions, team.tenant_id)
    storage = storage_of(client.http)
    assert await storage.load(team.tenant_id, record.storage_key)
    later = record.expires_at + timedelta(minutes=1)
    assert team.tenant_id not in await tenants_with_expired_media(ops_engine, datetime.now(UTC))
    assert team.tenant_id in await tenants_with_expired_media(ops_engine, later)

    with capture_logs() as logs:
        assert await purge_tenant(app_sessions, storage, team.tenant_id, now=later) == 1
    assert await purge_tenant(app_sessions, storage, team.tenant_id, now=later) == 0
    [purged] = await _media(app_sessions, team.tenant_id)
    assert purged.purged_at is not None
    with pytest.raises(MediaStorageError):
        await storage.load(team.tenant_id, record.storage_key)
    assert team.tenant_id not in await tenants_with_expired_media(ops_engine, later)
    [trail] = await _audit(app_sessions, team.tenant_id, "media_purged")
    assert trail["images"] == 1 and trail["missing_files"] == 0
    assert await _audit(app_sessions, team.tenant_id, "app_image_sent")  # trilha preservada
    assert record.storage_key not in repr(logs)

    gone = client.http.get(image["url"], headers=client._headers(None))
    assert gone.status_code == 410 and _code(gone) == "MEDIA_PURGED"
    history = client.get(f"/conversas/{chat.conversation_id}/mensagens").json()
    item = next(m for m in history["items"] if m["kind"] == "image")
    assert item["image"]["expired"] is True


async def test_erasing_the_contact_deletes_the_files(
    client: AppClient, team: Team, app_sessions: Sessions, tmp_path: Path
) -> None:
    from app.core.erasure_ledger import ErasureLedger  # noqa: PLC0415 - só neste teste
    from app.workers.subject_rights import erase  # noqa: PLC0415

    chat = await _assumed_chat(client, app_sessions, team, phone="+5500999990777")
    upload(client, chat.conversation_id, photo())
    [record] = await _media(app_sessions, team.tenant_id)
    storage = storage_of(client.http)
    ledger = ErasureLedger(tmp_path / "erasures.jsonl")
    async with tenant_session(app_sessions, team.tenant_id) as session:
        summary = await erase(
            session, tenant_id=team.tenant_id, phone_e164="+5500999990777",
            user_id=team.gestor.user_id, ledger=ledger, now=datetime.now(UTC), storage=storage,
        )  # fmt: skip
    assert summary is not None
    with pytest.raises(MediaStorageError):
        await storage.load(team.tenant_id, record.storage_key)
    assert await _media(app_sessions, team.tenant_id) == []
    [trail] = await _audit(app_sessions, team.tenant_id, "subject_erased")
    assert trail["images"] == 1


# --- Painel -------------------------------------------------------------------------------------


def _enter_panel(panel: PanelClient, team: Team) -> None:
    panel.http.cookies.clear()
    assert panel.login(team.corretor.email, team.corretor.totp_secret).status_code == 303


def _panel_upload(
    panel: PanelClient, chat: Chat, content: bytes, *, htmx: bool = True, csrf: bool = True
) -> Response:  # fmt: skip
    data = {"client_id": str(uuid.uuid4()), "legenda": "Vista da varanda"}
    files = {"imagem": ("foto.jpg", content, "image/jpeg")}
    url = f"/painel/conversas/{chat.conversation_id}/imagem"
    headers = HX if htmx else None
    if not csrf:
        return panel.http.post(url, data=data, files=files, headers=headers)
    return panel.post(url, data, files=files, headers=headers)


async def test_panel_attaches_previews_and_serves_privately(
    panel: PanelClient, team: Team, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    chat = await create_chat(app_sessions, team.tenant_id)
    _enter_panel(panel, team)
    assert panel.post(f"/painel/passagens/{chat.handoff_id}/assumir").status_code == 303
    page = panel.get(f"/painel/passagens/{chat.handoff_id}").text
    assert "Anexar imagem" in page and 'accept="image/jpeg,image/png,image/webp"' in page

    assert _panel_upload(panel, chat, photo(), csrf=False).status_code == 403
    fake = _panel_upload(panel, chat, b"<script>alert(1)</script>")
    assert fake.status_code == 415
    sent = _panel_upload(panel, chat, photo())
    assert sent.status_code == 200, sent.text
    [record] = await _media(app_sessions, team.tenant_id)
    url = f"/painel/midias/{record.id}"
    assert url in sent.text and "Vista da varanda" in sent.text
    plain = _panel_upload(panel, chat, photo(), htmx=False)
    assert plain.status_code == 303 and plain.headers["location"].endswith("ok=imagem")
    [audit, _] = await _audit(app_sessions, team.tenant_id, "panel_image_sent")
    assert audit["via"] == "panel"

    got = panel.get(url)
    assert got.status_code == 200 and got.headers["cache-control"].startswith("private, no-store")
    assert_clean(got.content)

    rival = await create_team(ops_sessions, app_sessions)
    panel.http.cookies.clear()
    assert panel.login(rival.gestor.email, rival.gestor.totp_secret).status_code == 303
    assert panel.get(url).status_code == 404

    storage = storage_of(panel.http)
    later = record.expires_at + timedelta(minutes=1)
    await purge_tenant(app_sessions, storage, team.tenant_id, now=later)
    _enter_panel(panel, team)
    timeline = panel.get(f"/painel/passagens/{chat.handoff_id}").text
    assert media.PURGED_NOTICE in timeline and url not in timeline
    assert panel.get(url).status_code == 410


async def test_panel_composer_is_read_only_when_out_of_service(
    panel: PanelClient, team: Team, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    chat = await create_chat(app_sessions, team.tenant_id)
    _enter_panel(panel, team)
    panel.post(f"/painel/passagens/{chat.handoff_id}/assumir")
    await _set_tenant(ops_sessions, team.tenant_id, status=TenantStatus.SUSPENDED)
    page = panel.get(f"/painel/passagens/{chat.handoff_id}").text
    assert "Anexar imagem" not in page
    refused = _panel_upload(panel, chat, photo())
    assert refused.status_code == 403
    assert await _media(app_sessions, team.tenant_id) == []


# --- Chat do site -------------------------------------------------------------------------------


async def test_webchat_visitor_reads_only_their_own_images(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    from app.demo import seed_listing_demo  # noqa: PLC0415
    from tests.integration.test_webchat_channel import (  # noqa: PLC0415 - ajudantes do canal
        NOW,
        SESSION,
        SITE,
        _api,
        _contact,
        _poll,
        _send,
        _session,
        _setup,
    )

    demo = await seed_listing_demo(ops_sessions, app_sessions, now=NOW)
    key = await _setup(panel, app_sessions, demo.tenant_id, SITE)
    token, stranger = _session(panel, key), _session(panel, key)
    assert _send(panel, key, token, "Tem foto da piscina?").status_code == 202
    contact = await _contact(app_sessions, demo.tenant_id, token)
    assert contact is not None
    storage = storage_of(panel.http)
    media_id = uuid.uuid4()
    clean = media.sanitize(photo())
    stored_key = f"{demo.tenant_id}/{media_id}.{clean.extension}"
    await storage.save(demo.tenant_id, stored_key, clean.content)
    async with tenant_session(app_sessions, demo.tenant_id) as session:
        conversation = await session.scalar(
            select(Conversation).where(Conversation.contact_id == contact.id)
        )
        assert conversation is not None
        message = Message(
            tenant_id=demo.tenant_id, conversation_id=conversation.id,
            direction=Direction.OUTBOUND, kind=MessageKind.IMAGE, body="Piscina",
            origin=MessageOrigin.PANEL, delivery_status="sent",
        )  # fmt: skip
        session.add(message)
        await session.flush()
        session.add(ConversationMedia(
            id=media_id, tenant_id=demo.tenant_id, conversation_id=conversation.id,
            message_id=message.id, storage_key=stored_key, mime_type=clean.mime_type,
            size_bytes=clean.size_bytes, sha256=clean.sha256,
            expires_at=datetime.now(UTC) + timedelta(days=90),
        ))  # fmt: skip

    items = _poll(panel, key, token)["mensagens"]
    picture = next(m for m in items if m.get("imagem"))
    assert picture["imagem"] == {"caminho": f"/midias/{media_id}", "expirada": False}
    path = f"{key}/midias/{media_id}"
    got = _api(panel, "GET", path, headers={SESSION: token})
    assert got.status_code == 200 and got.content == clean.content
    assert got.headers["cache-control"].startswith("private, no-store")
    assert got.headers["access-control-allow-origin"] == SITE
    assert _api(panel, "GET", path, headers={SESSION: stranger}).status_code == 404
    assert _api(panel, "GET", path).status_code == 401
    assert webchat.valid_session(token)

    await purge_tenant(
        app_sessions, storage, demo.tenant_id, now=datetime.now(UTC) + timedelta(days=91)
    )
    assert _api(panel, "GET", path, headers={SESSION: token}).status_code == 410
    after = next(m for m in _poll(panel, key, token)["mensagens"] if m.get("imagem"))
    assert after["imagem"]["expirada"] is True


# --- Endereço do imóvel -------------------------------------------------------------------------


async def _address(app: Sessions, tenant_id: uuid.UUID, **values: str | None) -> Property:
    async with tenant_session(app, tenant_id) as session:
        await session.execute(update(Property).where(Property.code == "CASA01").values(**values))
        prop = await session.scalar(select(Property).where(Property.code == "CASA01"))
        assert prop is not None
        return prop


async def _visit(app: Sessions, team: Team) -> None:
    chat = await create_chat(app, team.tenant_id)
    now = datetime.now(UTC)
    async with tenant_session(app, team.tenant_id) as session:
        member_id = await session.scalar(
            select(TenantMember.id).where(TenantMember.user_id == team.corretor.user_id)
        )
        resource = Resource(tenant_id=team.tenant_id, name="Agenda", member_id=member_id)
        session.add(resource)
        await session.flush()
        session.add(Booking(
            tenant_id=team.tenant_id, resource_id=resource.id, property_code="CASA01",
            conversation_id=chat.conversation_id, starts_at=now + timedelta(hours=2),
            ends_at=now + timedelta(hours=3), status="hold",
            hold_expires_at=now + timedelta(hours=1),
        ))  # fmt: skip


async def test_address_goes_to_the_team_map_never_to_the_lead(
    client: AppClient, team: Team, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    await seed_catalog(ops_sessions, app_sessions, team.tenant_id)
    await _visit(app_sessions, team)
    client.login(team.corretor)
    before = client.get("/visitas", params={"periodo": "semana"}).json()
    assert before[0]["address"] is None
    assert before[0]["maps_query"] == "Casa de teste"  # sem endereço: o que já havia

    street = "Rua das Flores, 123"
    prop = await _address(
        app_sessions, team.tenant_id, address=street, postal_code="11680-000",
        neighborhood="Itaguá",
    )  # fmt: skip
    visit = client.get("/visitas", params={"periodo": "semana"}).json()[0]
    assert visit["address"] == street and visit["postal_code"] == "11680-000"
    assert visit["maps_query"] == f"{street}, Itaguá, 11680-000"
    assert maps_query(prop.to_data()) == visit["maps_query"]

    card = render_brief(prop.to_data(), [Modality.TEMPORADA])
    assert "Itaguá" in card
    assert street not in card and "Flores" not in card and "11680" not in card

    chat = await _assumed_chat(client, app_sessions, team)
    sent = client.post(f"/conversas/{chat.conversation_id}/fichas", {"property_code": "CASA01"})
    assert sent.status_code == 200, sent.text
    assert "Flores" not in sent.json()["text"] and "11680" not in sent.json()["text"]
    async with tenant_session(app_sessions, team.tenant_id) as session:
        bodies = list(await session.scalars(
            select(Message.body).where(Message.direction == Direction.OUTBOUND)
        ))  # fmt: skip
    assert bodies and all("Flores" not in (b or "") for b in bodies)


async def test_large_valid_photo_goes_through_the_whole_stack(
    client: AppClient, team: Team, app_sessions: Sessions
) -> None:
    """Uma foto real de vários MB (abaixo dos 5 MB) passa pelo FastAPI (multipart), pela
    limpeza e volta sem metadados: nada no caminho barra upload válido."""
    import random  # noqa: PLC0415

    noise = random.Random(101).randbytes(1800 * 1800 * 3)  # noqa: S311 - só dados de teste
    exif = Image.Exif()
    exif.get_ifd(GPS_IFD).update({1: "S", 2: (23.0, 33.0, 1.0)})
    buffer = io.BytesIO()
    Image.frombytes("RGB", (1800, 1800), noise).save(buffer, "JPEG", quality=95, exif=exif)
    big = buffer.getvalue()
    assert 3 * 1024 * 1024 < len(big) < media.MAX_BYTES
    chat = await _assumed_chat(client, app_sessions, team)
    sent = upload(client, chat.conversation_id, big)
    assert sent.status_code == 200, sent.text
    got = client.http.get(sent.json()["image"]["url"], headers=client._headers(None))
    assert got.status_code == 200 and len(got.content) > 1024 * 1024
    assert_clean(got.content)
