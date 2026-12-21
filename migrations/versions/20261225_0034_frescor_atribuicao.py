"""Frescor do parceiro (iCal e comando), atribuição cross-container e rota do placement (D136)

- `partner_curated_links`:
  - `numero` (1–99, único por imobiliária): o número do parceiro no painel e no comando
    `AGENDA OK <n>`; backfill pela ordem de criação;
  - `handoff_mode` (`whatsapp_externo` | `painel_takeover`), padrão `whatsapp_externo`;
  - iCal do parceiro: endereço cifrado (`ical_url_enc`), dica só com o domínio, tentativas,
    último sucesso e falhas seguidas (CHECK >= 0).
- `atribuicao_eventos`: livro de idempotência do webhook `AtribuicaoTurismoV1`. FORCE RLS,
  append-only para `rentaldesk_app` (UPDATE, DELETE e TRUNCATE revogados; o expurgo D048 roda
  com `rentaldesk_ops`). Único por `(tenant_id, event_id)`. Índice parcial do resultado
  atribuído (`partner_claimed`, `booking_confirmed`) para o resumo semanal.
- `tenant_route` aceita o canal `placement`: `placement_id` (12 hex da unidade) → imobiliária,
  para o webhook achar o tenant sem papel com BYPASSRLS. Backfill idempotente das unidades.
- Downgrade limpo para a 0033.

Revision ID: 0034
Revises: 0033
Create Date: 2026-12-25 12:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0034"
down_revision: str | None = "0033"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PARCEIROS = "partner_curated_links"
EVENTOS = "atribuicao_eventos"
CANAIS = "'whatsapp', 'slug', 'telegram', 'web', 'ical'"
TIPOS = "event_type IN ('whatsapp_handoff_started', 'partner_claimed', 'booking_confirmed', 'handoff_missed')"  # fmt: skip
RESULTADO = "event_type IN ('partner_claimed', 'booking_confirmed')"


def _sem_force(tables: tuple[str, ...], sql: str) -> None:
    """A migração roda com o dono das tabelas, sem BYPASSRLS: o backfill desliga o FORCE (de
    quem lê e de quem recebe) só dentro da transação da migração."""
    for table in tables:
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
    op.execute(sql)
    for table in tables:
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")


def _parceiros() -> None:
    op.add_column(PARCEIROS, sa.Column("numero", sa.SmallInteger(), nullable=True))
    op.add_column(PARCEIROS, sa.Column("handoff_mode", sa.String(length=20), server_default="whatsapp_externo", nullable=False))  # fmt: skip
    op.add_column(PARCEIROS, sa.Column("ical_url_enc", sa.LargeBinary(), nullable=True))
    op.add_column(PARCEIROS, sa.Column("ical_url_hint", sa.String(length=80), nullable=True))
    op.add_column(PARCEIROS, sa.Column("ical_last_attempt_at", sa.DateTime(timezone=True), nullable=True))  # fmt: skip
    op.add_column(PARCEIROS, sa.Column("ical_last_success_at", sa.DateTime(timezone=True), nullable=True))  # fmt: skip
    op.add_column(PARCEIROS, sa.Column("ical_consecutive_failures", sa.Integer(), server_default=sa.text("0"), nullable=False))  # fmt: skip
    _sem_force(
        (PARCEIROS,),
        f"UPDATE {PARCEIROS} p SET numero = n.numero FROM ("
        " SELECT id, row_number() OVER (PARTITION BY tenant_id ORDER BY created_at, id) AS numero"
        f" FROM {PARCEIROS}) n WHERE p.id = n.id AND p.numero IS NULL",
    )
    op.alter_column(PARCEIROS, "numero", nullable=False)
    op.create_check_constraint(op.f("ck_partner_curated_links_numero_faixa"), PARCEIROS, "numero BETWEEN 1 AND 99")  # fmt: skip
    op.create_check_constraint(
        op.f("ck_partner_curated_links_handoff_mode"), PARCEIROS,
        "handoff_mode IN ('whatsapp_externo', 'painel_takeover')",
    )  # fmt: skip
    op.create_check_constraint(op.f("ck_partner_curated_links_ical_falhas"), PARCEIROS, "ical_consecutive_failures >= 0")  # fmt: skip
    op.create_index("uq_partner_curated_links_numero", PARCEIROS, ["tenant_id", "numero"], unique=True)  # fmt: skip
    op.create_index(
        "ix_partner_curated_links_ical", PARCEIROS, ["tenant_id"],
        postgresql_where=sa.text("ical_url_enc IS NOT NULL"),
    )  # fmt: skip


def _eventos() -> None:
    op.create_table(
        EVENTOS,
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("event_id", sa.String(length=64), nullable=False),
        sa.Column("event_type", sa.String(length=32), nullable=False),
        sa.Column("unidade_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("partner_link_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("trace_id", sa.String(length=64), nullable=False),
        sa.Column("estimated_value_cents", sa.Integer(), nullable=True),
        sa.Column("rule_version", sa.String(length=32), nullable=False),
        sa.CheckConstraint(TIPOS, name=op.f("ck_atribuicao_eventos_tipo")),
        sa.CheckConstraint("estimated_value_cents IS NULL OR estimated_value_cents >= 0", name=op.f("ck_atribuicao_eventos_valor_nao_negativo")),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenant.id"], name=op.f("fk_atribuicao_eventos_tenant_id_tenant"), ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_atribuicao_eventos")),
    )  # fmt: skip
    op.create_index(op.f("ix_atribuicao_eventos_tenant_id"), EVENTOS, ["tenant_id"])
    op.create_index("uq_atribuicao_eventos_idem", EVENTOS, ["tenant_id", "event_id"], unique=True)
    op.create_index("ix_atribuicao_eventos_tenant_quando", EVENTOS, ["tenant_id", "occurred_at"])
    op.create_index("ix_atribuicao_eventos_recebido", EVENTOS, ["created_at"])
    op.create_index(
        "ix_atribuicao_eventos_resultado", EVENTOS, ["tenant_id", "occurred_at"],
        postgresql_where=sa.text(RESULTADO),
    )  # fmt: skip
    op.execute(f"""
ALTER TABLE {EVENTOS} ENABLE ROW LEVEL SECURITY;
ALTER TABLE {EVENTOS} FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON {EVENTOS}
  USING (tenant_id = app_current_tenant())
  WITH CHECK (tenant_id = app_current_tenant());
REVOKE UPDATE, DELETE, TRUNCATE ON {EVENTOS} FROM rentaldesk_app;
""")


def _rota_placement() -> None:
    op.drop_constraint(op.f("ck_tenant_route_channel"), "tenant_route", type_="check")
    op.create_check_constraint(op.f("ck_tenant_route_channel"), "tenant_route", f"channel IN ({CANAIS}, 'placement')")  # fmt: skip
    _sem_force(
        ("tenant_route", "unidades"),
        "INSERT INTO tenant_route (channel, external_id, tenant_id)"
        " SELECT 'placement', substr(replace(u.id::text, '-', ''), 1, 12), u.tenant_id"
        " FROM unidades u ON CONFLICT (channel, external_id) DO NOTHING",
    )


def upgrade() -> None:
    _parceiros()
    _eventos()
    _rota_placement()


def downgrade() -> None:
    _sem_force(("tenant_route",), "DELETE FROM tenant_route WHERE channel = 'placement'")
    op.drop_constraint(op.f("ck_tenant_route_channel"), "tenant_route", type_="check")
    op.create_check_constraint(op.f("ck_tenant_route_channel"), "tenant_route", f"channel IN ({CANAIS})")  # fmt: skip
    op.drop_table(EVENTOS)
    op.drop_index("ix_partner_curated_links_ical", table_name=PARCEIROS)
    op.drop_index("uq_partner_curated_links_numero", table_name=PARCEIROS)
    for check in ("ical_falhas", "handoff_mode", "numero_faixa"):
        op.drop_constraint(op.f(f"ck_partner_curated_links_{check}"), PARCEIROS, type_="check")
    for coluna in (
        "ical_consecutive_failures", "ical_last_success_at", "ical_last_attempt_at",
        "ical_url_hint", "ical_url_enc", "handoff_mode", "numero",
    ):  # fmt: skip
        op.drop_column(PARCEIROS, coluna)
