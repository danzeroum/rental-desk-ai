"""Bloco 4/5 · Disjuntor S4 e frescor do catálogo na trilha real.

Com feeds fake locais (contidos por processo), cobre:
(a) queda de itens acima do limiar abre o circuito e não aplica nada;
(b) --force sem motivo/ator é recusado por design fail-closed (auditoria obrigatória);
(c) override humano com motivo+ator libera o ciclo e fica registrado;
(d) o frescor do catálogo é calculado na leitura, nunca vira dado estático.
"""

from __future__ import annotations

import json
import shutil
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import pytest
from sqlalchemy import select

from app.core.rls import tenant_session
from app.importer.vrsync_engine import frescor_do_catalogo
from app.models import DataSnapshot, Property, SyncRun, SyncSource, Tenant
from app.models.enums import SnapshotSource, SnapshotStatus
from tests.e2e.support import (
    REPO,
    app_env,
    free_port,
    run_cli_local_feed,
    with_ops,
    with_tenant,
)
from tests.e2e.support.members import new_imobiliaria

pytestmark = pytest.mark.e2e

FEED_URL = "http://127.0.0.1:59999/feed.xml"
CONNECTOR = "vrsync-e2e-disjuntor"


def _slug_de(tenant_id: uuid.UUID) -> str:
    async def _q(maker: Any) -> str | None:
        async with maker() as session:
            tenant = await session.get(Tenant, tenant_id)
            return tenant.slug if tenant else None

    return cast(str, with_ops(_q))


def _preparar_casa(tenant_id: uuid.UUID) -> None:
    """Preparo o catálogo com uma casa para os ciclos aplicarem."""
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
        session.add(
            Property(
                tenant_id=tenant_id,
                snapshot_id=snap_id,
                code="CASA001",
                title="Título antigo",
                neighborhood="Centro",
                max_guests=8,
                bedrooms=3,
                suites=1,
                bathrooms=2,
                parking_spots=2,
                property_type="casa",
                modalities=["venda"],
                sale_price_cents=1,
            )
        )
        await session.flush()

    with_tenant(tenant_id, None, _do)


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


def _runs(tenant_id: uuid.UUID) -> list[dict[str, Any]]:
    async def _do(session: Any) -> list[dict[str, Any]]:
        rows = list(
            (
                await session.execute(
                    select(SyncRun)
                    .where(SyncRun.connector_id == CONNECTOR)
                    .order_by(SyncRun.started_at)
                )
            ).scalars()
        )
        return [{"status": r.status, "error_class": r.error_class} for r in rows]

    return cast(list[dict[str, Any]], with_tenant(tenant_id, None, _do))


def _fonte(tenant_id: uuid.UUID) -> dict[str, Any]:
    async def _do(session: Any) -> dict[str, Any]:
        row = await session.scalar(select(SyncSource).where(SyncSource.connector_id == CONNECTOR))
        return {
            "last_active_count": row.last_active_count,
            "last_success_at": row.last_success_at.isoformat()
            if row and row.last_success_at
            else None,
        }

    return cast(dict[str, Any], with_tenant(tenant_id, None, _do))


def _dir_fixture(tmp_path: Path, nome_arquivo: str) -> str:
    destino = tmp_path / "feeds"
    destino.mkdir(exist_ok=True)
    origem = REPO / "tests" / "fixtures" / "vrsync_n2" / nome_arquivo
    shutil.copyfile(origem, destino / "escolhido.xml")
    return str(destino)


def _run_sync(
    slug: str,
    *,
    force: bool = False,
    reason: str | None = None,
    actor: str | None = None,
    fixture_dir: str | None = None,
) -> Any:
    env = app_env(f"http://127.0.0.1:{free_port()}")
    if fixture_dir:
        env["E2E_FEED_FIXTURE_DIR"] = fixture_dir
    args = ["sync-catalog", "--slug", slug, "--connector", CONNECTOR]
    if force:
        args.append("--force")
    if reason:
        args += ["--reason", reason]
    if actor:
        args += ["--actor", actor]
    return run_cli_local_feed(args, env=env, timeout=120)


def test_queda_acima_do_limiar_abre_o_circuito_sem_aplicar(tmp_path: Path) -> None:
    tenant_id = new_imobiliaria("Imobiliária Circuito")
    _preparar_casa(tenant_id)
    _criar_fonte(
        tenant_id, max_drop_pct=30.0, min_drop_count=1, block_on_empty=True, last_active_count=8
    )
    proc = _run_sync(_slug_de(tenant_id), fixture_dir=_dir_fixture(tmp_path, "feed_drop.xml"))
    assert proc.returncode == 0, proc.stderr[-1500:]
    resultado = json.loads(proc.stdout)
    assert resultado["status"] == "circuit_open", resultado
    assert resultado["aplicados"] == 0
    historico = _runs(tenant_id)
    assert any(
        r["status"] == "circuit_open" and r["error_class"] == "circuit_breaker" for r in historico
    )


def test_forca_sem_motivo_e_rejeitada_por_design(tmp_path: Path) -> None:
    tenant_id = new_imobiliaria("Imobiliária ForçaSemMotivo")
    _preparar_casa(tenant_id)
    _criar_fonte(tenant_id, max_drop_pct=30.0, min_drop_count=1, last_active_count=8)
    proc = _run_sync(
        _slug_de(tenant_id), force=True, fixture_dir=_dir_fixture(tmp_path, "feed_ok.xml")
    )
    assert proc.returncode != 0
    erro = proc.stderr.lower()
    assert "exige" in erro or "--force" in erro


def test_override_humano_auditavel_libera_o_ciclo(tmp_path: Path) -> None:
    tenant_id = new_imobiliaria("Imobiliária Override")
    _preparar_casa(tenant_id)
    _criar_fonte(tenant_id, max_drop_pct=30.0, min_drop_count=1, last_active_count=8)
    proc = _run_sync(
        _slug_de(tenant_id),
        force=True,
        reason="manutencao programada e2e",
        actor="operador:e2e",
        fixture_dir=_dir_fixture(tmp_path, "feed_ok.xml"),
    )
    assert proc.returncode == 0, proc.stderr[-1500:]
    resultado = json.loads(proc.stdout)
    assert resultado["status"] == "ok", resultado
    assert resultado["decisao"]["action"] == "human_override"
    assert resultado["decisao"]["actor_id"] == "operador:e2e"


def test_frescor_calculado_na_leitura_sobre_a_fonte_real() -> None:
    tenant_id = new_imobiliaria("Imobiliária Frescor")
    _criar_fonte(tenant_id)

    async def _agora(maker: Any) -> dict[str, Any]:
        async with tenant_session(maker, tenant_id) as session:
            row = await session.scalar(
                select(SyncSource).where(SyncSource.connector_id == CONNECTOR)
            )
            return frescor_do_catalogo(row)

    estado = with_ops(_agora)
    assert "freshness" in estado
    assert isinstance(estado["freshness"], str) and estado["freshness"]
