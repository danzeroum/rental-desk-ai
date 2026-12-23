"""Conector Universal VRSync sobre btv-sync (Fase N+2).

Segue o padrão BTV-SYNC-STD-001 v0.1.0 (danzeroum/btv-sync@v0.1.0), adaptado ao host:

- Exatamente DUAS tabelas novas: `sync_sources` e `sync_runs` — **sem** `sync_item_states`
  (o estado por imóvel vive nas colunas escopadas por domínio da própria `property`).
- `sync_sources`: chave `(tenant_id, connector_id, sync_domain)` com política declarada
  (`max_age_seconds`, `max_drop_pct` em pontos percentuais [contrato S4], `min_drop_count`,
  `block_on_empty`, `allow_manual_exempt`) mais ponteiros de proveniência (`etag`,
  `last_modified`, `last_success_at`, `last_active_count`).
- `sync_runs`: **append-only** para o papel da aplicação (`REVOKE UPDATE, DELETE, TRUNCATE`);
  sem `data_freshness` estático nem boolean `not_modified` (regras S1/S2); `status`
  representa 304 como "not_modified" e nada além disso.
- `property`: colunas `catalog_synced_at`, `catalog_source_kind`, `catalog_content_hash`
  (sha256 hex) — contrato `btv.sync.item-state.v1` escopado por domínio, preparado para um
  futuro `calendar_synced_at` sem colidir.
- RLS fail-closed por `app_current_tenant()`, grants mínimos e downgrade limpo.

Revision ID: 0037
Revises: 0036
Create Date: 2026-12-28 10:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0037"
down_revision: str | None = "0036"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SOURCES = "sync_sources"
RUNS = "sync_runs"

DOMAINOS = ("catalog", "calendar", "rates", "inventory", "registry", "custom")
ORIGENS = ("crm", "erp", "manual", "registry", "sensor", "xml_feed", "ical")
STATUS_RUN = ("ok", "not_modified", "partial", "failed", "circuit_open")
CLASSES_ERRO = ("none", "timeout", "auth", "schema_mismatch", "source_unavailable", "circuit_breaker", "internal")

APP_ROLE = "rentaldesk_app"
OPS_ROLE = "rentaldesk_ops"


def _in(column: str, valores: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in valores)


def upgrade() -> None:
    # --- Tabelas btv-sync ------------------------------------------------------
    op.create_table(
        SOURCES,
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("connector_id", sa.String(length=80), nullable=False),
        sa.Column("sync_domain", sa.String(length=20), nullable=False),
        sa.Column("source_kind", sa.String(length=20), nullable=False),
        # Extensão do HOST além do formato de referência do pacote: onde buscar o feed
        # (URL pública HTTPS validada no fetch; nunca credenciais embutidas).
        sa.Column("feed_url", sa.Text(), nullable=True),
        sa.Column("etag", sa.Text(), nullable=True),
        sa.Column("last_modified", sa.Text(), nullable=True),
        sa.Column("last_success_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_active_count", sa.Integer(), nullable=True),
        sa.Column("max_age_seconds", sa.Integer(), server_default="86400", nullable=False),
        sa.Column("max_drop_pct", sa.Numeric(precision=6, scale=2), server_default="30.00", nullable=False),
        sa.Column("min_drop_count", sa.Integer(), server_default="5", nullable=False),
        sa.Column("block_on_empty", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("allow_manual_exempt", sa.Boolean(), server_default="true", nullable=False),
        sa.CheckConstraint(
            f"sync_domain IN ({_in('sync_domain', DOMAINOS)})", name=op.f(f"ck_{SOURCES}_sync_domain")
        ),
        sa.CheckConstraint(
            f"source_kind IN ({_in('source_kind', ORIGENS)})", name=op.f(f"ck_{SOURCES}_source_kind")
        ),
        sa.CheckConstraint("max_age_seconds > 0", name=op.f(f"ck_{SOURCES}_max_age_seconds")),
        sa.CheckConstraint(
            "max_drop_pct >= 0 AND max_drop_pct <= 100", name=op.f(f"ck_{SOURCES}_max_drop_pct")
        ),
        sa.CheckConstraint("min_drop_count >= 0", name=op.f(f"ck_{SOURCES}_min_drop_count")),
        sa.CheckConstraint("last_active_count IS NULL OR last_active_count >= 0", name=op.f(f"ck_{SOURCES}_last_active_count")),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenant.id"], name=op.f(f"fk_{SOURCES}_tenant_id_tenant"), ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("tenant_id", "connector_id", "sync_domain", name=op.f(f"pk_{SOURCES}")),
    )  # fmt: skip

    op.create_table(
        RUNS,
        sa.Column("id", sa.BigInteger(), sa.Identity(), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("connector_id", sa.String(length=80), nullable=False),
        sa.Column("sync_domain", sa.String(length=20), nullable=False),
        sa.Column("source_kind", sa.String(length=20), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("items_ok", sa.Integer(), server_default="0", nullable=False),
        sa.Column("items_failed", sa.Integer(), server_default="0", nullable=False),
        sa.Column("failed_refs", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("error_class", sa.String(length=20), server_default="none", nullable=False),
        sa.Column("circuit_decision", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_success_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("hash_algorithm", sa.String(length=20), server_default="sha256", nullable=False),
        sa.CheckConstraint(
            f"status IN ({_in('status', STATUS_RUN)})", name=op.f(f"ck_{RUNS}_status")
        ),
        sa.CheckConstraint(
            f"error_class IN ({_in('error_class', CLASSES_ERRO)})", name=op.f(f"ck_{RUNS}_error_class")
        ),
        sa.CheckConstraint("items_ok >= 0", name=op.f(f"ck_{RUNS}_items_ok")),
        sa.CheckConstraint("items_failed >= 0", name=op.f(f"ck_{RUNS}_items_failed")),
        sa.CheckConstraint("finished_at >= started_at", name=op.f(f"ck_{RUNS}_finished_ge_started")),
        sa.CheckConstraint("hash_algorithm <> ''", name=op.f(f"ck_{RUNS}_hash_algorithm")),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenant.id"], name=op.f(f"fk_{RUNS}_tenant_id_tenant"), ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{RUNS}")),
    )  # fmt: skip
    op.create_index(op.f(f"ix_{SOURCES}_tenant_id"), SOURCES, ["tenant_id"])
    op.create_index(op.f(f"ix_{RUNS}_tenant_id"), RUNS, ["tenant_id"])

    # --- RLS fail-closed --------------------------------------------------------
    rls_sql = """
ALTER TABLE {t} ENABLE ROW LEVEL SECURITY;
ALTER TABLE {t} FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON {t}
  USING (tenant_id = app_current_tenant())
  WITH CHECK (tenant_id = app_current_tenant());
"""
    for tabela in (SOURCES, RUNS):
        op.execute(rls_sql.format(t=tabela))

    # --- Grants: aplicação escreve fontes/runs; runs é append-only -------------
    op.execute(
        f"""
GRANT SELECT, INSERT, UPDATE ON {SOURCES} TO {APP_ROLE}, {OPS_ROLE};
GRANT SELECT, INSERT ON {RUNS} TO {APP_ROLE}, {OPS_ROLE};
GRANT USAGE, SELECT ON SEQUENCE sync_runs_id_seq TO {APP_ROLE}, {OPS_ROLE};
REVOKE UPDATE, DELETE, TRUNCATE ON {RUNS} FROM {APP_ROLE};
"""
    )

    # --- Colunas escopadas por domínio na property ------------------------------
    op.add_column("property", sa.Column("catalog_synced_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("property", sa.Column("catalog_source_kind", sa.String(length=20), nullable=True))
    op.add_column("property", sa.Column("catalog_content_hash", sa.String(length=64), nullable=True))
    op.execute(
        f"""
ALTER TABLE property DROP CONSTRAINT IF EXISTS ck_property_catalog_source_kind;
ALTER TABLE property ADD CONSTRAINT ck_property_catalog_source_kind
  CHECK (catalog_source_kind IS NULL OR catalog_source_kind IN ({_in('catalog_source_kind', ORIGENS)}));
"""
    )


def downgrade() -> None:
    # Colunas escopadas fora primeiro.
    op.execute("ALTER TABLE property DROP CONSTRAINT IF EXISTS ck_property_catalog_source_kind")
    op.drop_column("property", "catalog_content_hash")
    op.drop_column("property", "catalog_source_kind")
    op.drop_column("property", "catalog_synced_at")

    # Runs é append-only: a corrente precisa sair inteira junto com a tabela.
    op.execute(f"REVOKE ALL ON {RUNS} FROM {APP_ROLE}, {OPS_ROLE}")
    op.execute("DROP INDEX IF EXISTS ix_sync_runs_lookup")
    op.execute(f"DROP TABLE IF EXISTS {RUNS} CASCADE")
    op.execute(f"DROP TABLE IF EXISTS {SOURCES} CASCADE")
