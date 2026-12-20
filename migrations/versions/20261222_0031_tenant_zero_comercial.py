"""Tenant Zero comercial (P-10B, D130): modo do tenant, Takeover por conversa e fichas

- `tenant.tenant_mode` (`imobiliaria` padrão | `comercial_saas`, CHECK) e
  `tenant.responsavel_nome`. O modo **não** ganha GRANT para `rentaldesk_app`: só o operador
  muda, pelo CLI com o papel de operações. `responsavel_nome` ganha GRANT de coluna.
- `conversation.paused_by_user_id` (quem pausou o bot) e `conversation.last_inbound_at`
  (janela de 24 h). O `bot_paused_until` do Takeover é o `muted_until` que já existe (RF11).
- `comercial_interessado`: ficha operacional do interessado, uma por conversa, FORCE RLS
  `tenant_isolation`, apagada em cascata com a conversa; guarda a etapa do fechamento.
- `checkout_orders`: cobrança oficial do fechamento pelo chat (idempotência por chave e um só
  `pendente` por conversa), FORCE RLS. E-mail e CNPJ só aqui.
- `kit_expedicoes_correios`: envelope do Kit Físico (máquina de estados dos Correios), FORCE RLS.
- Downgrade limpo para a 0030.

Revision ID: 0031
Revises: 0030
Create Date: 2026-12-20 12:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0031"
down_revision: str | None = "0030"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "comercial_interessado"
CHECKOUT = "checkout_orders"
EXPEDICAO = "kit_expedicoes_correios"


def _rls(table: str) -> str:
    return f"""
ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;
ALTER TABLE {table} FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON {table}
  USING (tenant_id = app_current_tenant())
  WITH CHECK (tenant_id = app_current_tenant());
"""


TIERS = "('basico', 'carro_chefe', 'escala')"
ETAPAS = "('nenhuma', 'plano', 'dados', 'cobranca', 'pago')"
STATUS_EXPEDICAO = (
    "status IN ('aguardando_pagamento', 'pago_aguardando_selecao', 'lote_pronto', "
    "'postado_correios', 'entregue', 'endereco_incompleto', 'extraviado_devolvido')"
)
MODALIDADE = (
    "transportadora_modalidade IS NULL OR transportadora_modalidade IN ('correios_pac', "
    "'correios_sedex', 'correios_mini_envios', 'correios_carta_registrada')"
)
STATUS = "status IN ('pendente', 'em_atendimento', 'test_drive', 'fechado', 'encerrado')"
ORIGEM = "origem IN ('landing', 'indicacao', 'grupo_social', 'prospeccao_direta', 'outro')"
PERFIL = "perfil_operacao IN ('A', 'B', 'indefinido')"
PORTE = "porte_carteira IS NULL OR porte_carteira IN ('pequena', 'media', 'grande')"
DOR = (
    "dor_principal IS NULL OR dor_principal IN ('fora_do_horario', 'demora_na_resposta', "
    "'volume_de_mensagens', 'curiosos_sem_qualificacao', 'catalogo_desatualizado')"
)


def upgrade() -> None:
    op.add_column(
        "tenant",
        sa.Column("tenant_mode", sa.String(length=20), server_default="imobiliaria", nullable=False),
    )
    op.create_check_constraint(
        op.f("ck_tenant_tenant_mode"), "tenant", "tenant_mode IN ('imobiliaria', 'comercial_saas')"
    )
    op.add_column("tenant", sa.Column("responsavel_nome", sa.String(length=80), nullable=True))
    op.execute("GRANT UPDATE (responsavel_nome) ON tenant TO rentaldesk_app")

    op.add_column(
        "conversation",
        sa.Column("paused_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        op.f("fk_conversation_paused_by_user_id_app_user"), "conversation", "app_user",
        ["paused_by_user_id"], ["id"], ondelete="SET NULL",
    )  # fmt: skip
    op.add_column(
        "conversation", sa.Column("last_inbound_at", sa.DateTime(timezone=True), nullable=True)
    )

    op.create_table(
        TABLE,
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("conversation_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("status", sa.String(length=20), server_default="pendente", nullable=False),
        sa.Column("origem", sa.String(length=20), server_default="outro", nullable=False),
        sa.Column("perfil_operacao", sa.String(length=12), server_default="indefinido", nullable=False),
        sa.Column("cidade_regiao", sa.String(length=80), nullable=True),
        sa.Column("porte_carteira", sa.String(length=10), nullable=True),
        sa.Column("dor_principal", sa.String(length=40), nullable=True),
        sa.Column("test_drive_solicitado", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("contraproposta_detectada", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("contraproposta_trecho", sa.String(length=160), nullable=True),
        sa.Column("fora_horario", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("triagem_perguntas", postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column("triagem_ultima_pergunta", sa.String(length=20), nullable=True),
        sa.Column("passagem_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("notificacao_pendente", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("notificado_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("retorno_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ultima_mensagem_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ultima_resposta_humana_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ultima_resposta_humana_por", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("fechamento_etapa", sa.String(length=10), server_default="nenhuma", nullable=False),
        sa.Column("fechamento_plano", sa.String(length=12), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(STATUS, name=op.f("ck_comercial_interessado_status")),
        sa.CheckConstraint(ORIGEM, name=op.f("ck_comercial_interessado_origem")),
        sa.CheckConstraint(PERFIL, name=op.f("ck_comercial_interessado_perfil_operacao")),
        sa.CheckConstraint(PORTE, name=op.f("ck_comercial_interessado_porte_carteira")),
        sa.CheckConstraint(DOR, name=op.f("ck_comercial_interessado_dor_principal")),
        sa.CheckConstraint("contraproposta_detectada OR contraproposta_trecho IS NULL", name=op.f("ck_comercial_interessado_trecho_so_com_contraproposta")),
        sa.CheckConstraint(f"fechamento_etapa IN {ETAPAS}", name=op.f("ck_comercial_interessado_fechamento_etapa")),
        sa.CheckConstraint(f"fechamento_plano IS NULL OR fechamento_plano IN {TIERS}", name=op.f("ck_comercial_interessado_fechamento_plano")),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenant.id"], name=op.f("fk_comercial_interessado_tenant_id_tenant"), ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["conversation_id"], ["conversation.id"], name=op.f("fk_comercial_interessado_conversation_id_conversation"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["ultima_resposta_humana_por"], ["app_user.id"], name=op.f("fk_comercial_interessado_ultima_resposta_humana_por_app_user"), ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_comercial_interessado")),
    )  # fmt: skip
    op.create_index(op.f("ix_comercial_interessado_tenant_id"), TABLE, ["tenant_id"])
    op.create_index("uq_comercial_interessado_conversation", TABLE, ["conversation_id"], unique=True)
    op.create_index(
        "ix_comercial_interessado_fila", TABLE, ["tenant_id", "status", "created_at"]
    )
    op.create_index(
        "ix_comercial_interessado_aviso", TABLE, ["tenant_id"],
        postgresql_where=sa.text("notificacao_pendente"),
    )  # fmt: skip
    op.execute(_rls(TABLE))
    _checkout()
    _expedicao()


def _checkout() -> None:
    op.create_table(
        CHECKOUT,
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("conversation_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("plano_tier", sa.String(length=12), nullable=False),
        sa.Column("valor_centavos", sa.Integer(), nullable=True),
        sa.Column("email", sa.String(length=254), nullable=True),
        sa.Column("cnpj", sa.String(length=14), nullable=True),
        sa.Column("status", sa.String(length=10), server_default="pendente", nullable=False),
        sa.Column("chave_idempotencia", sa.String(length=80), nullable=False),
        sa.Column("id_externo", sa.String(length=80), nullable=True),
        sa.Column("link_url", sa.String(length=500), nullable=True),
        sa.Column("expira_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("pago_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("evento_pagamento_id", sa.String(length=80), nullable=True),
        sa.Column("cliente_tenant_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("ativado_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("status IN ('pendente', 'pago', 'expirado', 'cancelado')", name=op.f("ck_checkout_orders_status")),
        sa.CheckConstraint(f"plano_tier IN {TIERS}", name=op.f("ck_checkout_orders_plano_tier")),
        sa.CheckConstraint("valor_centavos IS NULL OR valor_centavos > 0", name=op.f("ck_checkout_orders_valor_positivo")),
        sa.CheckConstraint("cnpj IS NULL OR cnpj ~ '^[0-9]{14}$'", name=op.f("ck_checkout_orders_cnpj_formato")),
        sa.CheckConstraint("status <> 'pago' OR pago_em IS NOT NULL", name=op.f("ck_checkout_orders_pago_com_data")),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenant.id"], name=op.f("fk_checkout_orders_tenant_id_tenant"), ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["conversation_id"], ["conversation.id"], name=op.f("fk_checkout_orders_conversation_id_conversation"), ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_checkout_orders")),
    )  # fmt: skip
    op.create_index(op.f("ix_checkout_orders_tenant_id"), CHECKOUT, ["tenant_id"])
    op.create_index(
        "uq_checkout_orders_chave", CHECKOUT, ["tenant_id", "chave_idempotencia"], unique=True
    )
    op.create_index(
        "uq_checkout_orders_pendente", CHECKOUT, ["conversation_id"], unique=True,
        postgresql_where=sa.text("status = 'pendente'"),
    )  # fmt: skip
    op.create_index("ix_checkout_orders_fila", CHECKOUT, ["tenant_id", "status", "created_at"])
    op.execute(_rls(CHECKOUT))


def _expedicao() -> None:
    op.create_table(
        EXPEDICAO,
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("kit_order_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("status", sa.String(length=30), server_default="aguardando_pagamento", nullable=False),
        sa.Column("codigo_rastreio", sa.String(length=13), nullable=True),
        sa.Column("transportadora_modalidade", sa.String(length=30), nullable=True),
        sa.Column("motivo_excecao", sa.String(length=160), nullable=True),
        sa.Column("postado_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("entregue_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("atualizado_por", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(STATUS_EXPEDICAO, name=op.f("ck_kit_expedicoes_correios_status")),
        sa.CheckConstraint(MODALIDADE, name=op.f("ck_kit_expedicoes_correios_modalidade")),
        sa.CheckConstraint("codigo_rastreio IS NULL OR codigo_rastreio ~ '^[A-Z]{2}[0-9]{9}[A-Z]{2}$'", name=op.f("ck_kit_expedicoes_correios_rastreio_formato")),
        sa.CheckConstraint("status NOT IN ('postado_correios', 'entregue') OR (codigo_rastreio IS NOT NULL AND transportadora_modalidade IS NOT NULL)", name=op.f("ck_kit_expedicoes_correios_postado_com_rastreio")),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenant.id"], name=op.f("fk_kit_expedicoes_correios_tenant_id_tenant"), ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["atualizado_por"], ["app_user.id"], name=op.f("fk_kit_expedicoes_correios_atualizado_por_app_user"), ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_kit_expedicoes_correios")),
    )  # fmt: skip
    op.create_index(op.f("ix_kit_expedicoes_correios_tenant_id"), EXPEDICAO, ["tenant_id"])
    op.create_index(
        "ix_kit_expedicoes_correios_fila", EXPEDICAO, ["tenant_id", "status", "updated_at"]
    )
    op.execute(_rls(EXPEDICAO))


def downgrade() -> None:
    op.drop_table(EXPEDICAO)
    op.drop_table(CHECKOUT)
    op.drop_table(TABLE)
    op.drop_column("conversation", "last_inbound_at")
    op.drop_constraint(
        op.f("fk_conversation_paused_by_user_id_app_user"), "conversation", type_="foreignkey"
    )
    op.drop_column("conversation", "paused_by_user_id")
    op.drop_column("tenant", "responsavel_nome")
    op.drop_constraint(op.f("ck_tenant_tenant_mode"), "tenant", type_="check")
    op.drop_column("tenant", "tenant_mode")
