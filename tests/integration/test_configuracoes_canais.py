# ruff: noqa: F811 - a fixture `team` vem de test_panel_manager
"""Fase 5 do redesenho (D074): Configurações em abas (um Salvar cada), Equipe e plantão em página
própria, Canais com Telegram em um passo e o WhatsApp conectado dentro de Canais."""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterator

import pytest
from sqlalchemy import select

from app.adapters.telegram import BotInfo, FakeTelegramGateway
from app.adapters.whatsapp import FakeWhatsAppGateway, GatewayError
from app.core.config import Settings
from app.core.rls import tenant_session
from app.models import Tenant, TenantChannel
from tests.integration.panel_client import PanelClient, panel_client
from tests.integration.test_panel_manager import Sessions, Team, team  # noqa: F401

pytestmark = pytest.mark.integration
TOKEN = "555555555:EEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEE"
TOKEN_NEW = "666666666:FFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFF"


@pytest.fixture
def panel(settings: Settings) -> Iterator[PanelClient]:
    with panel_client(settings) as client:
        yield client


def _fake(panel: PanelClient) -> FakeTelegramGateway:
    """Bots novos a cada teste: um bot só pode estar numa imobiliária."""
    fake = FakeTelegramGateway(bots={
        token: BotInfo(10_000_000 + uuid.uuid4().int % 89_999_999, "fase5_bot")
        for token in (TOKEN, TOKEN_NEW)
    })  # fmt: skip
    panel.app.state.telegram = fake
    return fake


async def _telegram(app: Sessions, tenant_id: uuid.UUID) -> TenantChannel | None:
    async with tenant_session(app, tenant_id) as session:
        return await session.scalar(
            select(TenantChannel).where(TenantChannel.channel == "telegram")
        )


async def _tenant(app: Sessions, tenant_id: uuid.UUID) -> Tenant:
    async with tenant_session(app, tenant_id) as session:
        tenant = await session.get(Tenant, tenant_id)
    assert tenant is not None
    return tenant


def _aba_atual(page: str) -> str:
    found = re.search(r'<a href="([^"]+)" aria-current="page">', page.split('<nav class="abas"')[1])
    assert found
    return found.group(1)


# --- Canais: Telegram em um passo -----------------------------------------------------------


async def test_connect_and_test_in_one_post(
    panel: PanelClient, team: Team, app_sessions: Sessions
) -> None:
    fake = _fake(panel)
    panel.login(team.gestor_email)
    page = panel.get("/painel/canais").text
    assert "Conectar e testar" in page and '<span class="selo sem-ponto">Desligado</span>' in page
    done = panel.post("/painel/canais/telegram/conectar", {"token": TOKEN, "allowed_chat_ids": ""})
    assert done.status_code == 303 and done.headers["location"] == "/painel/canais?ok=conectado"
    after = panel.get(done.headers["location"]).text
    assert TOKEN not in after and TOKEN.split(":")[1] not in after  # o token nunca volta
    assert "Telegram conectado." in after and '<span class="selo ok">Ativo</span>' in after
    assert 'data-confirmar="Desconectar o bot @fase5_bot?"' in after
    assert TOKEN in fake.webhooks
    row = await _telegram(app_sessions, team.tenant_id)
    assert row is not None and row.enabled and row.webhook_registered_at is not None


async def test_rejected_token_shows_next_step_and_keeps_the_previous(
    panel: PanelClient, team: Team, app_sessions: Sessions
) -> None:
    fake = _fake(panel)
    panel.login(team.gestor_email)
    assert panel.post("/painel/canais/telegram/conectar", {"token": TOKEN}).status_code == 303
    before = await _telegram(app_sessions, team.tenant_id)
    assert before is not None
    fake.fail_with = GatewayError("Telegram respondeu 401: Unauthorized", retryable=False)
    refused = panel.post("/painel/canais/telegram/conectar", {"token": TOKEN_NEW})
    assert refused.status_code == 400 and TOKEN_NEW not in refused.text
    erro = refused.text.split('<p class="aviso erro" role="alert">', 1)[1].split("</p>", 1)[0]
    assert "recusou o token" in erro and "/mybots" in erro  # o próximo passo
    after = await _telegram(app_sessions, team.tenant_id)
    assert after is not None and after.credentials_enc == before.credentials_enc
    assert after.enabled and after.webhook_registered_at == before.webhook_registered_at
    fake.fail_with = None


async def test_invalid_token_from_a_fresh_start_does_not_turn_the_channel_on(
    panel: PanelClient, team: Team, app_sessions: Sessions
) -> None:
    fake = _fake(panel)
    fake.fail_with = GatewayError("Telegram respondeu 401: Unauthorized", retryable=False)
    panel.login(team.gestor_email)
    refused = panel.post("/painel/canais/telegram/conectar", {"token": TOKEN})
    assert refused.status_code == 400 and "Não conectei" in refused.text
    assert await _telegram(app_sessions, team.tenant_id) is None
    typo = panel.post("/painel/canais/telegram/conectar", {"token": "abc"})
    assert typo.status_code == 400 and "não parece de um bot" in typo.text


# --- Canais: WhatsApp dentro de Canais ------------------------------------------------------


async def test_whatsapp_form_lives_in_channels(panel: PanelClient, team: Team) -> None:
    panel.login(team.gestor_email)
    page = panel.get("/painel/canais").text
    whatsapp = page.split('id="telegram"')[0]
    assert 'action="/painel/whatsapp"' in whatsapp and "<details open>" in whatsapp
    steps = panel.get("/painel/implantacao").text
    assert 'href="/painel/canais#whatsapp"' in steps and 'action="/painel/whatsapp"' not in steps
    gateway = FakeWhatsAppGateway(fail_with=GatewayError("401", retryable=False, status=401))
    panel.app.state.gateway = gateway
    form = {
        "display_phone": "(13) 3333-0000",
        "phone_number_id": "123",
        "access_token": "tok-wa-9f3c",
    }
    refused = panel.post("/painel/whatsapp", form)
    assert refused.status_code == 400 and "O parceiro recusou a conexão" in refused.text
    assert "<h1>Canais</h1>" in refused.text and "tok-wa-9f3c" not in refused.text
    gateway.fail_with = None
    form["phone_number_id"] = str(uuid.uuid4().int % 10**15)
    done = panel.post("/painel/whatsapp", form)
    assert (
        done.status_code == 303
        and done.headers["location"] == "/painel/canais?ok=whatsapp-conectado"
    )
    after = panel.get(done.headers["location"]).text
    assert "+551333330000" in after and "tok-wa-9f3c" not in after
    assert "Salvo · cole outro para trocar" in after


# --- Configurações em abas ------------------------------------------------------------------


async def test_each_tab_saves_only_its_own_fields(
    panel: PanelClient, team: Team, app_sessions: Sessions
) -> None:
    panel.login(team.gestor_email)
    assert _aba_atual(panel.get("/painel/configuracoes").text) == "/painel/configuracoes"
    for tab in ("horario", "perfil"):
        page = panel.get(f"/painel/configuracoes/{tab}").text
        assert (
            _aba_atual(page) == f"/painel/configuracoes/{tab}"
            and page.count("<button>Salvar</button>") == 1
        )
    start = await _tenant(app_sessions, team.tenant_id)

    perfil = panel.post("/painel/configuracoes/perfil", {"creci": "J-1"})
    assert perfil.headers["location"] == "/painel/configuracoes/perfil?ok=salvo"
    after = await _tenant(app_sessions, team.tenant_id)
    assert (after.assistant_name, after.tone) == (start.assistant_name, start.tone)
    assert after.institutional_profile.get("creci") == "J-1"

    assistant = panel.post("/painel/configuracoes", {"assistant_name": "Lia", "tone": "casual"})
    assert assistant.headers["location"] == "/painel/configuracoes?ok=salvo"
    after = await _tenant(app_sessions, team.tenant_id)
    assert (
        after.broker_hours == start.broker_hours
        and after.institutional_profile.get("creci") == "J-1"
    )
    assert "Alterações salvas." in panel.get(assistant.headers["location"]).text

    hours = {"d0_inicio": "07:00", "d0_fim": "12:00", "modalidades": "venda"}
    saved = panel.post("/painel/configuracoes/horario", hours)
    assert saved.headers["location"] == "/painel/configuracoes/horario?ok=salvo"
    after = await _tenant(app_sessions, team.tenant_id)
    assert after.broker_hours == {"0": [["07:00", "12:00"]]} and after.modalities == ["venda"]
    assert after.assistant_name == "Lia"


async def test_errors_come_back_on_the_same_tab(panel: PanelClient, team: Team) -> None:
    panel.login(team.gestor_email)
    bad_hours = panel.post("/painel/configuracoes/horario", {"modalidades": "venda"})
    assert bad_hours.status_code == 400 and "pelo menos um dia" in bad_hours.text
    assert _aba_atual(bad_hours.text) == "/painel/configuracoes/horario"
    no_modality = panel.post(
        "/painel/configuracoes/horario", {"d0_inicio": "09:00", "d0_fim": "18:00"}
    )
    assert no_modality.status_code == 400 and "ao menos uma modalidade" in no_modality.text
    bad_profile = panel.post("/painel/configuracoes/perfil", {"creci": "x" * 201})
    assert _aba_atual(bad_profile.text) == "/painel/configuracoes/perfil"
    bad_tone = panel.post("/painel/configuracoes", {"assistant_name": "Lia", "tone": "pirata"})
    assert _aba_atual(bad_tone.text) == "/painel/configuracoes" and "dois tons" in bad_tone.text
    old = panel.post("/painel/configuracoes/modalidades", {"modalidades": "temporada"})
    assert old.headers["location"] == "/painel/configuracoes/horario?ok=salvo"  # rota antiga


async def test_tone_choices_describe_what_the_writer_does(panel: PanelClient, team: Team) -> None:
    panel.login(team.gestor_email)
    page = panel.get("/painel/configuracoes").text
    assert 'type="radio" name="tone" value="casual"' in page and "senhor" not in page
    assert "trata o cliente por “você”" in page


# --- Equipe e plantão -----------------------------------------------------------------------


async def test_team_page_invite_remove_and_duty_return_to_it(
    panel: PanelClient, team: Team
) -> None:
    panel.login(team.gestor_email)
    page = panel.get("/painel/equipe").text
    assert (
        "<h1>Equipe e plantão</h1>" in page
        and 'aria-current="page"' in page.split("Equipe e plantão</span>")[0][-200:]
    )
    assert f'href="/painel/membros/{team.corretor_id}/plantao"' in page and "(você)" in page
    email = f"c-{uuid.uuid4().hex[:6]}@exemplo.com"
    invited = panel.post("/painel/membros", {"name": "Caio", "email": email, "role": "corretor"})
    assert invited.headers["location"] == "/painel/equipe"
    duty = panel.post(f"/painel/membros/{team.corretor_id}/plantao", {"follows_tenant": "sim"})
    assert duty.headers["location"] == "/painel/equipe"
    assert (
        'href="/painel/equipe">← Equipe e plantão'
        in panel.get(f"/painel/membros/{team.corretor_id}/plantao").text
    )
    self_remove = panel.post(f"/painel/membros/{team.gestor_id}/remover")
    assert self_remove.status_code == 400 and "<h1>Equipe e plantão</h1>" in self_remove.text
    assert (
        panel.post(f"/painel/membros/{team.corretor_id}/remover").headers["location"]
        == "/painel/equipe"
    )


async def test_menu_tab_saves_only_the_menu(
    panel: PanelClient, team: Team, app_sessions: Sessions
) -> None:
    """Cardápio numérico (D064) como quarta aba das Configurações (D074): um Salvar, volta à aba."""
    panel.login(team.gestor_email)
    page = panel.get("/painel/configuracoes/menu").text
    assert _aba_atual(page) == "/painel/configuracoes/menu" and 'name="menu_opcoes"' in page
    assert 'aria-label="Rótulo da opção 1"' in page and page.count("<button>Salvar</button>") == 1
    start = await _tenant(app_sessions, team.tenant_id)
    saved = panel.post("/painel/configuracoes/menu", {"menu_opcoes": "1", "1": "Quero alugar"})
    assert saved.headers["location"] == "/painel/configuracoes/menu?ok=salvo"
    after = await _tenant(app_sessions, team.tenant_id)
    assert after.menu_config == {"numbers": [1], "labels": {"1": "Quero alugar"}}
    assert (after.assistant_name, after.tone) == (start.assistant_name, start.tone)
    assert 'value="Quero alugar"' in panel.get("/painel/configuracoes/menu").text
