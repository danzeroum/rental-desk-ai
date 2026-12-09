# ruff: noqa: F811 - a fixture `keyring` vem de test_pipeline
"""Piloto com chip de teste (D090): o operador vincula o número de teste, troca pelo oficial e
desvincula sem tocar em catálogo, equipe, conversas, agenda, Google Agenda nem trilha. Cada passo
fica no `audit_log` com o operador, sem token nem telefone."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select

from app.adapters.whatsapp import FakeWhatsAppGateway, GatewayError
from app.adapters.whatsapp_webhook import InboundMessage, WebhookBatch
from app.core.config import Settings
from app.core.crypto import Keyring
from app.core.rls import tenant_session
from app.models import (
    AuditLog,
    Booking,
    CalendarConnection,
    Conversation,
    Message,
    Property,
    Resource,
    TenantMember,
    TenantRoute,
    WhatsAppAccount,
)
from app.models.enums import MemberRole, MessageKind
from app.workers.channel import token_context
from app.workers.ingest import ingest_batch
from app.workers.queue import WorkQueue
from tests.factories import create_user
from tests.integration.panel_client import PanelClient, panel_client
from tests.integration.test_operador_imobiliarias import _gestor, _operator
from tests.integration.test_panel_operator import Sessions
from tests.integration.test_pipeline import keyring, setup_tenant  # noqa: F401 - fixture

pytestmark = pytest.mark.integration
NOW = datetime(2026, 12, 9, 15, 0, tzinfo=UTC)


def _pnid() -> str:
    """ID da Meta único por teste (o banco de teste é compartilhado pela suíte)."""
    return str(uuid.uuid4().int)[:15]


@pytest.fixture
def chip() -> dict[str, str]:
    return {
        "phone_number_id": _pnid(), "display_phone": "(13) 99876-0001", "waba_id": "2233445566",
        "access_token": "token-falso-chip", "teste": "on",
    }  # fmt: skip


@pytest.fixture
def oficial() -> dict[str, str]:
    return {"phone_number_id": _pnid(), "display_phone": "+55 13 3317-0000",
            "waba_id": "", "access_token": "token-falso-oficial"}  # fmt: skip


@pytest.fixture
def panel(settings: Settings) -> Iterator[PanelClient]:
    with panel_client(settings) as client:
        yield client


async def _team_and_agenda(app: Sessions, tenant_id: uuid.UUID) -> None:
    """Corretor com Google Agenda conectado e uma visita: tudo o que a troca não pode apagar."""
    user_id = await create_user(app)
    async with tenant_session(app, tenant_id) as session:
        member = TenantMember(tenant_id=tenant_id, user_id=user_id, role=MemberRole.CORRETOR)
        session.add(member)
        await session.flush()
        resource = Resource(tenant_id=tenant_id, member_id=member.id, name="Corretora Rita")
        session.add(resource)
        await session.flush()
        session.add_all([
            CalendarConnection(tenant_id=tenant_id, resource_id=resource.id,
                               access_token_enc=b"x", token_expires_at=NOW, scopes="s"),
            Booking(tenant_id=tenant_id, resource_id=resource.id, property_code="CASA01",
                    starts_at=NOW + timedelta(days=1), ends_at=NOW + timedelta(days=1, hours=1),
                    status="hold", hold_expires_at=NOW + timedelta(hours=2)),
        ])  # fmt: skip


async def _snapshot(app: Sessions, tenant_id: uuid.UUID) -> dict[str, Any]:
    """O que tem de sobreviver a vincular, trocar e desvincular o número."""
    counts: dict[str, Any] = {}
    async with tenant_session(app, tenant_id) as session:
        for model in (Property, TenantMember, Resource, CalendarConnection, Booking, Conversation,
                      Message):  # fmt: skip
            counts[model.__tablename__] = await session.scalar(
                select(func.count()).select_from(model)
            )
        counts["trail"] = [
            (e.seq, e.hash) for e in await session.scalars(select(AuditLog).order_by(AuditLog.seq))
        ]
    return counts


async def _account(app: Sessions, tenant_id: uuid.UUID) -> WhatsAppAccount | None:
    async with tenant_session(app, tenant_id) as session:
        return await session.scalar(select(WhatsAppAccount))


async def _routes(app: Sessions, tenant_id: uuid.UUID) -> list[str]:
    async with tenant_session(app, tenant_id) as session:
        return list(await session.scalars(
            select(TenantRoute.external_id).where(
                TenantRoute.channel == "whatsapp", TenantRoute.tenant_id == tenant_id
            )
        ))  # fmt: skip


async def _trail(app: Sessions, tenant_id: uuid.UUID, event: str) -> list[dict[str, Any]]:
    async with tenant_session(app, tenant_id) as session:
        return list(await session.scalars(
            select(AuditLog.payload).where(AuditLog.event_type == event).order_by(AuditLog.seq)
        ))  # fmt: skip


def _deliver(panel: PanelClient, app: Sessions, pnid: str) -> Any:
    message = InboundMessage(
        phone_number_id=pnid, external_id=f"wamid.p{uuid.uuid4().hex}", wa_id="5513988887777",
        kind=MessageKind.TEXT, timestamp=NOW, text="Oi, tem apartamento na Riviera?",
    )  # fmt: skip
    queue = WorkQueue(panel.app.state.redis)
    return panel.run(lambda: ingest_batch(
        WebhookBatch(messages=[message]), sessions=app, queue=queue, now=NOW
    ))  # fmt: skip


async def test_operator_links_test_chip_migrates_to_official_and_keeps_everything(
    panel: PanelClient,
    app_sessions: Sessions,
    ops_sessions: Sessions,
    keyring: Keyring,
    chip: dict[str, str],
    oficial: dict[str, str],
) -> None:
    tenant_id, original = await setup_tenant(app_sessions, ops_sessions, keyring)
    await _team_and_agenda(app_sessions, tenant_id)
    operator_id = await _operator(panel, app_sessions)
    base = f"/operador/imobiliarias/{tenant_id}"

    # Começa sem número (o original foi desconectado no fim de outro teste, por exemplo).
    off = panel.post(f"{base}/numero/desconectar", {"motivo": "preparar o piloto da Rita"})
    assert off.status_code == 303
    before = await _snapshot(app_sessions, tenant_id)
    page = panel.get(base).text
    assert "Vincular número" in page and 'name="access_token" type="password"' in page

    # 1. Chip de teste do piloto.
    linked = panel.post(f"{base}/numero/vincular", chip)
    assert linked.headers["location"] == f"{base}?ok=vinculado"
    account = await _account(app_sessions, tenant_id)
    assert account is not None and account.is_test_number and account.waba_id == "2233445566"
    assert account.display_phone == "+5513998760001" and account.quality_rating == "GREEN"
    assert account.access_token_enc is not None and b"EAAchip" not in account.access_token_enc
    assert keyring.decrypt(account.access_token_enc, context=token_context(tenant_id)) == (
        "token-falso-chip"
    )
    assert await _routes(app_sessions, tenant_id) == [chip["phone_number_id"]]
    page = panel.get(f"{base}?ok=vinculado").text
    assert "Número vinculado." in page and "chip de teste" in page and "EAAchip" not in page
    assert _deliver(panel, app_sessions, chip["phone_number_id"]).stored == 1

    # 2. Mesmo número, token novo: só renova.
    renewed = panel.post(f"{base}/numero/vincular", {**chip, "access_token": "EAAnovo789"})
    assert renewed.headers["location"] == f"{base}?ok=renovado"

    # 3. Fim do piloto: troca pelo oficial (sem marcar chip de teste).
    migrated = panel.post(f"{base}/numero/vincular", oficial)
    assert migrated.headers["location"] == f"{base}?ok=migrado"
    account = await _account(app_sessions, tenant_id)
    assert account is not None and not account.is_test_number and account.waba_id is None
    assert await _routes(app_sessions, tenant_id) == [oficial["phone_number_id"]]
    assert _deliver(panel, app_sessions, chip["phone_number_id"]).unknown_number == 1
    assert _deliver(panel, app_sessions, oficial["phone_number_id"]).stored == 1

    # Nada do resto mudou (só as mensagens que chegaram) e a trilha anterior está intacta.
    after = await _snapshot(app_sessions, tenant_id)
    assert after["message"] == before["message"] + 2
    assert {k: v for k, v in after.items() if k not in {"message", "conversation", "trail"}} == {
        k: v for k, v in before.items() if k not in {"message", "conversation", "trail"}
    }
    assert after["trail"][: len(before["trail"])] == before["trail"]

    # Trilha: operador e IDs da Meta; nunca token nem telefone.
    [link] = await _trail(app_sessions, tenant_id, "whatsapp_linked")
    [renew] = await _trail(app_sessions, tenant_id, "whatsapp_credentials_updated")
    [move] = await _trail(app_sessions, tenant_id, "whatsapp_migrated")
    assert link == {"by": str(operator_id), "phone_number_id": chip["phone_number_id"],
                    "waba_id": "2233445566", "test_number": True}  # fmt: skip
    assert renew["by"] == str(operator_id)
    assert move["from_phone_number_id"] == chip["phone_number_id"]
    assert move["from_test_number"] is True and move["test_number"] is False
    for payload in (link, renew, move):
        text = str(payload)
        assert "EAA" not in text and "99876" not in text and "3317" not in text
    assert original != chip["phone_number_id"]


async def test_link_refuses_bad_data_meta_refusal_and_number_of_another_tenant(
    panel: PanelClient,
    app_sessions: Sessions,
    ops_sessions: Sessions,
    keyring: Keyring,
    chip: dict[str, str],
    oficial: dict[str, str],
) -> None:
    tenant_id, _ = await setup_tenant(app_sessions, ops_sessions, keyring)
    other_id, _ = await setup_tenant(app_sessions, ops_sessions, keyring)
    await _operator(panel, app_sessions)
    base = f"/operador/imobiliarias/{tenant_id}"
    cases = {
        "phone_number_id": ("12a4", "só números"),
        "display_phone": ("123", "telefone do número"),
        "waba_id": ("abc", "ID da conta (WABA)"),
        "access_token": ("", "token de acesso"),
    }
    for field, (value, message) in cases.items():
        bad = panel.post(f"{base}/numero/vincular", {**chip, field: value})
        assert bad.status_code == 400 and message in bad.text, field
    other = panel.post(f"/operador/imobiliarias/{other_id}/numero/vincular", oficial)
    assert other.headers["location"].endswith("ok=migrado")
    taken = panel.post(f"{base}/numero/vincular", oficial)
    assert taken.status_code == 400 and "já está ligado a outra imobiliária" in taken.text

    refusal = GatewayError("token inválido", retryable=False, status=401)
    panel.app.state.gateway = FakeWhatsAppGateway(fail_with=refusal)
    refused = panel.post(f"{base}/numero/vincular", chip)
    assert refused.status_code == 400 and "a Meta recusou a conexão (erro 401)" in refused.text
    assert "EAAchip" not in refused.text
    assert await _trail(app_sessions, tenant_id, "whatsapp_migrated") == []


async def test_only_the_operator_links_numbers(
    panel: PanelClient,
    app_sessions: Sessions,
    ops_sessions: Sessions,
    keyring: Keyring,
    chip: dict[str, str],
    oficial: dict[str, str],
) -> None:
    tenant_id, _ = await setup_tenant(app_sessions, ops_sessions, keyring)
    panel.login(await _gestor(app_sessions, tenant_id))
    denied = panel.post(f"/operador/imobiliarias/{tenant_id}/numero/vincular", chip)
    assert denied.status_code in {303, 403}
    assert await _trail(app_sessions, tenant_id, "whatsapp_migrated") == []
