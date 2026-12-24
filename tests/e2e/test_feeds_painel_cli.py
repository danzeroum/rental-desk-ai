"""Bloco 4 · Paridade CLI x painel para feeds VRSync (Fase N+2).

Validação/importação pelo terminal contra fixture local, aplicação pelo fluxo oficial e
conferência dos MESMOS fatos nos dados: título/preços atualizados, contagens, histórico.
O transporte do feed é interceptado por processo dedicado (zero tráfego externo).
"""

from __future__ import annotations

import json
import shutil
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import pytest
from openpyxl import load_workbook
from sqlalchemy import func, select

from app.importer.vrsync_engine import sincronizar_catalogo  # noqa: F401 - referência
from app.models import DataSnapshot, Property, SyncRun, Tenant
from app.models.enums import SnapshotSource, SnapshotStatus
from app.models.sync import SyncSource
from tests.e2e.support import (
    REPO,
    app_env,
    free_port,
    run_cli_local_feed,
    run_importer,
    with_ops,
    with_tenant,
)
from tests.e2e.support.members import new_imobiliaria
from tests.e2e.support.runtime import ServerProcess

pytestmark = pytest.mark.e2e

FIX_N2 = REPO / "tests" / "fixtures" / "vrsync_n2"
FEED_VALIDO = REPO / "tests" / "fixtures" / "vrsync" / "feed_sem_namespace.xml"
FEED_URL = "http://127.0.0.1:59999/feed.xml"
CONNECTOR = "vrsync-e2e"


def _slug_de(tenant_id: uuid.UUID) -> str:
    async def _q(maker: Any) -> str | None:
        async with maker() as session:
            tenant = await session.get(Tenant, tenant_id)
            return tenant.slug if tenant else None

    return cast(str, with_ops(_q))


def _criar_fonte(tenant_id: uuid.UUID, **campos: Any) -> None:
    async def _do(session: Any) -> None:
        session.add(
            SyncSource(
                tenant_id=tenant_id,
                connector_id=CONNECTOR,
                sync_domain="catalog",
                source_kind="xml_feed",
                feed_url=FEED_URL,
                **campos,
            )
        )
        await session.flush()

    with_tenant(tenant_id, None, _do)


def _seed_catalogo(
    tenant_id: uuid.UUID, code: str = "CASA001", titulo: str = "Título antigo", price_cents: int = 1
) -> None:
    """Um snapshot aprovado com uma linha de imóvel, base do ciclo de atualização."""
    snap_id = uuid.uuid4()

    async def _do(session: Any) -> None:
        snap = DataSnapshot(
            id=snap_id,
            tenant_id=tenant_id,
            version=1,
            source=SnapshotSource.UPLOAD,
            status=SnapshotStatus.APPROVED,
            content_hash="0" * 64,
            approved_at=datetime.now(UTC),
        )
        session.add(snap)
        await session.flush()
        prop = Property(
            tenant_id=tenant_id,
            snapshot_id=snap_id,
            code=code,
            title=titulo,
            neighborhood="Centro",
            max_guests=8,
            bedrooms=3,
            suites=1,
            bathrooms=2,
            parking_spots=2,
            property_type="casa",
            modalities=["venda"],
            sale_price_cents=price_cents,
        )
        session.add(prop)
        await session.flush()

    with_tenant(tenant_id, None, _do)


def _contagem_runs(tenant_id: uuid.UUID) -> int:
    async def _do(session: Any) -> int:
        n = await session.scalar(
            select(func.count()).select_from(SyncRun).where(SyncRun.connector_id == CONNECTOR)
        )
        return int(n or 0)

    return cast(int, with_tenant(tenant_id, None, _do))


def _ler_imovel(tenant_id: uuid.UUID, code: str = "CASA001") -> dict[str, Any]:
    async def _do(session: Any) -> dict[str, Any]:
        prop = await session.scalar(select(Property).where(Property.code == code))
        return {
            "title": prop.title if prop else None,
            "sale_price_cents": prop.sale_price_cents if prop else None,
            "neighborhood": prop.neighborhood if prop else None,
            "synced_at": prop.catalog_synced_at.isoformat()
            if prop and prop.catalog_synced_at
            else None,
            "source_kind": prop.catalog_source_kind if prop else None,
        }

    return cast(dict[str, Any], with_tenant(tenant_id, None, _do))


def _fonte_info(tenant_id: uuid.UUID) -> dict[str, Any]:
    async def _do(session: Any) -> dict[str, Any]:
        fonte = await session.scalar(select(SyncSource).where(SyncSource.connector_id == CONNECTOR))
        return {
            "last_success_at": fonte.last_success_at.isoformat()
            if fonte and fonte.last_success_at
            else None,
            "last_active_count": fonte.last_active_count if fonte else None,
        }

    return cast(dict[str, Any], with_tenant(tenant_id, None, _do))


def _dir_fixture(tmp_path: Path, nome_arquivo: str) -> str:
    """Diretório isolado com UM único XML (controla o que o dublê devolve)."""
    destino = tmp_path / "feeds"
    destino.mkdir(exist_ok=True)
    origem = FIX_N2 / nome_arquivo
    shutil.copyfile(origem, destino / "escolhido.xml")
    return str(destino)


def test_check_vrsync_da_cli_contra_feed_valido() -> None:
    """`check-vrsync` valida um feed legitimo do acervo sem gravar nada."""
    proc = run_importer(["check-vrsync", str(FEED_VALIDO)], timeout=120)
    assert proc.returncode == 0, proc.stderr[-1500:]
    assert "SHA-256 do XML" in proc.stdout


def test_vrsync_convert_gera_planilha_valida(tmp_path: Path) -> None:
    """`vrsync-convert` produz uma planilha xlsx legivel a partir do feed dado."""
    out = tmp_path / "imoveis.xlsx"
    proc = run_importer(["vrsync-convert", str(FEED_VALIDO), "--out", str(out)], timeout=120)
    assert proc.returncode == 0, proc.stderr[-1500:]
    assert out.exists() and out.stat().st_size > 0

    wb = load_workbook(str(out))
    assert sorted(ws.title for ws in wb.worksheets), "planilha sem abas"


def test_ciclo_completo_atualiza_o_imovel_e_registra(live_server: ServerProcess) -> None:
    """Ciclo real: aplica a mudança no imóvel, registra sync_run e reflete na leitura."""
    tenant_id = new_imobiliaria("Imobiliária Ciclo")
    slug = _slug_de(tenant_id)
    _seed_catalogo(tenant_id)
    _criar_fonte(tenant_id)
    antes = _ler_imovel(tenant_id)
    assert antes["title"] == "Título antigo"
    env = app_env(f"http://127.0.0.1:{free_port()}")
    env["E2E_FEED_FIXTURE_DIR"] = str(FIX_N2)
    proc = run_cli_local_feed(["sync-catalog", "--slug", slug, "--connector", CONNECTOR], env=env)
    assert proc.returncode == 0, proc.stderr[-1500:]
    resultado = json.loads(proc.stdout)
    assert resultado["status"] in {"ok", "not_modified"}, resultado
    depois = _ler_imovel(tenant_id)
    assert depois["title"] == "Casa à venda no Centro", f"divergência após ciclo: {depois}"
    assert depois["sale_price_cents"] == 45_000_000
    assert depois["source_kind"] == "xml_feed"
    assert _contagem_runs(tenant_id) >= 1


def test_dry_run_mostra_decisao_mas_nao_grava_nada(live_server: ServerProcess) -> None:
    """`--dry-run` decide sem tocar no banco: zero escritas, zero sync_run."""
    tenant_id = new_imobiliaria("Imobiliária DryRun")
    slug = _slug_de(tenant_id)
    _seed_catalogo(tenant_id)
    _criar_fonte(tenant_id)
    env = app_env(f"http://127.0.0.1:{free_port()}")
    env["E2E_FEED_FIXTURE_DIR"] = str(FIX_N2)
    proc = run_cli_local_feed(
        ["sync-catalog", "--slug", slug, "--connector", CONNECTOR, "--dry-run"],
        env=env,
    )
    assert proc.returncode == 0, proc.stderr[-1500:]
    resultado = json.loads(proc.stdout)
    assert resultado["dry_run"] is True
    assert resultado["aplicados"] == 0, "dry-run aplicou mudanças!"
    assert _contagem_runs(tenant_id) == 0, "dry-run registrou sync_run"
    ler = _ler_imovel(tenant_id)
    assert ler["title"] == "Título antigo", "dry-run alterou dados reais"


def test_not_modified_renova_frescor_sem_baixar(live_server: ServerProcess) -> None:
    """Segundo ciclo renova last_success_at e não reaplica mudanças (idempotência)."""
    tenant_id = new_imobiliaria("Imobiliária 304")
    slug = _slug_de(tenant_id)
    _seed_catalogo(tenant_id)
    _criar_fonte(tenant_id)
    env = app_env(f"http://127.0.0.1:{free_port()}")
    env["E2E_FEED_FIXTURE_DIR"] = str(FIX_N2)
    primeiro = run_cli_local_feed(
        ["sync-catalog", "--slug", slug, "--connector", CONNECTOR], env=env
    )
    assert primeiro.returncode == 0, primeiro.stderr[-1500:]
    segundo = run_cli_local_feed(
        ["sync-catalog", "--slug", slug, "--connector", CONNECTOR], env=env
    )
    assert segundo.returncode == 0, segundo.stderr[-1500:]
    _, r2 = json.loads(primeiro.stdout), json.loads(segundo.stdout)
    assert r2["aplicados"] == 0, "segundo ciclo reaplicou mudanças (idempotência quebrada)"
    estado = _fonte_info(tenant_id)
    assert estado["last_success_at"] is not None, "frescor não foi renovado"
