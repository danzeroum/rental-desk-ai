# ruff: noqa: F811 - as fixtures `drive`, `redis` e `keyring` vêm de test_test_drive/test_pipeline
"""Resumo executivo do test-drive (D119), portões 4 a 6: precisão contra as tabelas, link sem
conversa, link legado, congelamento na revogação e no vencimento (paridade, expurgo LGPD e
idempotência) e acesso só de operador, sem misturar atendimento real nem outro link."""

from __future__ import annotations

import json
import uuid
from collections import Counter
from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import Settings
from app.core.crypto import Keyring
from app.core.rls import global_session, tenant_session
from app.domain import demo_summary as ds
from app.models import (
    AppUser,
    AuditLog,
    Contact,
    Conversation,
    DemoLink,
    DemoVisitor,
    Handoff,
    Message,
    Property,
    SearchResult,
    Tenant,
    TenantMember,
)
from app.models.enums import MemberRole, MessageOrigin
from app.workers.test_drive import SummaryView
from tests.integration.app_client import create_chat
from tests.integration.panel_client import PanelClient, panel_client, user_with_password
from tests.integration.test_pipeline import (  # noqa: F401 - fixtures
    Sessions,
    keyring,
    redis,
    setup_tenant,
)
from tests.integration.test_test_drive import (  # noqa: F401 - fixture
    CHOOSE_TEXT,
    NOW,
    SEARCH_TEXT,
    Drive,
    _operator,
    drive,
)

pytestmark = pytest.mark.integration
WEEKDAYS = {str(day): [["09:00", "18:00"]] for day in range(5)}
OTHER_TEXT = "Tem algo para 4 pessoas de 01/12 a 03/12?"


@pytest.fixture
def panel(settings: Settings) -> Iterator[PanelClient]:
    with panel_client(settings) as client:
        yield client


async def _hours(drive: Drive, ops: Sessions) -> None:
    async with ops() as session, session.begin():
        await session.execute(
            update(Tenant).where(Tenant.id == drive.tenant_id).values(broker_hours=WEEKDAYS)
        )


async def _summary(drive: Drive, link_id: uuid.UUID) -> SummaryView:
    return await drive.service.summary(drive.operator_id, link_id)


async def _scenario(drive: Drive, ops: Sessions) -> DemoLink:
    """Dois visitantes no link: um no horário (busca e escolha), outro às 22h (busca)."""
    await _hours(drive, ops)
    token, link = await drive.link(label="Resumo", validity="3d")
    _, first = await drive.visitor(token)
    await drive.chat(first, SEARCH_TEXT, CHOOSE_TEXT)
    drive.clock.now = NOW + timedelta(hours=12)  # segunda, 22h em São Paulo
    _, second = await drive.visitor(token)
    await drive.chat(second, OTHER_TEXT)
    drive.clock.now = NOW + timedelta(hours=13)
    return link


async def _oracle(drive: Drive, link_id: uuid.UUID) -> dict[str, Any]:
    """Contas feitas direto nas tabelas, por outro caminho que o do coletor."""
    async with tenant_session(drive.app, drive.tenant_id) as session:
        phones = select(DemoVisitor.phone_e164).where(DemoVisitor.link_id == link_id)
        conversations = (
            select(Conversation.id)
            .join(Contact, Contact.id == Conversation.contact_id)
            .where(Contact.phone_e164.in_(phones))
        )

        async def count(model: Any, *where: Any) -> int:
            query = select(func.count()).select_from(model).where(*where)
            return int(await session.scalar(query) or 0)

        rows = await session.scalars(
            select(SearchResult.results).where(SearchResult.conversation_id.in_(conversations))
        )
        codes = Counter(item["code"] for results in rows for item in results)
        titles = dict(
            (await session.execute(select(Property.code, Property.title).distinct())).all()
        )
        private = [
            value
            for row in (await session.execute(select(Property.address, Property.postal_code)))
            for value in row
            if value
        ]
        return {
            "visitors": await count(DemoVisitor, DemoVisitor.link_id == link_id),
            "inbound": await count(
                Message, Message.conversation_id.in_(conversations), Message.direction == "in"
            ),
            "answered": await count(
                Message,
                Message.conversation_id.in_(conversations),
                Message.direction == "out",
                Message.origin == MessageOrigin.ASSISTANT.value,
            ),
            "responses": await count(
                AuditLog,
                AuditLog.conversation_id.in_(conversations),
                AuditLog.event_type == "response_sent",
            ),
            "handoffs": Counter(
                await session.scalars(
                    select(Handoff.reason).where(Handoff.conversation_id.in_(conversations))
                )
            ),
            "codes": codes,
            "titles": titles,
            "private": private,
            "phones": list(await session.scalars(phones)),
        }


# --- Portão 4: precisão, zero conversas e legado ------------------------------------------


async def test_summary_matches_the_tables(drive: Drive, ops_sessions: Sessions) -> None:
    link = await _scenario(drive, ops_sessions)
    view = await _summary(drive, link.id)
    oracle = await _oracle(drive, link.id)
    summary = view.summary
    assert summary is not None and view.origin == ds.ORIGIN_LIVE

    assert summary["sessoes"] == {"visitantes": 2, "aberturas": 2} == {
        "visitantes": oracle["visitors"], "aberturas": 2,
    }  # fmt: skip
    assert summary["mensagens"]["recebidas"] == 3 == oracle["inbound"]
    assert summary["mensagens"]["respondidas"] == oracle["answered"] >= 3
    assert summary["mensagens"]["cota_usada"] == 3
    assert summary["mensagens"]["cota_total"] == 200
    assert summary["mensagens"]["uso_percentual"] == 2  # 3 de 200, arredondado
    assert summary["conversas"] == {"total": 2, "fora_do_horario": 1, "no_horario": 1}
    assert sum(summary["modalidades"].values()) <= oracle["responses"]
    assert summary["modalidades"]["temporada"] >= 2  # as duas buscas
    expected_handoffs = {(h["motivo"], h["quantidade"]) for h in summary["passagens"]["por_motivo"]}
    assert expected_handoffs == set(oracle["handoffs"].items())
    assert summary["passagens"]["total"] == sum(oracle["handoffs"].values()) >= 1
    top = summary["imoveis_mais_mostrados"]
    assert {p["codigo"]: p["vezes"] for p in top} == dict(oracle["codes"]) != {}
    assert all(p["titulo_curto"] == ds.short_title(oracle["titles"][p["codigo"]]) for p in top)
    assert [p["vezes"] for p in top] == sorted((p["vezes"] for p in top), reverse=True)
    assert summary["recusas_seguras"]["total"] == 0
    assert summary["link"]["modo"] == "cliente"

    exported = json.dumps(view.to_json(), ensure_ascii=False)
    for secret in [*oracle["phones"], *oracle["private"], SEARCH_TEXT, CHOOSE_TEXT, OTHER_TEXT]:
        assert secret not in exported
    for key in ("phone", "telefone", "email", "nome", "endereco", "cep", "ip", "label"):
        assert f'"{key}"' not in exported


async def test_safe_refusals_are_counted(drive: Drive, ops_sessions: Sessions) -> None:
    token, link = await drive.link(label="Recusas", validity="3d")
    _, visit = await drive.visitor(token)
    await drive.chat(visit, "Qual a previsão do tempo amanhã?")
    async with tenant_session(drive.app, drive.tenant_id) as session:
        actions = [
            (p.get("decision") or {}).get("action")
            for p in await session.scalars(
                select(AuditLog.payload).where(AuditLog.event_type == "response_sent")
            )
        ]
    summary = (await _summary(drive, link.id)).summary
    assert summary is not None
    expected = sum(a in {"out_of_scope", "out_of_region", "unsupported_modality"} for a in actions)
    assert summary["recusas_seguras"]["total"] == expected
    assert summary["recusas_seguras"]["fora_de_escopo"] == actions.count("out_of_scope")
    assert actions.count("out_of_scope") >= 1  # o caso exercita de fato uma recusa


async def test_link_without_conversations_is_all_zero(drive: Drive) -> None:
    _, link = await drive.link(label="Vazio")
    view = await _summary(drive, link.id)
    summary = view.summary

    assert view.origin == ds.ORIGIN_LIVE and summary is not None
    assert summary["sessoes"] == {"visitantes": 0, "aberturas": 0}
    assert summary["mensagens"]["recebidas"] == summary["mensagens"]["respondidas"] == 0
    assert summary["conversas"] == {"total": 0, "fora_do_horario": 0, "no_horario": 0}
    assert summary["imoveis_mais_mostrados"] == []
    assert summary["passagens"] == {"total": 0, "por_motivo": []}
    assert summary["recusas_seguras"]["total"] == 0
    assert set(summary["modalidades"].values()) <= {0}


async def test_legacy_link_is_unavailable_not_an_error(
    drive: Drive, ops_sessions: Sessions, panel: PanelClient
) -> None:
    """Expurgado antes da 0027 (sem retrato): nada a recalcular, nada estimado."""
    token, link = await drive.link(label="Antigo")
    _, visit = await drive.visitor(token)
    await drive.chat(visit, SEARCH_TEXT)
    await drive.service.revoke(drive.operator_id, link.id)
    async with ops_sessions() as session, session.begin():
        await session.execute(
            update(DemoLink).where(DemoLink.id == link.id).values(summary_snapshot=None)
        )
    await drive.service.purge(drive.tenant_id, link.id, reason="vencido")  # não recalcula

    view = await _summary(drive, link.id)
    assert (view.origin, view.summary, view.frozen) == (ds.ORIGIN_LEGACY, None, None)
    assert view.to_json()["resumo"] is None
    async with ops_sessions() as session:
        assert (
            await session.scalar(select(DemoLink.summary_snapshot).where(DemoLink.id == link.id))
            is None
        )

    _, email = await _operator(drive.app)
    panel.login(email)
    page = panel.get(f"/operador/demo/{link.id}/resumo")
    assert page.status_code == 200 and "Resumo indisponível" in page.text
    exported = panel.get(f"/operador/demo/{link.id}/resumo.json")
    assert exported.status_code == 200
    assert exported.json()["origem"] == ds.ORIGIN_LEGACY and exported.json()["resumo"] is None


async def test_kit_link_without_tenant_is_unavailable(drive: Drive, ops_sessions: Sessions) -> None:
    """Link do kit antigo (D045): sem imobiliária, expurgado na 0026."""
    link_id = uuid.uuid4()
    async with ops_sessions() as session, session.begin():
        session.add(DemoLink(
            id=link_id, tenant_id=None, token_hash=uuid.uuid4().hex, label="kit", mode="cliente",
            expires_at=NOW, max_messages=200, purged_at=NOW,
        ))  # fmt: skip
    view = await _summary(drive, link_id)
    assert view.origin == ds.ORIGIN_LEGACY and view.summary is None


# --- Portão 5: congelamento -----------------------------------------------------------------


async def _frozen(ops: Sessions, link_id: uuid.UUID) -> dict[str, Any] | None:
    async with ops() as session:
        return await session.scalar(select(DemoLink.summary_snapshot).where(DemoLink.id == link_id))


async def _leftovers(drive: Drive, phones: list[str]) -> int:
    return await drive.count(Contact, Contact.phone_e164.in_(phones))


async def test_revoke_freezes_the_same_summary_then_purges(
    drive: Drive, ops_sessions: Sessions
) -> None:
    link = await _scenario(drive, ops_sessions)
    live = await _summary(drive, link.id)
    phones = (await _oracle(drive, link.id))["phones"]
    assert await _leftovers(drive, phones) == 2

    await drive.service.revoke(drive.operator_id, link.id)

    after = await _summary(drive, link.id)
    assert after.origin == ds.ORIGIN_FROZEN
    assert after.summary == live.summary  # paridade: a mesma função, os mesmos fatos
    assert after.frozen is not None and after.frozen["encerramento"] == "revogado"
    assert after.frozen["congelado_em"] == drive.clock.now.isoformat()
    assert await _leftovers(drive, phones) == 0  # expurgo LGPD segue igual
    assert await drive.count(DemoVisitor, DemoVisitor.link_id == link.id) == 0
    stored = json.dumps(await _frozen(ops_sessions, link.id), ensure_ascii=False)
    for secret in [*phones, SEARCH_TEXT, CHOOSE_TEXT, OTHER_TEXT]:
        assert secret not in stored

    first = await _frozen(ops_sessions, link.id)
    drive.clock.now += timedelta(hours=1)
    await drive.service.revoke(drive.operator_id, link.id)  # de novo: não recalcula
    await drive.service.purge(drive.tenant_id, link.id, reason="vencido")
    assert await _frozen(ops_sessions, link.id) == first


async def test_expiry_worker_freezes_the_same_summary(
    drive: Drive, ops_sessions: Sessions, ops_engine: AsyncEngine
) -> None:
    link = await _scenario(drive, ops_sessions)
    live = await _summary(drive, link.id)
    phones = (await _oracle(drive, link.id))["phones"]

    drive.clock.now = NOW + timedelta(days=3)
    assert (await _summary(drive, link.id)).origin == ds.ORIGIN_LIVE  # vencido, ainda não expurgado
    assert await drive.service.purge_expired(ops_engine) >= 1

    after = await _summary(drive, link.id)
    assert after.origin == ds.ORIGIN_FROZEN and after.summary == live.summary
    assert after.frozen is not None and after.frozen["encerramento"] == "vencido"
    assert await _leftovers(drive, phones) == 0
    first = await _frozen(ops_sessions, link.id)
    assert await drive.service.purge_expired(ops_engine) == 0  # nada mais a fazer
    assert await _frozen(ops_sessions, link.id) == first


async def test_freeze_failure_rolls_back_the_purge(
    drive: Drive, ops_sessions: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Retrato e expurgo na mesma transação: falhou um, nada é apagado."""
    link = await _scenario(drive, ops_sessions)
    phones = (await _oracle(drive, link.id))["phones"]

    def boom(_: Any) -> dict[str, Any]:
        raise RuntimeError("falha simulada")

    monkeypatch.setattr(ds, "summarize", boom)
    with pytest.raises(RuntimeError):
        await drive.service.purge(drive.tenant_id, link.id, reason="vencido")
    monkeypatch.undo()

    assert await _leftovers(drive, phones) == 2
    assert await _frozen(ops_sessions, link.id) is None
    async with ops_sessions() as session:
        assert (
            await session.scalar(select(DemoLink.purged_at).where(DemoLink.id == link.id)) is None
        )


async def test_one_failing_link_does_not_hold_back_the_others(
    drive: Drive, ops_sessions: Sessions, ops_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    """O worker segue para os outros links: o expurgo LGPD de um não espera o de outro."""
    broken_token, broken = await drive.link(label="Quebrado")
    good_token, good = await drive.link(label="Bom")
    _, first = await drive.visitor(broken_token)
    _, second = await drive.visitor(good_token)
    await drive.chat(first, SEARCH_TEXT)
    await drive.chat(second, SEARCH_TEXT)
    real = ds.summarize

    def flaky(facts: ds.Facts) -> dict[str, Any]:
        if facts.link_id == str(broken.id):
            raise RuntimeError("falha simulada")
        return real(facts)

    monkeypatch.setattr(ds, "summarize", flaky)
    drive.clock.now = NOW + timedelta(hours=4)
    assert await drive.service.purge_expired(ops_engine) == 1

    assert await _leftovers(drive, [second.phone]) == 0
    assert await _frozen(ops_sessions, good.id) is not None
    assert await _leftovers(drive, [first.phone]) == 1  # intacto, sem retrato pela metade
    assert await _frozen(ops_sessions, broken.id) is None
    monkeypatch.undo()
    assert await drive.service.purge_expired(ops_engine) == 1  # próximo ciclo resolve
    assert await _leftovers(drive, [first.phone]) == 0


# --- Portão 6: isolamento e acesso ----------------------------------------------------------


async def test_real_whatsapp_and_other_links_never_enter(
    drive: Drive, ops_sessions: Sessions
) -> None:
    link = await _scenario(drive, ops_sessions)
    before = (await _summary(drive, link.id)).summary

    await create_chat(drive.app, drive.tenant_id, phone="+5511987650003")
    other_token, other = await drive.link(label="Outro")
    _, visit = await drive.visitor(other_token)
    await drive.chat(visit, SEARCH_TEXT, CHOOSE_TEXT)

    assert (await _summary(drive, link.id)).summary == before
    other_summary = (await _summary(drive, other.id)).summary
    assert other_summary is not None and other_summary["sessoes"]["visitantes"] == 1


async def _member(app: Sessions, tenant_id: uuid.UUID, role: MemberRole) -> str:
    user_id, email, hashed = user_with_password(role.value)
    async with global_session(app) as session:
        session.add(
            AppUser(id=user_id, email=email, display_name=role.value.title(), password_hash=hashed)
        )
    async with tenant_session(app, tenant_id) as session:
        session.add(TenantMember(tenant_id=tenant_id, user_id=user_id, role=role))
    return email


async def test_only_the_operator_sees_the_summary(
    drive: Drive, ops_sessions: Sessions, keyring: Keyring, panel: PanelClient
) -> None:
    link = await _scenario(drive, ops_sessions)
    other_tenant, _ = await setup_tenant(drive.app, ops_sessions, keyring)
    own_gestor = await _member(drive.app, drive.tenant_id, MemberRole.GESTOR)
    other_gestor = await _member(drive.app, other_tenant, MemberRole.GESTOR)
    _, operator_email = await _operator(drive.app)
    urls = (f"/operador/demo/{link.id}/resumo", f"/operador/demo/{link.id}/resumo.json")

    for url in urls:
        anonymous = panel.get(url)
        assert anonymous.status_code == 303 and anonymous.headers["location"] == "/login"
        assert "imoveis_mais_mostrados" not in anonymous.text
    for email in (own_gestor, other_gestor):
        panel.login(email)
        for url in urls:
            denied = panel.get(url)
            assert denied.status_code == 403, (email, url, denied.status_code)
            assert "imoveis_mais_mostrados" not in denied.text
        panel.post("/sair")

    panel.login(operator_email)
    page = panel.get(urls[0])
    assert page.status_code == 200
    assert "Imprimir / Salvar PDF" in page.text and "resumo.json" in page.text
    assert "Ao vivo" in page.text
    exported = panel.get(urls[1])
    assert exported.status_code == 200
    assert "attachment" in exported.headers["content-disposition"]
    assert exported.headers["cache-control"] == "no-store"
    assert exported.json()["origem"] == ds.ORIGIN_LIVE
    assert exported.json()["resumo"]["sessoes"]["visitantes"] == 2
    listing = panel.get("/operador/demo").text
    assert f"/operador/demo/{link.id}/resumo" in listing
    assert panel.get(f"/operador/demo/{uuid.uuid4()}/resumo").status_code == 404
    assert panel.get("/operador/demo/nao-e-uuid/resumo.json").status_code == 404
