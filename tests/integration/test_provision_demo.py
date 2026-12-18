"""`provision-demo` (D119), portões 1 a 3.

1. `.xlsx`, detecção do catálogo e paridade do `--dry-run` (mesmo plano, mesmo `catalog_hash`).
2. Feed VRSync por arquivo e por link com token: a D118 é reaproveitada e o link nunca vaza.
3. Fail-closed e atomicidade: qualquer erro deixa zero resíduo (imobiliária, gestor, versão,
   link, trilha e convite).
"""

from __future__ import annotations

import json
import logging
import shutil
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import provisioning as prov
from app.adapters.feed_fetch import FakeFeedFetcher, FeedFetchError
from app.adapters.mailer import FakeMailer
from app.cli import CliError, provision_demo
from app.core.config import Settings
from app.core.crypto import Keyring
from app.core.rls import global_session, tenant_session
from app.models import (
    AppUser,
    AuditLog,
    DataSnapshot,
    DemoLink,
    Tenant,
    TenantMember,
)
from app.models.enums import MemberRole, SnapshotStatus, TenantStatus
from app.web.auth import AuthService
from app.workers.queue import WorkQueue
from app.workers.test_drive import TestDriveService
from tests.integration.panel_client import user_with_password

pytestmark = pytest.mark.integration
Sessions = async_sessionmaker[AsyncSession]
FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
XLSX = FIXTURES / "provision_demo" / "catalogo_venda_locacao.xlsx"
PROFILE = FIXTURES / "provision_demo" / "perfil_valido.json"
BAD_PROFILE = FIXTURES / "provision_demo" / "perfil_invalido.json"
FEED = FIXTURES / "vrsync" / "feed_casos_de_fora.xml"
SECRET = "abc123"
FEED_URL = f"https://crm.example.com/feed.xml?token={SECRET}"
NOW = datetime(2026, 12, 17, 15, 0, tzinfo=UTC)
LIMITS = prov.Limits(3000, 30 * 1024 * 1024)


@pytest.fixture
async def redis(settings: Settings) -> AsyncIterator[Redis]:
    client = Redis.from_url(str(settings.redis_url), decode_responses=True)
    await client.flushdb()
    yield client
    await client.flushdb()
    await client.aclose()


@pytest.fixture
def auth(app_sessions: Sessions, redis: Redis, settings: Settings) -> AuthService:
    return AuthService(
        sessions=app_sessions, redis=redis,
        keyring=Keyring.parse(settings.data_encryption_keys.get_secret_value()),
        mailer=FakeMailer(), public_base_url="https://painel.example.com",
    )  # fmt: skip


@pytest.fixture
async def operator(app_sessions: Sessions) -> str:
    user_id, email, password_hash = user_with_password("op")
    async with global_session(app_sessions) as session:
        session.add(AppUser(id=user_id, email=email, display_name="Op", is_operator=True,
                            password_hash=password_hash))  # fmt: skip
    return email


def _request(operator: str, catalog: Path | str, **overrides: Any) -> prov.Request:
    values: dict[str, Any] = {
        "name": None, "gestor_email": f"gestor-{uuid.uuid4().hex[:8]}@example.com",
        "operator_email": operator, "catalog": str(catalog), "profile": PROFILE,
        "modalities": None, "demo_days": 7, "demo_mode": "apresentacao", "demo_limit": 150,
    }  # fmt: skip
    values.update(overrides)
    return prov.Request(**values)


async def _run(
    auth: AuthService, request: prov.Request, *, dry_run: bool = False,
    fetcher: FakeFeedFetcher | None = None, limits: prov.Limits | None = None,
) -> dict[str, Any]:  # fmt: skip
    out = await provision_demo(
        auth, request, dry_run=dry_run, as_json=True, fetcher=fetcher or FakeFeedFetcher(),
        now=NOW, limits=limits or LIMITS,
    )  # fmt: skip
    result: dict[str, Any] = json.loads(out)
    return result


async def _counts(ops: Sessions, redis: Redis) -> dict[str, int]:
    """Tudo o que o comando poderia deixar para trás (papel de operação: sem RLS)."""
    async with ops() as session:
        counts = {
            model.__tablename__: int(
                await session.scalar(select(func.count()).select_from(model)) or 0
            )
            for model in (Tenant, AppUser, TenantMember, DataSnapshot, DemoLink, AuditLog)
        }
    counts["invites"] = len([k async for k in redis.scan_iter("rd:invite:*")])
    return counts


# --- Portão 1 · .xlsx, detecção e paridade do --dry-run -------------------------------------


async def test_dry_run_and_real_run_share_plan_and_catalog_hash(
    auth: AuthService, operator: str, app_sessions: Sessions, ops_sessions: Sessions,
    redis: Redis,
) -> None:  # fmt: skip
    request = _request(operator, XLSX)
    before = await _counts(ops_sessions, redis)
    dry = await _run(auth, request, dry_run=True)
    assert await _counts(ops_sessions, redis) == before  # ensaio não grava nada
    assert dry["ensaio"] is True and "resultado" not in dry
    real = await _run(auth, request)
    assert real["plano"] == dry["plano"]
    assert real["plano"]["catalogo"]["catalog_hash"] == dry["plano"]["catalogo"]["catalog_hash"]
    assert dry["plano"]["imobiliaria"]["modalidades"] == ["locacao_anual", "venda"]
    assert dry["plano"]["imobiliaria"]["nome"] == "Imobiliária Exemplo Litoral"
    assert dry["plano"]["imobiliaria"]["nao_gravado"] == ["email"]

    done = real["resultado"]
    tenant_id = uuid.UUID(done["tenant_id"])
    async with tenant_session(app_sessions, tenant_id) as session:
        tenant = await session.get(Tenant, tenant_id)
        snapshot = await session.scalar(select(DataSnapshot))
        link = await session.scalar(select(DemoLink))
    assert tenant is not None and tenant.status == TenantStatus.ONBOARDING
    assert tenant.modalities == ["locacao_anual", "venda"]
    assert tenant.institutional_profile["creci"] == "J-00000 (fictício)"
    assert "email" not in json.dumps(tenant.institutional_profile)
    assert tenant.broker_hours["0"] == [["09:00", "18:00"]]
    assert snapshot is not None and snapshot.status == SnapshotStatus.APPROVED
    assert tenant.active_snapshot_id == snapshot.id
    assert link is not None and link.mode == "apresentacao" and link.max_messages == 150
    assert (link.expires_at - NOW).days == 7
    assert done["convite_gestor"].startswith("https://painel.example.com/convite/")

    token = done["test_drive"]["url"].rsplit("/", 1)[1]
    drive = TestDriveService(sessions=app_sessions, queue=WorkQueue(redis), clock=lambda: NOW)
    cookie = await drive.open_link(token)
    assert cookie is not None and await drive.visit(cookie) is not None  # link funciona

    async with tenant_session(app_sessions, tenant_id) as session:
        events = list((await session.scalars(select(AuditLog.event_type))).all())
    assert {"tenant_created", "snapshot_imported", "snapshot_approved",
            "test_drive_created", "demo_provisioned"} <= set(events)  # fmt: skip


async def test_text_output_is_ready_to_copy(auth: AuthService, operator: str) -> None:
    out = await provision_demo(
        auth, _request(operator, XLSX), dry_run=False, as_json=False,
        fetcher=FakeFeedFetcher(), now=NOW, limits=LIMITS,
    )  # fmt: skip
    for expected in ("Tenant ID:", "Modalidades: Locação anual, Venda", "catalog_hash:",
                     "Erros: 0", "Convite do gestor (vale 72 h):", "Link do test-drive",
                     "/demo/entrar/"):  # fmt: skip
        assert expected in out


@pytest.mark.parametrize(
    ("source", "renamed", "message"),
    [(FEED, "feed.xlsx", "a extensão diz .xlsx mas o conteúdo é XML"),
     (XLSX, "planilha.xml", "a extensão diz .xml mas o conteúdo é planilha .xlsx"),
     (PROFILE, "perfil.xlsx", "a extensão diz .xlsx mas o conteúdo é outro formato"),
     (PROFILE, "perfil.csv", "formato não suportado (.csv)")],
)  # fmt: skip
async def test_extension_and_content_must_agree(
    auth: AuthService, operator: str, tmp_path: Path, ops_sessions: Sessions, redis: Redis,
    source: Path, renamed: str, message: str,
) -> None:  # fmt: skip
    target = tmp_path / renamed
    shutil.copy(source, target)
    before = await _counts(ops_sessions, redis)
    with pytest.raises(CliError, match=message.replace("(", r"\(").replace(")", r"\)")):
        await _run(auth, _request(operator, target))
    assert await _counts(ops_sessions, redis) == before


@pytest.mark.parametrize("catalog", ["file:///etc/passwd", "ftp://example.com/feed.xml"])
async def test_other_schemes_are_refused(auth: AuthService, operator: str, catalog: str) -> None:
    with pytest.raises(CliError, match="só com http:// ou https://"):
        await _run(auth, _request(operator, catalog))


# --- Portão 2 · VRSync e não-vazamento do link ------------------------------------------------


async def test_vrsync_file_reuses_d118(auth: AuthService, operator: str) -> None:
    result = await _run(auth, _request(operator, FEED, profile=None, name="Imobiliária Feed"))
    catalog = result["plano"]["catalogo"]
    assert catalog["origem"] == "vrsync_file" and catalog["imoveis"] == 3
    assert catalog["erros"] == 0
    assert catalog["excluidos"] == {
        "campos_obrigatorios_ausentes": 3, "codigo_duplicado": 1, "codigo_invalido": 1,
        "sem_link_fotos": 1, "sem_preco": 3, "temporada_sem_tarifa_ou_capacidade": 2,
    }  # fmt: skip
    assert result["plano"]["imobiliaria"]["modalidades"] == ["locacao_anual", "venda"]


async def _everything_said(
    app_sessions: Sessions, ops_sessions: Sessions, tenant_id: uuid.UUID | None
) -> str:
    """Toda a trilha gravada (de qualquer imobiliária) e os textos do resultado."""
    async with ops_sessions() as session:
        rows = (await session.execute(select(AuditLog.event_type, AuditLog.payload))).all()
    return json.dumps([list(r) for r in rows], ensure_ascii=False, default=str)


async def test_feed_url_with_token_never_leaks(
    auth: AuthService, operator: str, app_sessions: Sessions, ops_sessions: Sessions,
    caplog: pytest.LogCaptureFixture, capsys: pytest.CaptureFixture[str],
) -> None:  # fmt: skip
    caplog.set_level(logging.DEBUG)
    fetcher = FakeFeedFetcher(pages={FEED_URL: FEED.read_bytes()})
    request = _request(operator, FEED_URL, profile=None, name="Imobiliária Link")
    dry = await provision_demo(
        auth, request, dry_run=True, as_json=True, fetcher=fetcher, now=NOW, limits=LIMITS
    )
    text = await provision_demo(
        auth, request, dry_run=False, as_json=False, fetcher=fetcher, now=NOW, limits=LIMITS
    )
    assert fetcher.calls == [FEED_URL, FEED_URL]
    assert json.loads(dry)["plano"]["catalogo"]["origem"] == "vrsync_url"
    trail = await _everything_said(app_sessions, ops_sessions, None)
    assert '"source_type": "vrsync_url"' in trail
    for leaked in (SECRET, FEED_URL, "crm.example.com"):
        for where in (dry, text, trail, caplog.text, capsys.readouterr().out):
            assert leaked not in where


@pytest.mark.parametrize(
    "page",
    [FeedFetchError("o link respondeu com erro 403"),
     (FIXTURES / "vrsync" / "feed_xxe.xml").read_bytes(), b"<html>login</html>"],
)  # fmt: skip
async def test_feed_url_errors_never_leak_and_leave_nothing(
    auth: AuthService, operator: str, ops_sessions: Sessions, redis: Redis,
    caplog: pytest.LogCaptureFixture, page: bytes | Exception,
) -> None:  # fmt: skip
    caplog.set_level(logging.DEBUG)
    before = await _counts(ops_sessions, redis)
    fetcher = FakeFeedFetcher(pages={FEED_URL: page})
    with pytest.raises(CliError) as caught:
        await _run(auth, _request(operator, FEED_URL, profile=None, name="X"), fetcher=fetcher)
    for leaked in (SECRET, FEED_URL, "crm.example.com"):
        assert leaked not in str(caught.value) and leaked not in caplog.text
    assert await _counts(ops_sessions, redis) == before


# --- Portão 3 · Fail-closed e atomicidade ------------------------------------------------------


async def _existing_user(app_sessions: Sessions) -> str:
    email = f"ja-existe-{uuid.uuid4().hex[:6]}@example.com"
    async with global_session(app_sessions) as session:
        session.add(AppUser(email=email, display_name="Já existe"))
    return email


@pytest.mark.parametrize(
    ("case", "message"),
    [
        ("catalogo_com_erro", "o catálogo tem"),
        ("xxe", "DTD ou entidades"),
        ("acima_do_limite", "limite é 100"),
        ("email_duplicado", "já tem conta no painel"),
        ("modalidade_vazia", "modalidade sem imóvel válido no catálogo: temporada"),
        ("perfil_invalido", "perfil com chave desconhecida: comissao"),
        ("operador_inexistente", "operador ativo"),
        ("validade_invalida", "--demo-days aceita 3 ou 7"),
        ("limite_invalido", "O limite de mensagens vai de 10 a 2000"),
    ],
)
async def test_fail_closed_leaves_zero_residue(
    auth: AuthService, operator: str, app_sessions: Sessions, ops_sessions: Sessions,
    redis: Redis, tmp_path: Path, case: str, message: str,
) -> None:  # fmt: skip
    broken = tmp_path / "quebrada.xlsx"
    broken.write_bytes(b"PK\x03\x04 isto nao e uma planilha")
    many = tmp_path / "muitos.xml"
    listing = (
        "<Listing><ListingID>L{n:04d}</ListingID><Title>Casa {n}</Title>"
        "<TransactionType>For Sale</TransactionType>"
        "<DetailViewUrl>https://example.com/{n}</DetailViewUrl>"
        '<Details><ListPrice currency="BRL">350000</ListPrice></Details></Listing>'
    )
    many.write_text(
        "<ListingDataFeed><Listings>"
        + "".join(listing.format(n=n) for n in range(101))
        + "</Listings></ListingDataFeed>"
    )
    requests = {
        "catalogo_com_erro": _request(operator, broken),
        "xxe": _request(operator, FIXTURES / "vrsync" / "feed_xxe.xml"),
        "acima_do_limite": _request(operator, many),
        "email_duplicado": _request(
            operator, XLSX, gestor_email=await _existing_user(app_sessions)
        ),
        "modalidade_vazia": _request(operator, XLSX, modalities="temporada,venda"),
        "perfil_invalido": _request(operator, XLSX, profile=BAD_PROFILE),
        "operador_inexistente": _request("ninguem@example.com", XLSX),
        "validade_invalida": _request(operator, XLSX, demo_days=5),
        "limite_invalido": _request(operator, XLSX, demo_limit=5),
    }
    before = await _counts(ops_sessions, redis)
    with pytest.raises(CliError, match=message):
        await _run(auth, requests[case], limits=prov.Limits(100, 30 * 1024 * 1024))
    assert await _counts(ops_sessions, redis) == before


async def test_failure_after_every_write_rolls_everything_back(
    auth: AuthService, operator: str, ops_sessions: Sessions, redis: Redis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    """Atomicidade: a última etapa (o convite, depois da imobiliária, da versão aprovada, do
    link e das trilhas) falha → nada fica."""
    before = await _counts(ops_sessions, redis)

    async def broken_invite(user_id: uuid.UUID) -> str:
        raise ConnectionError("redis fora do ar")

    monkeypatch.setattr(auth, "invite_link", broken_invite)
    with pytest.raises(ConnectionError):
        await _run(auth, _request(operator, XLSX))
    assert await _counts(ops_sessions, redis) == before


async def test_explicit_modalities_subset_is_respected(auth: AuthService, operator: str) -> None:
    result = await _run(auth, _request(operator, XLSX, modalities="venda"))
    assert result["plano"]["imobiliaria"]["modalidades"] == ["venda"]


async def test_gestor_is_member_and_invite_is_redeemable(
    auth: AuthService, operator: str, app_sessions: Sessions, redis: Redis
) -> None:
    result = await _run(auth, _request(operator, XLSX))
    tenant_id = uuid.UUID(result["resultado"]["tenant_id"])
    async with tenant_session(app_sessions, tenant_id) as session:
        roles = list((await session.scalars(select(TenantMember.role))).all())
    assert roles == [MemberRole.GESTOR]
    assert len([k async for k in redis.scan_iter("rd:invite:*")]) == 1
