"""Integração da Fase N+2 — motor VRSync contra o Postgres de teste real.

Cobre o que só aparece quando banco e lógica se encontram:
(a) falha fechada do RLS nas tabelas novas;
(b) ciclo real do motor: atualização idempotente + HTTP 304 renovando frescor;
(c) disjuntor aberto bloqueando a aplicação e o override humano auditável;
(d) feed inválido registrando falha de esquema.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.adapters.feed_fetch import ConditionalGet, FetchNotModified, FetchOk
from app.core.rls import tenant_session
from app.importer.vrsync_engine import CicloError, sincronizar_catalogo
from app.models import DataSnapshot, Property
from app.models.enums import SnapshotSource, SnapshotStatus
from app.models.sync import SyncRun, SyncSource
from tests.factories import create_tenant

pytestmark = pytest.mark.integration

FIX = Path("tests/fixtures/vrsync_n2")
NOW = datetime(2026, 12, 23, 12, 0, tzinfo=UTC)
CONNECTOR = "vrsync-teste"


class _StubFetcher:
    """Roteiro fixo de respostas: bytes valem Download, `FetchNotModified` vale 304."""

    def __init__(self, itens: list[object]) -> None:
        self.itens = list(itens)
        self.chamadas = 0

    async def fetch(self, url: str) -> bytes:
        raise AssertionError("método não usado pelo ciclo N+2")

    async def fetch_conditional(
        self, url: str, *, conditional: ConditionalGet | None = None
    ) -> FetchOk | FetchNotModified:
        self.chamadas += 1
        idx = min(self.chamadas - 1, len(self.itens) - 1)
        item = self.itens[idx]
        if item is FetchNotModified:
            return FetchNotModified()
        assert isinstance(item, bytes)
        return FetchOk(
            content=item,
            etag='w/"v1"',
            last_modified="Wed, 23 Dec 2026 00:00:00 GMT",
        )


def _conteudo(nome: str) -> bytes:
    return (FIX / nome).read_bytes()


async def _snapshot(session: AsyncSession, tenant_id: uuid.UUID, version: int) -> DataSnapshot:
    snap = DataSnapshot(
        tenant_id=tenant_id,
        version=version,
        source=SnapshotSource.UPLOAD,
        status=SnapshotStatus.APPROVED,
        content_hash=hashlib.sha256(f"{tenant_id}-{version}".encode()).hexdigest(),
        approved_at=NOW,
    )  # fmt: skip
    session.add(snap)
    await session.flush()
    return snap


async def _preparar_imovel(
    app: async_sessionmaker[AsyncSession], tenant_id: uuid.UUID, code: str = "CASA001"
) -> uuid.UUID:
    async with tenant_session(app, tenant_id) as s:
        snap = await _snapshot(s, tenant_id, 1)
        prop = Property(
            tenant_id=tenant_id, snapshot_id=snap.id, code=code,
            title="Título antigo", neighborhood="Centro", max_guests=8, bedrooms=3,
            suites=1, bathrooms=2, parking_spots=2, property_type="casa",
            modalities=["venda"], sale_price_cents=1,
        )  # fmt: skip
        s.add(prop)
        await s.flush()
    return snap.id


async def _criar_fonte(
    app: async_sessionmaker[AsyncSession], tenant_id: uuid.UUID, **campos: Any
) -> None:
    async with tenant_session(app, tenant_id) as session:
        session.add(SyncSource(
            tenant_id=tenant_id, connector_id=CONNECTOR, sync_domain="catalog",
            source_kind="xml_feed", feed_url="https://feed.exemplo.com/feed.xml",
            **campos,
        ))  # fmt: skip
        await session.flush()


async def test_sem_tenant_definido_nada_e_visivel(app_engine: AsyncEngine) -> None:
    async with app_engine.connect() as conn:
        fontes = (await conn.execute(text("select count(*) from sync_sources"))).scalar_one()
        corridas = (await conn.execute(text("select count(*) from sync_runs"))).scalar_one()
    assert fontes == 0 and corridas == 0


async def test_ciclo_atualiza_e_depois_so_renovar_com_304(
    app_sessions: async_sessionmaker[AsyncSession], ops_sessions: async_sessionmaker[AsyncSession]
) -> None:
    tenant_id = await create_tenant(ops_sessions)
    await _preparar_imovel(app_sessions, tenant_id)
    await _criar_fonte(app_sessions, tenant_id)

    fetcher = _StubFetcher([_conteudo("feed_ok.xml"), FetchNotModified])
    primeiro = await sincronizar_catalogo(
        app_sessions, tenant_id, connector_id=CONNECTOR, fetcher=fetcher, max_bytes=30_000_000
    )
    assert primeiro["status"] == "ok"
    assert primeiro["aplicados"] == 1  # só CASA001 existe; CASA002 fica para a curadoria humana
    assert primeiro["novos"] >= 1

    segundo = await sincronizar_catalogo(
        app_sessions, tenant_id, connector_id=CONNECTOR, fetcher=fetcher, max_bytes=30_000_000
    )
    assert segundo["status"] == "not_modified"

    async with tenant_session(app_sessions, tenant_id) as session:
        prop = await session.scalar(select(Property).where(Property.code == "CASA001"))
        assert prop is not None
        assert prop.title == "Casa à venda no Centro"
        assert prop.sale_price_cents == 45_000_000
        assert prop.catalog_source_kind == "xml_feed"
        assert prop.catalog_content_hash and prop.catalog_synced_at is not None
        fonte = await session.scalar(select(SyncSource).where(SyncSource.connector_id == CONNECTOR))
        assert fonte is not None and fonte.last_success_at is not None
        criado = await session.scalar(select(Property).where(Property.code == "CASA002"))
        assert criado is None


async def test_disjuntor_aberto_bloqueia_aplicacao(
    app_sessions: async_sessionmaker[AsyncSession], ops_sessions: async_sessionmaker[AsyncSession]
) -> None:
    tenant_id = await create_tenant(ops_sessions)
    await _preparar_imovel(app_sessions, tenant_id)
    await _criar_fonte(
        app_sessions, tenant_id,
        max_drop_pct=30.0, min_drop_count=1, block_on_empty=True,
        last_active_count=8,
    )  # fmt: skip

    fetcher = _StubFetcher([_conteudo("feed_drop.xml")])
    resultado = await sincronizar_catalogo(
        app_sessions, tenant_id, connector_id=CONNECTOR, fetcher=fetcher, max_bytes=30_000_000
    )
    assert resultado["status"] == "circuit_open"
    assert resultado["decisao"]["action"] == "trip_circuit"
    assert resultado["aplicados"] == 0

    async with tenant_session(app_sessions, tenant_id) as session:
        run = await session.scalar(select(SyncRun).where(SyncRun.connector_id == CONNECTOR))
        assert run is not None and run.status == "circuit_open"


async def test_override_humano_do_disjuntor_permitido_e_auditado(
    app_sessions: async_sessionmaker[AsyncSession], ops_sessions: async_sessionmaker[AsyncSession]
) -> None:
    tenant_id = await create_tenant(ops_sessions)
    await _preparar_imovel(app_sessions, tenant_id)
    await _criar_fonte(
        app_sessions, tenant_id,
        max_drop_pct=30.0, min_drop_count=1, last_active_count=8,
    )  # fmt: skip

    fetcher = _StubFetcher([_conteudo("feed_drop.xml")])
    resultado = await sincronizar_catalogo(
        app_sessions, tenant_id, connector_id=CONNECTOR, fetcher=fetcher,
        force=True, reason="manutencao programada", actor_id="operador:teste", max_bytes=30_000_000,
    )  # fmt: skip
    assert resultado["status"] == "ok"
    assert resultado["decisao"]["action"] != "trip_circuit"
    assert resultado["decisao"]["actor_id"] == "operador:teste"


async def test_feed_invalido_registra_falha_esquema(
    app_sessions: async_sessionmaker[AsyncSession], ops_sessions: async_sessionmaker[AsyncSession]
) -> None:
    tenant_id = await create_tenant(ops_sessions)
    await _criar_fonte(app_sessions, tenant_id)
    ruim = b'<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY x "y">]><ListingDataFeed/>'
    fetcher = _StubFetcher([ruim])
    with pytest.raises(CicloError):
        await sincronizar_catalogo(
            app_sessions, tenant_id, connector_id=CONNECTOR, fetcher=fetcher, max_bytes=30_000_000
        )
    async with tenant_session(app_sessions, tenant_id) as session:
        run = await session.scalar(select(SyncRun).where(SyncRun.connector_id == CONNECTOR))
        assert run is not None and run.status == "failed"


async def test_lote_vazio_bloqueia_e_forca_libera_depois_do_override(
    app_sessions: async_sessionmaker[AsyncSession], ops_sessions: async_sessionmaker[AsyncSession]
) -> None:
    tenant_id = await create_tenant(ops_sessions)
    await _criar_fonte(
        app_sessions, tenant_id,
        block_on_empty=True, max_drop_pct=30.0, min_drop_count=1, last_active_count=3,
    )  # fmt: skip
    vazio = _conteudo("feed_vazio.xml")
    fetcher = _StubFetcher([vazio, vazio])

    bloqueado = await sincronizar_catalogo(
        app_sessions, tenant_id, connector_id=CONNECTOR, fetcher=fetcher, max_bytes=30_000_000
    )
    assert bloqueado["status"] == "circuit_open"
    assert bloqueado["decisao"]["action"] == "trip_circuit"
    assert bloqueado["aplicados"] == 0

    liberado = await sincronizar_catalogo(
        app_sessions, tenant_id, connector_id=CONNECTOR, fetcher=fetcher, max_bytes=30_000_000,
        force=True, reason="lote suspenso manualmente", actor_id="operador:teste",
    )  # fmt: skip
    assert liberado["status"] == "ok"
    assert liberado["decisao"]["action"] != "trip_circuit"
    assert liberado["decisao"]["actor_id"] == "operador:teste"
    assert liberado["aplicados"] == 0
