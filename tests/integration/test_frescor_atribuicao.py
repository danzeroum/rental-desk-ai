# ruff: noqa: F811 - as fixtures `world`, `redis` e `keyring` vêm de test_handoffs
"""PR-B (D136) ponta a ponta contra o banco real.

Frescor da DMN-07 sem LLM (comando `OK HOJE`/`AGENDA OK` e iCal do parceiro), webhook assinado
`AtribuicaoTurismoV1` (HMAC, anti-replay, `extra="forbid"`, Zero-PII, idempotência, SLA),
consolidação na passagem nos dois modos com a ficha sem D101, resumo semanal de 4 linhas
(e-mail, `weekly_report`, painel e Pulso), append-only contra expurgo D048 com os dois papéis e a
migração 0034. Nomes, números e endereços são sintéticos.
"""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import func, insert, select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.adapters.http_fetch import FakeFetcher, FetchError
from app.adapters.mailer import FakeMailer
from app.core.config import TIMEZONE, Settings
from app.core.crypto import Keyring
from app.core.rls import tenant_session
from app.core.webhook_hmac import assinar
from app.domain import curadoria
from app.domain import frescor_comando as fc
from app.domain.report import week_before
from app.models import (
    AtribuicaoEvento,
    AuditLog,
    PartnerCuratedLink,
    QrTelemetryEvent,
    TenantRoute,
    Unidade,
    WeeklyReport,
)
from app.models.enums import MemberRole
from app.workers import manutencao_unidade
from app.workers import unidade_quarto as wu
from app.workers.atlas_pulso import coletar
from app.workers.frescor_parceiro import FrescorCommands, FrescorParceiroService
from app.workers.reminders import MemberCommands, ReminderService
from app.workers.reports import ReportService
from tests.conftest import TEST_DATABASE_MIGRATION_URL, TEST_DATABASE_URL, make_settings
from tests.integration.panel_client import PanelClient, panel_client
from tests.integration.test_comercial import _membro, _usuario
from tests.integration.test_handoffs import (  # noqa: F401 - fixtures
    GUEST,
    MONDAY_10H,
    Sessions,
    World,
    add_member,
    keyring,
    redis,
    world,
)
from tests.integration.test_kit_fisico import _slug
from tests.integration.test_pipeline import setup_tenant

pytestmark = pytest.mark.integration

SEGREDO = "segredo-sintetico-de-teste-da-ponte"
LINHA_TURISMO = "5548988880000"
GESTOR = "+5513999990011"
CORRETOR = "+5513999990012"
HUMANO = {"user-agent": "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/126 Mobile"}
SSID, SENHA = "Pousada Sintetica 5G", "brisa-do-mar-2026"
ROTA = "/api/webhooks/atribuicao-turismo"


@pytest.fixture
def settings() -> Settings:
    return make_settings(
        atribuicao_turismo_webhook_secret=SEGREDO, atribuicao_turismo_whatsapp=LINHA_TURISMO
    )


@pytest.fixture
def panel(settings: Settings) -> Iterator[PanelClient]:
    with panel_client(settings) as client:
        yield client


async def _unidade(app: Sessions, keyring: Keyring, tenant_id: uuid.UUID) -> Unidade:
    async with tenant_session(app, tenant_id) as session:
        unidade = await wu.criar_unidade(session, tenant_id, "Suíte 3", None)
        await session.flush()
        campos = wu.validar_campos({"wifi_ssid": SSID, "wifi_senha": SENHA, "checkout": "11:00"})
        await wu.atualizar_unidade(session, keyring, tenant_id, unidade.id, campos, ativo=True)
        return unidade


async def _parceiro(
    app: Sessions, tenant_id: uuid.UUID, nome: str, whatsapp: str = "48999990000", **extra: Any
) -> PartnerCuratedLink:
    dados = wu.validar_parceiro({
        "nome": nome, "faixa_min_cents": 8000, "faixa_max_cents": 12000, "whatsapp": whatsapp,
        "tags": ["familia"], "sla_miss_threshold": extra.pop("sla", 3),
        "handoff_mode": extra.pop("modo", "whatsapp_externo"),
    })  # fmt: skip
    async with tenant_session(app, tenant_id) as session:
        row = await wu.salvar_parceiro(session, tenant_id, dados, None, active=True)
        await session.flush()
        if extra:
            await session.execute(
                update(PartnerCuratedLink).where(PartnerCuratedLink.id == row.id).values(**extra)
            )
        await session.refresh(row)
        return row


async def _link(app: Sessions, tenant_id: uuid.UUID, link_id: uuid.UUID) -> PartnerCuratedLink:
    async with tenant_session(app, tenant_id) as session:
        row = await session.get(PartnerCuratedLink, link_id)
    assert row is not None
    return row


async def _auditoria(app: Sessions, tenant_id: uuid.UUID, tipo: str) -> list[dict[str, Any]]:
    async with tenant_session(app, tenant_id) as session:
        rows = await session.scalars(select(AuditLog.payload).where(AuditLog.event_type == tipo))
        return list(rows)


# ---------------------------------------------------------------- B1: comando sem LLM


def _comandos(world: World) -> FrescorParceiroService:
    servico = FrescorParceiroService(
        sessions=world.app, keyring=world.processor.keyring, clock=world.clock
    )
    reminders = ReminderService(
        sessions=world.app, gateway=world.gateway, keyring=world.processor.keyring,
        public_base_url="https://painel.exemplo", clock=world.clock,
    )  # fmt: skip
    world.processor.members = MemberCommands(
        reminders, world.service, FrescorCommands(servico, gateway=world.gateway)
    )
    return servico


async def test_ok_hoje_do_parceiro_e_agenda_ok_do_gestor_sem_llm(world: World) -> None:
    _comandos(world)
    um = await _parceiro(world.app, world.tenant, "Passeio de Escuna", GUEST.removeprefix("55"))
    dois = await _parceiro(world.app, world.tenant, "Trilha da Lagoa", "48977770000")
    assert (um.numero, dois.numero) == (1, 2)
    assert not um.freshness_ok and um.last_freshness_at is None

    await world.say("Ok hoje!")  # do WhatsApp cadastrado no vínculo 1
    assert world.gateway.texts[-1].body == fc.resposta(fc.Escolha(fc.Resultado.CONFIRMADO, (1,)))
    agora_um = await _link(world.app, world.tenant, um.id)
    assert agora_um.freshness_ok and agora_um.last_freshness_at == MONDAY_10H
    assert not (await _link(world.app, world.tenant, dois.id)).freshness_ok

    await add_member(world.app, world.tenant, "Gil", GESTOR, MemberRole.GESTOR)
    gestor = GESTOR.removeprefix("+")
    await world.say("AGENDA OK", sender=gestor)
    assert "válidos: 1, 2" in world.gateway.texts[-1].body
    await world.say("agenda ok 9", sender=gestor)
    assert world.gateway.texts[-1].body.startswith("Esse número não é de um parceiro ativo")
    world.advance(30)
    await world.say("AGENDA OK 2", sender=gestor)
    assert "Parceiro 2 " in world.gateway.texts[-1].body
    agora_dois = await _link(world.app, world.tenant, dois.id)
    assert agora_dois.freshness_ok and agora_dois.last_freshness_at == world.clock.now

    await add_member(world.app, world.tenant, "Bia", CORRETOR, MemberRole.CORRETOR)
    enviados = len(world.gateway.texts)
    await world.say("AGENDA OK 1", sender=CORRETOR.removeprefix("+"))  # corretor não confirma
    assert all("Agenda conferida" not in m.body for m in world.gateway.texts[enviados:])

    confirmacoes = await _auditoria(world.app, world.tenant, "partner_freshness_confirmed")
    assert [(c["numeros"], c["via"]) for c in confirmacoes] == [
        ([1], "whatsapp_parceiro"), ([2], "whatsapp_gestor"),
    ]  # fmt: skip
    respostas = await _auditoria(world.app, world.tenant, "partner_freshness_reply")
    assert len(respostas) == 4  # toda resposta enviada grava a trilha
    despejo = json.dumps(confirmacoes + respostas)
    for vazado in (GUEST, GUEST.removeprefix("55"), GESTOR, gestor, "Passeio", "Trilha"):
        assert vazado not in despejo, vazado


async def test_frase_parecida_de_hospede_segue_o_atendimento(world: World) -> None:
    _comandos(world)
    await _parceiro(world.app, world.tenant, "Passeio de Escuna", "48977770000")
    await world.say("ok hoje")  # o hóspede não é parceiro nem gestor
    assert "Agenda conferida" not in world.gateway.texts[-1].body
    assert await _auditoria(world.app, world.tenant, "partner_freshness_confirmed") == []


# ---------------------------------------------------------------- B1: iCal do parceiro

ICAL = (
    b"BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nUID:a\r\nDTSTART;VALUE=DATE:20261228\r\n"
    b"END:VEVENT\r\nEND:VCALENDAR\r\n"
)
URL_ICAL = "https://agenda.exemplo.com.br/parceiro/token-secreto-123.ics"


async def test_ical_do_parceiro_alimenta_a_dmn07_e_falha_rebaixa(
    app_sessions: Sessions, ops_sessions: Sessions, ops_engine: AsyncEngine, keyring: Keyring
) -> None:
    tenant_id, _ = await setup_tenant(app_sessions, ops_sessions, keyring)
    agora = datetime.now(UTC)
    relogio = {"agora": agora}
    fetcher = FakeFetcher(pages={URL_ICAL: ICAL})
    servico = FrescorParceiroService(
        sessions=app_sessions, keyring=keyring, fetcher=fetcher, clock=lambda: relogio["agora"]
    )
    link = await _parceiro(app_sessions, tenant_id, "Passeio de Escuna")
    async with tenant_session(app_sessions, tenant_id) as session:
        row = await session.get(PartnerCuratedLink, link.id)
        assert row is not None
        wu._aplicar_ical(keyring, row, wu.IcalParceiro(url=URL_ICAL, dica="agenda.exemplo.com.br"))
    gravado = await _link(app_sessions, tenant_id, link.id)
    assert gravado.ical_url_enc is not None and b"token-secreto" not in gravado.ical_url_enc

    assert await servico.sync_tenant(tenant_id) == 1
    ok = await _link(app_sessions, tenant_id, link.id)
    assert ok.freshness_ok and ok.last_freshness_at == agora == ok.ical_last_success_at
    assert fetcher.calls == [URL_ICAL]

    relogio["agora"] = agora + timedelta(minutes=15)
    fetcher.pages[URL_ICAL] = FetchError("o endereço respondeu com erro 500")
    assert await servico.sync_tenant(tenant_id) == 0
    falhou = await _link(app_sessions, tenant_id, link.id)
    assert not falhou.freshness_ok and falhou.ical_consecutive_failures == 1
    await manutencao_unidade.refresh_freshness(ops_engine, now=relogio["agora"])
    assert not (await _link(app_sessions, tenant_id, link.id)).freshness_ok  # não reabilita

    relogio["agora"] += timedelta(minutes=1)  # confirmação humana mais nova vale
    async with tenant_session(app_sessions, tenant_id) as session:
        await servico.confirmar(session, tenant_id, [link.numero], via=fc.Via.GESTOR, user_id=None)
    await manutencao_unidade.refresh_freshness(ops_engine, now=relogio["agora"])
    assert (await _link(app_sessions, tenant_id, link.id)).freshness_ok
    relogio["agora"] += timedelta(minutes=15)  # nova falha não derruba a confirmação humana
    assert await servico.sync_tenant(tenant_id) == 0
    assert (await _link(app_sessions, tenant_id, link.id)).freshness_ok
    await manutencao_unidade.refresh_freshness(
        ops_engine, now=relogio["agora"] + timedelta(hours=24)
    )
    assert not (await _link(app_sessions, tenant_id, link.id)).freshness_ok  # > 24 h vence


# ---------------------------------------------------------------- B2: webhook assinado


def _corpo(unidade: Unidade, link: PartnerCuratedLink, tipo: str, **extra: Any) -> dict[str, Any]:
    return {
        "event_id": extra.pop("event_id", f"evt-{uuid.uuid4().hex}"),
        "placement_id": unidade.id.hex[:12], "partner_link_id": link.id.hex[:8],
        "event_type": tipo, "occurred_at": datetime.now(UTC).isoformat(),
        "trace_id": f"trc-{uuid.uuid4().hex[:12]}", **extra,
    }  # fmt: skip


def _enviar(
    panel: PanelClient, corpo: dict[str, Any] | bytes, *, segredo: str = SEGREDO,
    atraso: int = 0, assinatura: str | None = None,
) -> Any:  # fmt: skip
    bruto = corpo if isinstance(corpo, bytes) else json.dumps(corpo).encode()
    ts = str(int(time.time()) - atraso)
    return panel.http.post(
        ROTA, content=bruto,
        headers={"content-type": "application/json", "x-atribuicao-timestamp": ts,
                 "x-atribuicao-assinatura": assinatura or assinar(segredo, ts, bruto)},
    )  # fmt: skip


async def test_webhook_hmac_anti_replay_contrato_idempotencia_e_sla(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions, keyring: Keyring
) -> None:
    tenant_id, _ = await setup_tenant(app_sessions, ops_sessions, keyring)
    unidade = await _unidade(app_sessions, keyring, tenant_id)
    link = await _parceiro(app_sessions, tenant_id, "Passeio de Escuna", sla=2)

    perdido = _corpo(unidade, link, "handoff_missed")
    assert _enviar(panel, perdido).json() == {"status": "aplicado"}
    assert _enviar(panel, perdido).json() == {"status": "ja_processado"}  # reenvio: sem efeito
    assert (await _link(app_sessions, tenant_id, link.id)).missed_handoffs_streak == 1
    assert _enviar(panel, _corpo(unidade, link, "handoff_missed")).status_code == 200
    pausado = await _link(app_sessions, tenant_id, link.id)
    assert pausado.sla_auto_paused and pausado.missed_handoffs_streak == 2
    [aviso] = await _auditoria(app_sessions, tenant_id, "partner_sla_paused")
    assert aviso["numero"] == link.numero and aviso["sequencia"] == 2 and aviso["limite"] == 2

    assumido = _corpo(unidade, link, "partner_claimed", origin_tenant_id=str(tenant_id))
    assert _enviar(panel, assumido).json() == {"status": "aplicado"}
    zerado = await _link(app_sessions, tenant_id, link.id)
    assert zerado.missed_handoffs_streak == 0 and zerado.sla_auto_paused  # despausar é do gestor
    reserva = _corpo(unidade, link, "booking_confirmed", estimated_value_cents=45_000)
    assert _enviar(panel, reserva).status_code == 200
    assert _enviar(panel, reserva).json() == {"status": "ja_processado"}
    assert _enviar(panel, _corpo(unidade, link, "whatsapp_handoff_started")).status_code == 200

    async with tenant_session(app_sessions, tenant_id) as session:
        eventos = sorted((await session.scalars(select(QrTelemetryEvent.evento))).all())
        livro = (await session.execute(text(
            "SELECT row_to_json(a)::text FROM atribuicao_eventos a"
        ))).scalars().all()  # fmt: skip
    assert eventos == ["booking_confirmed", "partner_claimed"]  # handoff_started não duplica
    assert len(livro) == 5
    assert "45000" in " ".join(livro)
    for vazado in ("48999990000", "Passeio", SSID, SENHA, unidade.token):
        assert vazado not in " ".join(livro), vazado


async def test_webhook_recusa_assinatura_janela_contrato_e_desconhecido(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions, keyring: Keyring
) -> None:
    tenant_id, _ = await setup_tenant(app_sessions, ops_sessions, keyring)
    unidade = await _unidade(app_sessions, keyring, tenant_id)
    link = await _parceiro(app_sessions, tenant_id, "Passeio de Escuna")
    outro, _ = await setup_tenant(app_sessions, ops_sessions, keyring)
    base = _corpo(unidade, link, "partner_claimed")

    assert _enviar(panel, base, segredo="outro-segredo").status_code == 401
    assert _enviar(panel, base, assinatura="sha256=" + "0" * 64).status_code == 401
    assert _enviar(panel, base, atraso=301).status_code == 401  # anti-replay de 5 min
    for extra in ({"nome": "Pessoa Nominal"}, {"telefone": "11999998888"},
                  {"estimated_value_cents": 10.5}, {"event_id": "maria@exemplo.com"}):  # fmt: skip
        assert _enviar(panel, {**base, **extra}).status_code == 400, extra
    assert _enviar(panel, b"{nao e json").status_code == 400
    futuro = {**base, "occurred_at": (datetime.now(UTC) + timedelta(minutes=10)).isoformat()}
    assert _enviar(panel, futuro).status_code == 400
    assert _enviar(panel, {**base, "placement_id": "f" * 12}).status_code == 404
    assert _enviar(panel, {**base, "partner_link_id": "f" * 8}).status_code == 404
    assert _enviar(panel, {**base, "origin_tenant_id": str(outro)}).status_code == 404
    assert _enviar(panel, b"x" * 9000).status_code == 413

    sem_segredo = panel.app.state.settings
    panel.app.state.settings = sem_segredo.model_copy(
        update={"atribuicao_turismo_webhook_secret": None}
    )
    try:
        assert _enviar(panel, base).status_code == 401  # sem segredo, recusa tudo
    finally:
        panel.app.state.settings = sem_segredo
    async with tenant_session(app_sessions, tenant_id) as session:
        assert await session.scalar(select(func.count()).select_from(AtribuicaoEvento)) == 0


# ---------------------------------------------------------------- B2: consolidação e ficha


async def test_consolidacao_nos_dois_modos_e_ficha_sem_d101(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions, keyring: Keyring
) -> None:
    tenant_id, _ = await setup_tenant(app_sessions, ops_sessions, keyring)
    slug = await _slug(app_sessions, tenant_id)
    unidade = await _unidade(app_sessions, keyring, tenant_id)
    externo = await _parceiro(app_sessions, tenant_id, "Passeio de Escuna",
                              last_freshness_at=datetime.now(UTC), freshness_ok=True)  # fmt: skip
    painel = await _parceiro(app_sessions, tenant_id, "Trilha da Lagoa", "48977770000",
                             modo="painel_takeover")  # fmt: skip
    base = f"/a/{slug}/{unidade.token}"

    ida = panel.get(f"{base}/go/parceiro/{externo.id}", headers=HUMANO)
    destino = urlsplit(ida.headers["location"])
    assert ida.status_code == 303 and destino.path == "/48999990000"
    mensagem = unquote(parse_qs(destino.query)["text"][0])
    origem = mensagem.rsplit("Origem: ", 1)[1]
    ficha_url = mensagem.split("Ficha: ", 1)[1].split(" ", 1)[0]
    assert ficha_url.endswith(f"/o/{origem}")
    assert SSID not in mensagem and SENHA not in mensagem and unidade.token not in mensagem

    ficha = panel.get(urlsplit(ficha_url).path, headers=HUMANO)
    assert ficha.status_code == 200
    assert "noindex" in ficha.headers["x-robots-tag"]
    assert '<meta name="robots" content="noindex, nofollow">' in ficha.text
    csp = ficha.headers["content-security-policy"]
    assert "default-src 'none'" in csp and "script-src" not in csp
    assert "Passeio de Escuna" in ficha.text and "Agenda conferida" in ficha.text
    for proibido in (SSID, SENHA, unidade.token, "Suíte 3", "48999990000", "<script",
                     " style=", " onclick=", "Assistente Certo", "Wi-Fi", "11:00"):  # fmt: skip
        assert proibido not in ficha.text, proibido
    adulterada = origem[:-1] + ("0" if origem[-1] != "0" else "1")
    assert panel.get(f"/o/{adulterada}").status_code == 404
    assert panel.get("/o/" + "a" * 60).status_code == 404

    takeover = urlsplit(panel.get(f"{base}/go/parceiro/{painel.id}").headers["location"])
    assert takeover.path == f"/{LINHA_TURISMO}"  # parceiro assume pela linha do turismo
    assert "Origem: " in unquote(parse_qs(takeover.query)["text"][0])

    async with tenant_session(app_sessions, tenant_id) as session:
        await session.execute(update(Unidade).where(Unidade.id == unidade.id).values(ativo=False))
    assert panel.get(urlsplit(ficha_url).path).status_code == 404  # unidade desligada


async def test_painel_numero_modo_e_ical_sem_vazar_link(
    app_sessions: Sessions, ops_sessions: Sessions, keyring: Keyring
) -> None:
    tenant_id, _ = await setup_tenant(app_sessions, ops_sessions, keyring)
    parceiro = {"nome": "Passeio de Escuna", "faixa_min": "80,00", "faixa_max": "120,00",
                "whatsapp": "(48) 99999-0000", "sla": "3"}  # fmt: skip
    with panel_client(make_settings()) as sem_linha:
        sem_linha.login(await _membro(app_sessions, tenant_id, MemberRole.GESTOR))
        recusado = sem_linha.post(
            "/painel/unidades/parceiros", {**parceiro, "handoff_mode": "painel_takeover"}
        )
        assert recusado.headers["location"].endswith("erro=modo_sem_linha")
        ruim = sem_linha.post("/painel/unidades/parceiros", {**parceiro, "ical_url": "ftp://x"})
        assert ruim.headers["location"].endswith("erro=ical_invalido")
        criado = sem_linha.post("/painel/unidades/parceiros", {**parceiro, "ical_url": URL_ICAL})
        assert criado.headers["location"].endswith("ok=parceiro")
        pagina = sem_linha.get("/painel/unidades").text
        assert "Nº 1" in pagina and "iCal conectado" in pagina and "AGENDA OK" in pagina
        assert "token-secreto" not in pagina and "agenda.exemplo.com.br" in pagina
        assert "Linha do turismo" not in pagina  # modo só com a linha configurada
    async with tenant_session(app_sessions, tenant_id) as session:
        salvo = (await session.execute(select(PartnerCuratedLink))).scalar_one()
    assert salvo.numero == 1 and salvo.handoff_mode == "whatsapp_externo"
    assert (
        keyring.decrypt(salvo.ical_url_enc or b"", context=wu.contexto_ical(salvo.id)) == URL_ICAL
    )
    with panel_client(make_settings(atribuicao_turismo_whatsapp=LINHA_TURISMO)) as com_linha:
        com_linha.login(await _membro(app_sessions, tenant_id, MemberRole.GESTOR))
        assert "Linha do turismo" in com_linha.get("/painel/unidades").text
        editado = com_linha.post(
            f"/painel/unidades/parceiros/{salvo.id}",
            {**parceiro, "active": "1", "handoff_mode": "painel_takeover", "ical_remover": "1"},
        )
        assert editado.headers["location"].endswith("ok=parceiro")
    async with tenant_session(app_sessions, tenant_id) as session:
        depois = await session.get(PartnerCuratedLink, salvo.id)
    assert depois is not None and depois.handoff_mode == "painel_takeover"
    assert depois.ical_url_enc is None and depois.ical_url_hint is None and depois.numero == 1


# ---------------------------------------------------------------- B3: resumo de 4 linhas


async def _telemetria(app: Sessions, tenant_id: uuid.UUID, quando: datetime, **n: int) -> None:
    async with tenant_session(app, tenant_id) as session:
        for evento, total in n.items():
            funil = "discovery" if evento in {
                "tour_card_clicked", "whatsapp_handoff_started", "partner_claimed",
                "booking_confirmed",
            } else "utility"  # fmt: skip
            for _ in range(total):
                await session.execute(insert(QrTelemetryEvent).values(
                    tenant_id=tenant_id, occurred_at=quando, funil=funil, evento=evento,
                    idempotency_key=uuid.uuid4().hex, trace_id=uuid.uuid4().hex,
                    rule_version="telemetria-qr-v1",
                ))  # fmt: skip


async def test_resumo_semanal_de_quatro_linhas_no_email_relatorio_painel_e_pulso(
    app_sessions: Sessions, ops_sessions: Sessions, keyring: Keyring, settings: Settings
) -> None:
    tenant_id, _ = await setup_tenant(app_sessions, ops_sessions, keyring)
    vazio, _ = await setup_tenant(app_sessions, ops_sessions, keyring)
    sem_unidade, _ = await setup_tenant(app_sessions, ops_sessions, keyring)
    unidade = await _unidade(app_sessions, keyring, tenant_id)
    await _unidade(app_sessions, keyring, vazio)
    link = await _parceiro(app_sessions, tenant_id, "Passeio de Escuna")
    hoje = datetime.now(TIMEZONE).date()
    inicio, _fim = week_before(hoje)
    meio = datetime.combine(inicio + timedelta(days=2), datetime.min.time(), tzinfo=TIMEZONE)
    await _telemetria(
        app_sessions, tenant_id, meio, qr_scan_opened=5, wifi_copied=3, rules_viewed=2,
        reception_clicked=1, tour_card_clicked=4, whatsapp_handoff_started=2,
        partner_claimed=1, booking_confirmed=1,
    )  # fmt: skip
    await _telemetria(app_sessions, tenant_id, meio - timedelta(days=7), qr_scan_opened=9)
    async with tenant_session(app_sessions, tenant_id) as session:
        await session.execute(insert(AtribuicaoEvento).values(
            tenant_id=tenant_id, occurred_at=meio, event_id="evt-semana-0001",
            event_type="booking_confirmed", unidade_id=unidade.id, partner_link_id=link.id,
            trace_id="trc-semana-0001", estimated_value_cents=45_000,
            rule_version="atribuicao-turismo-v1",
        ))  # fmt: skip
    for t in (tenant_id, vazio, sem_unidade):
        await _membro(app_sessions, t, MemberRole.GESTOR)

    segunda = datetime.combine(hoje - timedelta(days=hoje.weekday()), datetime.min.time(),
                               tzinfo=TIMEZONE) + timedelta(hours=9)  # fmt: skip
    mailer = FakeMailer()
    servico = ReportService(
        sessions=app_sessions, mailer=mailer, public_base_url="https://painel.exemplo",
        clock=lambda: segunda,
    )  # fmt: skip
    for t in (tenant_id, vazio, sem_unidade):
        assert await servico.weekly(t) is not None
    corpo, corpo_vazio, corpo_sem = (m.body for m in mailer.sent)
    esperadas = [
        "Escaneamentos únicos do QR do quarto: 5 (sem robôs, 1 por pessoa a cada 30 min).",
        "Alívio na recepção: 5 dúvidas resolvidas na tela (Wi-Fi 3, regras e check-out 2); "
        "1 pedido de contato com a recepção.",
        "Descoberta local: 4 cliques em parceiros curados e 2 conversas iniciadas com eles.",
        "Resultado atribuído à indicação do quarto: 1 atendimento assumido e 1 reserva "
        "confirmada (R$ 450,00 estimados pelo parceiro).",
    ]
    assert "\n".join(esperadas) in corpo
    assert "QR do quarto: 0 (sem movimento na semana)." in corpo_vazio
    assert "QR do quarto" not in corpo_sem  # hospedagem sem unidade: sem resumo
    async with tenant_session(app_sessions, tenant_id) as session:
        relatorio = (await session.execute(select(WeeklyReport))).scalar_one()
    assert relatorio.metrics["resumo_quarto"]["linhas"] == esperadas
    assert relatorio.metrics["resumo_quarto"]["contagem"]["valor_estimado_cents"] == 45_000

    with panel_client(settings) as panel:
        panel.clock.now = segunda  # o painel mostra a semana completa anterior ao "hoje" dele
        panel.login(await _membro(app_sessions, tenant_id, MemberRole.CORRETOR))
        pagina = panel.get("/painel/unidades").text
    assert "Resumo da semana do QR do quarto" in pagina
    assert all(linha in pagina for linha in esperadas[:3])

    operador, _ = await _usuario(app_sessions, operador=True)
    with panel_client(settings) as panel:
        pulso = await coletar(
            sessions=app_sessions, engine=panel.app.state.db_engine,
            redis=panel.app.state.redis, git_sha=None, probe_seconds=2,
            now=datetime.now(UTC), user_id=operador,
        )  # fmt: skip
    assert pulso["formato"] == "atlas-pulso-v3"
    assert pulso["resumo_quarto_semana"]["escaneamentos"] >= 5
    assert pulso["resumo_quarto_semana"]["valor_estimado_cents"] >= 45_000
    assert "booking_confirmed" in pulso["ponte_turismo_30d"]
    texto = json.dumps(pulso)
    for vazado in (str(tenant_id), "Passeio", SSID, unidade.token):
        assert vazado not in texto, vazado


# ---------------------------------------------------------------- D048 e migração 0034


async def test_atribuicao_append_only_e_expurgo_com_papel_de_operacoes(
    app_sessions: Sessions, ops_sessions: Sessions, ops_engine: AsyncEngine, keyring: Keyring
) -> None:
    tenant_id, _ = await setup_tenant(app_sessions, ops_sessions, keyring)
    agora = datetime.now(UTC)
    async with tenant_session(app_sessions, tenant_id) as session:
        for dias in (181, 179):
            await session.execute(insert(AtribuicaoEvento).values(
                tenant_id=tenant_id, created_at=agora - timedelta(days=dias),
                occurred_at=agora - timedelta(days=dias), event_id=f"evt-antigo-{dias}",
                event_type="handoff_missed", trace_id=f"trc-antigo-{dias}",
                rule_version="atribuicao-turismo-v1",
            ))  # fmt: skip
    for sql in ("DELETE FROM atribuicao_eventos", "UPDATE atribuicao_eventos SET trace_id = 'x'",
                "TRUNCATE atribuicao_eventos"):  # fmt: skip
        with pytest.raises(DBAPIError, match="permission denied"):
            async with tenant_session(app_sessions, tenant_id) as session:
                await session.execute(text(sql))
    apagadas = await manutencao_unidade.purge_expired(
        ops_engine, now=agora, retention_days=180, batch_size=1, batch_pause_seconds=0
    )
    assert apagadas["atribuicao_eventos"] >= 1
    async with tenant_session(app_sessions, tenant_id) as session:
        restam = list(await session.scalars(select(AtribuicaoEvento.event_id)))
    assert restam == ["evt-antigo-179"]


async def test_migracao_0034_desce_e_sobe_com_backfill_idempotente(
    monkeypatch: pytest.MonkeyPatch, app_sessions: Sessions, ops_sessions: Sessions,
    keyring: Keyring,
) -> None:  # fmt: skip
    tenant_id, _ = await setup_tenant(app_sessions, ops_sessions, keyring)
    unidade = await _unidade(app_sessions, keyring, tenant_id)
    await _parceiro(app_sessions, tenant_id, "Passeio de Escuna")
    await _parceiro(app_sessions, tenant_id, "Trilha da Lagoa")
    monkeypatch.setenv("DATABASE_MIGRATION_URL", TEST_DATABASE_MIGRATION_URL)
    config = Config("alembic.ini")
    command.downgrade(config, "0033")
    with psycopg.connect(TEST_DATABASE_URL) as conn:
        assert conn.execute("SELECT to_regclass('atribuicao_eventos')").fetchone() == (None,)
        rotas = conn.execute("SELECT count(*) FROM tenant_route WHERE channel = 'placement'")
        assert rotas.fetchone() == (0,)
    command.upgrade(config, "head")
    with psycopg.connect(TEST_DATABASE_URL) as conn:
        forcado = conn.execute(
            "SELECT relforcerowsecurity FROM pg_class WHERE relname = 'atribuicao_eventos'"
        ).fetchone()
    assert forcado == (True,)
    async with tenant_session(app_sessions, tenant_id) as session:
        rota = await session.scalar(
            select(TenantRoute.tenant_id).where(
                TenantRoute.channel == "placement",
                TenantRoute.external_id == curadoria.placement_id(unidade.id),
            )
        )
        numeros = sorted(await session.scalars(select(PartnerCuratedLink.numero)))
    assert rota == tenant_id  # backfill da rota do placement
    assert numeros == [1, 2]  # backfill do número pela ordem de criação
    assert (
        await wu.tenant_do_placement(app_sessions, curadoria.placement_id(unidade.id)) == tenant_id
    )
