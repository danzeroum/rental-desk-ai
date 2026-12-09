# ruff: noqa: F811 - a fixture `keyring` vem de test_pipeline
"""Gestão de imobiliárias pelo operador (D084): criar com convite, convite do gestor, editar,
suspender (painel só leitura, nada sai) e reativar; permissões no app e no banco (RLS e trava da
suspensão) e isolamento entre imobiliárias."""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.exc import DBAPIError

from app.adapters.mailer import FakeMailer
from app.adapters.whatsapp_webhook import InboundMessage, WebhookBatch
from app.core.config import Settings
from app.core.crypto import Keyring
from app.core.rls import global_session, tenant_session
from app.models import AppUser, AuditLog, Tenant, TenantMember, TenantRoute, WhatsAppAccount
from app.models.enums import MemberRole, MessageKind, TenantStatus
from app.workers import tenant_admin
from app.workers.handoffs import HandoffService
from app.workers.ingest import ingest_batch
from app.workers.queue import WorkQueue
from tests.factories import create_tenant
from tests.integration.panel_client import PanelClient, panel_client, user_with_password
from tests.integration.test_panel_operator import Sessions, _user
from tests.integration.test_pipeline import keyring, setup_tenant  # noqa: F401 - fixture

pytestmark = pytest.mark.integration
NOW = datetime(2026, 12, 9, 15, 0, tzinfo=UTC)


@pytest.fixture
def panel(settings: Settings) -> Iterator[PanelClient]:
    with panel_client(settings) as client:
        yield client


async def _operator(panel: PanelClient, app: Sessions) -> uuid.UUID:
    operator_id, email = await _user(app, operator=True)
    panel.login(email)
    return operator_id


async def _gestor(app: Sessions, tenant_id: uuid.UUID) -> str:
    user_id, email, hashed = user_with_password("gestor")
    async with global_session(app) as session:
        session.add(AppUser(id=user_id, email=email, display_name="Gil", password_hash=hashed))
    async with tenant_session(app, tenant_id) as session:
        session.add(TenantMember(tenant_id=tenant_id, user_id=user_id, role=MemberRole.GESTOR))
    return email


async def _tenant(app: Sessions, tenant_id: uuid.UUID) -> Tenant:
    async with tenant_session(app, tenant_id) as session:
        tenant = await session.get(Tenant, tenant_id)
    assert tenant is not None
    return tenant


async def _events(app: Sessions, tenant_id: uuid.UUID) -> list[AuditLog]:
    async with tenant_session(app, tenant_id) as session:
        return list(await session.scalars(select(AuditLog).order_by(AuditLog.seq)))


async def test_operator_creates_a_tenant_and_invites_the_gestor(
    panel: PanelClient, app_sessions: Sessions
) -> None:
    operator_id = await _operator(panel, app_sessions)
    assert "Nova imobiliária" in panel.get("/operador").text
    assert panel.get("/operador/imobiliarias/nova").status_code == 200
    name = f"Imobiliária Mar {uuid.uuid4().hex[:6]}"
    bad = panel.post("/operador/imobiliarias", {"name": name, "gestor_email": "sem-arroba"})
    assert bad.status_code == 400 and "e-mail inválido" in bad.text
    no_modality = panel.post(
        "/operador/imobiliarias", {"name": name, "gestor_email": "mar@exemplo.com"}
    )
    assert no_modality.status_code == 400 and "modalidade" in no_modality.text
    email = f"mar-{uuid.uuid4().hex[:6]}@exemplo.com"
    created = panel.post(
        "/operador/imobiliarias",
        {"name": name, "gestor_name": "Marta", "gestor_email": email,
         "modalities": ["venda", "temporada"]},
    )  # fmt: skip
    assert created.status_code == 200 and "Imobiliária criada." in created.text
    link = re.search(r"https://[^\s<]+/convite/[A-Za-z0-9_-]+", created.text)
    assert link, "o link do convite aparece uma vez"
    mailer: FakeMailer = panel.app.state.mailer
    assert any(m.to == email and link.group(0) in m.body for m in mailer.sent)
    async with global_session(app_sessions, user_id=operator_id) as session:
        tenant = await session.scalar(select(Tenant).where(Tenant.name == name))
    assert tenant is not None and tenant.status == "onboarding"
    assert tenant.modalities == ["temporada", "venda"]
    events = await _events(app_sessions, tenant.id)
    assert events[0].event_type == "tenant_created"
    assert events[0].payload["by"] == str(operator_id)
    page = panel.get(f"/operador/imobiliarias/{tenant.id}").text
    assert email in page and "convite pendente" in page and link.group(0) not in page


async def test_only_operators_reach_the_area(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    tenant_id = await create_tenant(ops_sessions, "Imobiliária Fechada")
    email = await _gestor(app_sessions, tenant_id)
    panel.login(email)
    for path in ("/operador/imobiliarias/nova", f"/operador/imobiliarias/{tenant_id}"):
        assert panel.get(path).status_code == 403
    for path in ("", f"/{tenant_id}/suspender", f"/{tenant_id}/dados", f"/{tenant_id}/gestor"):
        answer = panel.post(f"/operador/imobiliarias{path}", {"motivo": "tentativa indevida"})
        assert answer.status_code == 403, path
    assert (await _tenant(app_sessions, tenant_id)).status == "active"


async def test_database_only_lets_operators_create_and_suspend(
    app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    """Defesa no banco, além do painel: sem operador, o papel da aplicação não insere
    imobiliária nem entra ou sai da suspensão (nem o gestor, dentro da própria)."""
    regular, _ = await _user(app_sessions, operator=False)
    operator, _ = await _user(app_sessions, operator=True)
    with pytest.raises(DBAPIError):
        async with global_session(app_sessions, user_id=regular) as session:
            session.add(Tenant(name="Intrusa", slug=f"intrusa-{uuid.uuid4().hex[:8]}"))
    allowed = uuid.uuid4()
    async with global_session(app_sessions, user_id=operator) as session:
        session.add(Tenant(id=allowed, name="Permitida", slug=f"ok-{allowed.hex[:8]}"))
    tenant_id = await create_tenant(ops_sessions, "Imobiliária Guarda")
    with pytest.raises(DBAPIError, match="só o operador"):
        async with tenant_session(app_sessions, tenant_id, user_id=regular) as session:
            await session.execute(update(Tenant).values(status=TenantStatus.SUSPENDED))
    async with tenant_session(app_sessions, tenant_id, user_id=operator) as session:
        await session.execute(update(Tenant).values(status=TenantStatus.SUSPENDED))
    with pytest.raises(DBAPIError, match="só o operador"):
        async with tenant_session(app_sessions, tenant_id, user_id=regular) as session:
            await session.execute(update(Tenant).values(status=TenantStatus.ACTIVE))
    assert (await _tenant(app_sessions, tenant_id)).status == "suspended"


async def test_suspended_tenant_is_read_only_and_silent(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    tenant_id = await create_tenant(ops_sessions, "Imobiliária Pausa")
    other_id = await create_tenant(ops_sessions, "Imobiliária Vizinha")
    gestor_email = await _gestor(app_sessions, tenant_id)
    await _operator(panel, app_sessions)
    base = f"/operador/imobiliarias/{tenant_id}"
    no_reason = panel.post(f"{base}/suspender", {"motivo": "  "})
    assert no_reason.status_code == 400 and "motivo" in no_reason.text
    done = panel.post(
        f"{base}/suspender", {"motivo": "contrato em atraso, falar com (11) 98888-7777"}
    )
    assert done.status_code == 303 and done.headers["location"].endswith("ok=suspensa")
    tenant = await _tenant(app_sessions, tenant_id)
    assert tenant.status == "suspended" and tenant.status_before_suspension == "active"
    assert tenant.suspended_at is not None
    event = (await _events(app_sessions, tenant_id))[-1]
    assert event.event_type == "tenant_suspended" and event.payload["from"] == "active"
    assert "98888" not in event.payload["reason"] and "[TELEFONE]" in event.payload["reason"]
    assert (await _tenant(app_sessions, other_id)).status == "active"  # a vizinha não muda
    again = panel.post(f"{base}/suspender", {"motivo": "de novo por engano"})
    assert again.status_code == 400 and "já está suspensa" in again.text

    panel.post("/sair", {})
    panel.login(gestor_email)
    home = panel.get("/painel")
    assert home.status_code == 200 and "Imobiliária suspensa pelo operador" in home.text
    blocked = panel.post("/painel/pausa", {"action": "pausar"})
    assert blocked.status_code == 403 and "só para consulta" in blocked.text
    assert panel.post("/painel/configuracoes/horario", {}).status_code == 403
    rights = panel.post("/painel/titular", {"phone": "(11) 97777-6666"})
    assert rights.status_code == 200  # direitos do titular continuam (LGPD)

    escalation = HandoffService(
        sessions=app_sessions, gateway=panel.app.state.gateway, keyring=panel.app.state.keyring,
        mailer=FakeMailer(),
    )  # fmt: skip
    assert await escalation.escalate(tenant_id) == 0


async def test_reactivation_returns_to_the_previous_state(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    active = await create_tenant(ops_sessions, "Imobiliária Ativa")
    onboarding = await create_tenant(
        ops_sessions, "Imobiliária Nova", status=TenantStatus.ONBOARDING
    )
    shadow = await create_tenant(ops_sessions, "Imobiliária Sombra", status=TenantStatus.SHADOW)
    operator_id = await _operator(panel, app_sessions)
    for tenant_id in (active, onboarding, shadow):
        assert (
            panel.post(
                f"/operador/imobiliarias/{tenant_id}/suspender", {"motivo": "teste de reativação"}
            ).status_code
            == 303
        )
    not_suspended = panel.post(
        f"/operador/imobiliarias/{uuid.uuid4()}/reativar", {"motivo": "não existe"}
    )
    assert not_suspended.status_code == 404
    back = panel.post(f"/operador/imobiliarias/{active}/reativar", {"motivo": "pagamento ok"})
    assert back.status_code == 303 and (await _tenant(app_sessions, active)).status == "active"
    twice = panel.post(f"/operador/imobiliarias/{active}/reativar", {"motivo": "de novo"})
    assert twice.status_code == 400 and "não está suspensa" in twice.text
    # Sem planilha aprovada nem número, quem não concluiu a implantação volta à implantação.
    for tenant_id in (onboarding, shadow):
        target = await tenant_admin.reactivate(
            app_sessions, operator_id, tenant_id, reason="pagamento ok"
        )
        assert target == "onboarding"
    tenant = await _tenant(app_sessions, active)
    assert tenant.status_before_suspension is None and tenant.suspended_at is None
    event = (await _events(app_sessions, active))[-1]
    assert event.event_type == "tenant_reactivated"
    assert event.payload["before_suspension"] == "active" and event.payload["to"] == "active"


async def test_invite_resend_and_replace_and_edit_basic_data(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    tenant_id = await create_tenant(ops_sessions, "Imobiliária Convite")
    active_gestor = await _gestor(app_sessions, tenant_id)
    await _operator(panel, app_sessions)
    base = f"/operador/imobiliarias/{tenant_id}"
    first = f"primeiro-{uuid.uuid4().hex[:6]}@exemplo.com"
    sent = panel.post(f"{base}/gestor", {"email": first, "name": "Primeiro"})
    assert sent.status_code == 200 and "Convite enviado" in sent.text and "/convite/" in sent.text
    resent = panel.post(f"{base}/gestor", {"email": first.upper()})
    assert "Convite enviado" in resent.text and "foi cancelado" not in resent.text
    second = f"segundo-{uuid.uuid4().hex[:6]}@exemplo.com"
    replaced = panel.post(f"{base}/gestor", {"email": second, "name": "Segundo"})
    assert "O convite anterior, ainda não usado, foi cancelado." in replaced.text
    known = panel.post(f"{base}/gestor", {"email": active_gestor})
    assert "já tinha conta" in known.text
    async with tenant_session(app_sessions, tenant_id) as session:
        emails = set(await session.scalars(
            select(AppUser.email).join(TenantMember, TenantMember.user_id == AppUser.id)
            .where(TenantMember.tenant_id == tenant_id)
        ))  # fmt: skip
    assert emails == {active_gestor, second}  # o convite pendente trocado saiu; o ativo ficou

    bad = panel.post(f"{base}/dados", {"name": "Imobiliária Convite"})
    assert bad.status_code == 400 and "modalidade" in bad.text
    saved = panel.post(
        f"{base}/dados", {"name": "Imobiliária Convite Nova", "modalities": ["locacao_anual"]}
    )
    assert saved.status_code == 303
    tenant = await _tenant(app_sessions, tenant_id)
    assert tenant.name == "Imobiliária Convite Nova" and tenant.modalities == ["locacao_anual"]
    assert tenant.slug.startswith("t-")  # o link do aviso de privacidade não muda
    event = (await _events(app_sessions, tenant_id))[-1]
    assert event.event_type == "tenant_updated" and event.payload["name"]["to"].endswith("Nova")


async def test_ready_tenant_in_implantation_returns_in_shadow_mode(
    app_sessions: Sessions, ops_sessions: Sessions, keyring: Keyring
) -> None:
    """Com planilha aprovada e número, quem não concluiu a implantação volta em modo sombra."""
    tenant_id, _ = await setup_tenant(
        app_sessions, ops_sessions, keyring, status=TenantStatus.ONBOARDING
    )
    assert (await _tenant(app_sessions, tenant_id)).active_snapshot_id is not None
    operator_id, _ = await _user(app_sessions, operator=True)
    await tenant_admin.suspend(
        app_sessions, operator_id, tenant_id, reason="teste da sombra", now=NOW
    )
    target = await tenant_admin.reactivate(
        app_sessions, operator_id, tenant_id, reason="volta da sombra"
    )
    assert target == "shadow" and (await _tenant(app_sessions, tenant_id)).status == "shadow"


async def test_operator_flags_test_chip_and_disconnects_keeping_everything_else(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions, keyring: Keyring
) -> None:
    """D087: chip de teste do operador ligado à imobiliária; no fim do teste, desconecta o
    número (com motivo) e, se não fechou, suspende. Catálogo e equipe ficam; mensagem que
    chegar pelo número antigo não acha mais a imobiliária."""
    tenant_id, pnid = await setup_tenant(app_sessions, ops_sessions, keyring)
    before = await _tenant(app_sessions, tenant_id)
    await _operator(panel, app_sessions)
    base = f"/operador/imobiliarias/{tenant_id}"
    page = panel.get(base).text
    assert "Número do WhatsApp" in page and "Desconectar número" in page
    assert panel.post(f"{base}/numero/teste", {"teste": "on"}).status_code == 303
    assert "chip de teste" in panel.get(base).text
    no_reason = panel.post(f"{base}/numero/desconectar", {"motivo": ""})
    assert no_reason.status_code == 400 and "motivo" in no_reason.text
    done = panel.post(
        f"{base}/numero/desconectar",
        {"motivo": "fim do teste com o chip, sem contrato", "suspender": "on"},
    )
    assert done.status_code == 303 and done.headers["location"].endswith("ok=numero")
    after = await _tenant(app_sessions, tenant_id)
    assert after.status == "suspended" and after.active_snapshot_id == before.active_snapshot_id
    async with tenant_session(app_sessions, tenant_id) as session:
        accounts = await session.scalar(select(func.count()).select_from(WhatsAppAccount))
        routes = await session.scalar(
            select(func.count())
            .select_from(TenantRoute)
            .where(TenantRoute.channel == "whatsapp", TenantRoute.tenant_id == tenant_id)
        )
    assert accounts == 0 and routes == 0
    events = [e.event_type for e in await _events(app_sessions, tenant_id)]
    assert {"whatsapp_number_flagged", "whatsapp_disconnected", "tenant_suspended"} <= set(events)
    disconnected = next(
        e for e in await _events(app_sessions, tenant_id) if e.event_type == "whatsapp_disconnected"
    )
    assert disconnected.payload["test_number"] is True
    assert "Nenhum número conectado" in panel.get(base).text
    late = InboundMessage(
        phone_number_id=pnid, external_id=f"wamid.x{uuid.uuid4().hex}", wa_id="5511900000000",
        kind=MessageKind.TEXT, timestamp=NOW, text="Oi",
    )  # fmt: skip
    queue = WorkQueue(panel.app.state.redis)
    result = panel.run(lambda: ingest_batch(
        WebhookBatch(messages=[late]), sessions=app_sessions, queue=queue, now=NOW
    ))  # fmt: skip
    assert result.unknown_number == 1 and result.stored == 0
