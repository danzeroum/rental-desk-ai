"""Modo unidade_quarto, curadoria de parceiros, telemetria limpa e custos do LLM (D135)

- `unidades`: QR dentro da casa ou do quarto, token não enumerável (22 caracteres URL-safe),
  Wi-Fi cifrado em repouso, regras em lista. FORCE RLS. Índice único parcial da REF **ativa**.
- `partner_curated_links`: 3 travas booleanas, faixa em centavos, tags em lista, WhatsApp
  comercial do parceiro. FORCE RLS. Índice único parcial do nome entre os vínculos **ativos**.
- `qr_telemetry_events` e `cost_events`: append-only. FORCE RLS; `rentaldesk_app` só insere e lê
  (UPDATE, DELETE e TRUNCATE revogados). O expurgo de 180 dias (D048) roda no scheduler com
  `rentaldesk_ops` (BYPASSRLS, mantém DELETE). `idempotency_key` única por imobiliária.
- `tenant.cost_cap_monthly_brl NUMERIC(12,2)` (CHECK > 0): **sem** GRANT de UPDATE para a
  aplicação; só a operação grava (`definir-teto-custo`, papel de operações).
- Downgrade limpo para a 0032.

Revision ID: 0033
Revises: 0032
Create Date: 2026-12-24 12:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0033"
down_revision: str | None = "0032"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UNIDADES = "unidades"
PARCEIROS = "partner_curated_links"
TELEMETRIA = "qr_telemetry_events"
CUSTOS = "cost_events"
FUNIS = "funil IN ('utility', 'discovery')"
EVENTOS = (
    "evento IN ('qr_scan_opened', 'wifi_copied', 'rules_viewed', 'reception_clicked', "
    "'tour_card_clicked', 'whatsapp_handoff_started', 'partner_claimed', 'booking_confirmed')"
)


def _rls(table: str, *, append_only: bool = False) -> str:
    sql = f"""
ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;
ALTER TABLE {table} FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON {table}
  USING (tenant_id = app_current_tenant())
  WITH CHECK (tenant_id = app_current_tenant());
"""
    if append_only:
        sql += f"REVOKE UPDATE, DELETE, TRUNCATE ON {table} FROM rentaldesk_app;\n"
    return sql


def _id() -> sa.Column:
    return sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False)  # fmt: skip


def _tenant() -> sa.Column:
    return sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False)


def _tempos() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    ]  # fmt: skip


def _fk_tenant(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(["tenant_id"], ["tenant.id"], name=op.f(f"fk_{table}_tenant_id_tenant"), ondelete="RESTRICT")  # fmt: skip


def _unidades() -> None:
    op.create_table(
        UNIDADES,
        _id(),
        _tenant(),
        sa.Column("nome_interno", sa.String(length=60), nullable=False),
        sa.Column("property_ref", sa.String(length=20), nullable=True),
        sa.Column("token", sa.String(length=22), nullable=False),
        sa.Column("ativo", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("wifi_ssid", sa.String(length=32), nullable=True),
        sa.Column("wifi_senha_enc", sa.LargeBinary(), nullable=True),
        sa.Column("checkout", sa.String(length=5), nullable=True),
        sa.Column("regras_json", postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column("telefone_recepcao", sa.String(length=13), nullable=True),
        *_tempos(),
        sa.CheckConstraint("token ~ '^[A-Za-z0-9_-]{22}$'", name=op.f("ck_unidades_token_formato")),
        sa.CheckConstraint("jsonb_typeof(regras_json) = 'array'", name=op.f("ck_unidades_regras_lista")),
        _fk_tenant(UNIDADES),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_unidades")),
    )  # fmt: skip
    op.create_index(op.f("ix_unidades_tenant_id"), UNIDADES, ["tenant_id"])
    op.create_index("uq_unidades_token", UNIDADES, ["tenant_id", "token"], unique=True)
    op.create_index(
        "uq_unidades_ref_ativa", UNIDADES, ["tenant_id", "property_ref"], unique=True,
        postgresql_where=sa.text("property_ref IS NOT NULL AND ativo"),
    )  # fmt: skip
    op.execute(_rls(UNIDADES))


def _parceiros() -> None:
    op.create_table(
        PARCEIROS,
        _id(),
        _tenant(),
        sa.Column("nome", sa.String(length=80), nullable=False),
        sa.Column("descricao", sa.String(length=200), server_default="", nullable=False),
        sa.Column("condicao", sa.String(length=120), server_default="", nullable=False),
        sa.Column("tags", postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column("faixa_min_cents", sa.Integer(), nullable=False),
        sa.Column("faixa_max_cents", sa.Integer(), nullable=False),
        sa.Column("whatsapp", sa.String(length=13), nullable=False),
        sa.Column("ordem", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("freshness_ok", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("last_freshness_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("sla_auto_paused", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("missed_handoffs_streak", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("sla_miss_threshold", sa.Integer(), server_default=sa.text("3"), nullable=False),
        *_tempos(),
        sa.CheckConstraint("jsonb_typeof(tags) = 'array'", name=op.f("ck_partner_curated_links_tags_lista")),
        sa.CheckConstraint("faixa_min_cents >= 0 AND faixa_max_cents >= faixa_min_cents", name=op.f("ck_partner_curated_links_faixa")),
        sa.CheckConstraint("missed_handoffs_streak >= 0", name=op.f("ck_partner_curated_links_streak")),
        sa.CheckConstraint("sla_miss_threshold BETWEEN 1 AND 20", name=op.f("ck_partner_curated_links_sla_threshold")),
        sa.CheckConstraint("whatsapp ~ '^[0-9]{10,13}$'", name=op.f("ck_partner_curated_links_whatsapp_formato")),
        _fk_tenant(PARCEIROS),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_partner_curated_links")),
    )  # fmt: skip
    op.create_index(op.f("ix_partner_curated_links_tenant_id"), PARCEIROS, ["tenant_id"])
    op.execute(
        "CREATE UNIQUE INDEX uq_partner_curated_links_nome_ativo "
        f"ON {PARCEIROS} (tenant_id, lower(nome)) WHERE active"
    )
    op.execute(_rls(PARCEIROS))


def _telemetria() -> None:
    op.create_table(
        TELEMETRIA,
        _id(),
        _tenant(),
        sa.Column("occurred_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("funil", sa.String(length=10), nullable=False),
        sa.Column("evento", sa.String(length=32), nullable=False),
        sa.Column("unidade_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("partner_link_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("idempotency_key", sa.String(length=64), nullable=False),
        sa.Column("trace_id", sa.String(length=64), nullable=False),
        sa.Column("rule_version", sa.String(length=32), nullable=False),
        sa.CheckConstraint(FUNIS, name=op.f("ck_qr_telemetry_events_funil")),
        sa.CheckConstraint(EVENTOS, name=op.f("ck_qr_telemetry_events_evento")),
        _fk_tenant(TELEMETRIA),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_qr_telemetry_events")),
    )  # fmt: skip
    op.create_index(op.f("ix_qr_telemetry_events_tenant_id"), TELEMETRIA, ["tenant_id"])
    op.create_index("uq_qr_telemetry_events_idem", TELEMETRIA, ["tenant_id", "idempotency_key"], unique=True)  # fmt: skip
    op.create_index("ix_qr_telemetry_events_tenant_quando", TELEMETRIA, ["tenant_id", "occurred_at"])  # fmt: skip
    op.create_index("ix_qr_telemetry_events_quando", TELEMETRIA, ["occurred_at"])
    op.execute(_rls(TELEMETRIA, append_only=True))


def _custos() -> None:
    op.create_table(
        CUSTOS,
        _id(),
        _tenant(),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("model", sa.String(length=80), nullable=True),
        sa.Column("tokens_in", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("tokens_out", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("cost_brl", sa.Numeric(precision=12, scale=6), nullable=True),
        sa.Column("is_test_drive", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("trace_id", sa.String(length=64), nullable=False),
        sa.Column("idempotency_key", sa.String(length=64), nullable=False),
        sa.Column("rule_version", sa.String(length=32), nullable=False),
        sa.CheckConstraint("cost_brl IS NULL OR cost_brl >= 0", name=op.f("ck_cost_events_custo_nao_negativo")),
        sa.CheckConstraint("latency_ms IS NULL OR latency_ms >= 0", name=op.f("ck_cost_events_latencia_nao_negativa")),
        sa.CheckConstraint("tokens_in >= 0 AND tokens_out >= 0", name=op.f("ck_cost_events_tokens_nao_negativos")),
        _fk_tenant(CUSTOS),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_cost_events")),
    )  # fmt: skip
    op.create_index(op.f("ix_cost_events_tenant_id"), CUSTOS, ["tenant_id"])
    op.create_index("uq_cost_events_idem", CUSTOS, ["tenant_id", "idempotency_key"], unique=True)
    op.create_index("ix_cost_events_tenant_quando", CUSTOS, ["tenant_id", "created_at"])
    op.create_index("ix_cost_events_quando", CUSTOS, ["created_at"])
    op.execute(_rls(CUSTOS, append_only=True))


def upgrade() -> None:
    op.add_column("tenant", sa.Column("cost_cap_monthly_brl", sa.Numeric(precision=12, scale=2), nullable=True))  # fmt: skip
    op.create_check_constraint(
        op.f("ck_tenant_cost_cap_positivo"), "tenant",
        "cost_cap_monthly_brl IS NULL OR cost_cap_monthly_brl > 0",
    )  # fmt: skip
    _unidades()
    _parceiros()
    _telemetria()
    _custos()


def downgrade() -> None:
    for table in (CUSTOS, TELEMETRIA, PARCEIROS, UNIDADES):
        op.drop_table(table)
    op.drop_constraint(op.f("ck_tenant_cost_cap_positivo"), "tenant", type_="check")
    op.drop_column("tenant", "cost_cap_monthly_brl")
