"""Fichas de interessados do atendimento comercial (Tenant Zero, D130).

Tabela operacional com RLS por `tenant_id`: guarda o resumo da triagem e o trecho do pedido de
contraproposta (com máscara de dados pessoais). O contato fica só em `contact` (da conversa); o
livro de decisões recebe apenas eventos anônimos. Sai junto com a conversa (exclusão do titular)
e na retenção (contato anonimizado).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Index, String, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TenantScoped, Timestamped, UuidPk, check_in
from app.models.enums import values


class TenantMode(StrEnum):
    IMOBILIARIA = "imobiliaria"
    COMERCIAL_SAAS = "comercial_saas"


class InteressadoStatus(StrEnum):
    PENDENTE = "pendente"
    EM_ATENDIMENTO = "em_atendimento"
    TEST_DRIVE = "test_drive"
    FECHADO = "fechado"
    ENCERRADO = "encerrado"


ORIGENS = ("landing", "indicacao", "grupo_social", "prospeccao_direta", "outro")
PERFIS = ("A", "B", "indefinido")
PORTES = ("pequena", "media", "grande")
DORES = (
    "fora_do_horario",
    "demora_na_resposta",
    "volume_de_mensagens",
    "curiosos_sem_qualificacao",
    "catalogo_desatualizado",
)


ETAPAS_FECHAMENTO = ("nenhuma", "plano", "dados", "cobranca", "pago")
TIERS = ("basico", "carro_chefe", "escala")


class CheckoutStatus(StrEnum):
    PENDENTE = "pendente"
    PAGO = "pago"
    EXPIRADO = "expirado"
    CANCELADO = "cancelado"


STATUS_EXPEDICAO = (
    "aguardando_pagamento",
    "pago_aguardando_selecao",
    "lote_pronto",
    "postado_correios",
    "entregue",
    "endereco_incompleto",
    "extraviado_devolvido",
)
MODALIDADES = (
    "correios_pac",
    "correios_sedex",
    "correios_mini_envios",
    "correios_carta_registrada",
)


class ComercialInteressado(TenantScoped, Timestamped, Base):
    __tablename__ = "comercial_interessado"
    __table_args__ = (
        CheckConstraint(check_in("status", values(InteressadoStatus)), name="status"),
        CheckConstraint(check_in("origem", ORIGENS), name="origem"),
        CheckConstraint(check_in("perfil_operacao", PERFIS), name="perfil_operacao"),
        CheckConstraint(
            f"porte_carteira IS NULL OR {check_in('porte_carteira', PORTES)}",
            name="porte_carteira",
        ),
        CheckConstraint(
            f"dor_principal IS NULL OR {check_in('dor_principal', DORES)}", name="dor_principal"
        ),
        CheckConstraint(
            "contraproposta_detectada OR contraproposta_trecho IS NULL",
            name="trecho_so_com_contraproposta",
        ),
        CheckConstraint(check_in("fechamento_etapa", ETAPAS_FECHAMENTO), name="fechamento_etapa"),
        CheckConstraint(
            f"fechamento_plano IS NULL OR {check_in('fechamento_plano', TIERS)}",
            name="fechamento_plano",
        ),
        Index("uq_comercial_interessado_conversation", "conversation_id", unique=True),
        Index("ix_comercial_interessado_fila", "tenant_id", "status", "created_at"),
        Index(
            "ix_comercial_interessado_aviso",
            "tenant_id",
            postgresql_where=text("notificacao_pendente"),
        ),
    )

    id: Mapped[UuidPk]
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversation.id", ondelete="CASCADE")
    )
    status: Mapped[str] = mapped_column(String(20), server_default=InteressadoStatus.PENDENTE)
    origem: Mapped[str] = mapped_column(String(20), server_default="outro")
    perfil_operacao: Mapped[str] = mapped_column(String(12), server_default="indefinido")
    cidade_regiao: Mapped[str | None] = mapped_column(String(80))
    porte_carteira: Mapped[str | None] = mapped_column(String(10))
    dor_principal: Mapped[str | None] = mapped_column(String(40))
    test_drive_solicitado: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    contraproposta_detectada: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    contraproposta_trecho: Mapped[str | None] = mapped_column(String(160))
    """Pedido como chegou, com `mask_pii`, para o responsável ler antes de responder."""
    fora_horario: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    """O primeiro contato chegou fora do horário comercial (régua do D127)."""
    triagem_perguntas: Mapped[list[str]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    triagem_ultima_pergunta: Mapped[str | None] = mapped_column(String(20))
    passagem_em: Mapped[datetime | None]
    notificacao_pendente: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    """Passagem fora do horário: o aviso sai na abertura do próximo expediente (DMN-03)."""
    notificado_em: Mapped[datetime | None]
    retorno_em: Mapped[datetime | None]
    """Primeira resposta humana depois da passagem."""
    ultima_mensagem_em: Mapped[datetime | None]
    ultima_resposta_humana_em: Mapped[datetime | None]
    ultima_resposta_humana_por: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("app_user.id", ondelete="SET NULL")
    )
    fechamento_etapa: Mapped[str] = mapped_column(String(10), server_default="nenhuma")
    fechamento_plano: Mapped[str | None] = mapped_column(String(12))

    def triagem(self) -> dict[str, Any]:
        return {
            "cidade_regiao": self.cidade_regiao,
            "porte_carteira": self.porte_carteira,
            "perfil_operacao": self.perfil_operacao,
        }


class CheckoutOrder(TenantScoped, Timestamped, Base):
    """Cobrança oficial gerada pelo fechamento no chat (D130). E-mail do responsável e CNPJ só
    aqui (RLS, retenção D097: o e-mail sai junto com o contato); nunca no livro nem nos logs.
    Idempotente: uma chave por pedido e um só `pendente` por conversa."""

    __tablename__ = "checkout_orders"
    __table_args__ = (
        CheckConstraint(check_in("status", values(CheckoutStatus)), name="status"),
        CheckConstraint(check_in("plano_tier", TIERS), name="plano_tier"),
        CheckConstraint("valor_centavos IS NULL OR valor_centavos > 0", name="valor_positivo"),
        CheckConstraint("cnpj IS NULL OR cnpj ~ '^[0-9]{14}$'", name="cnpj_formato"),
        CheckConstraint("status <> 'pago' OR pago_em IS NOT NULL", name="pago_com_data"),
        Index("uq_checkout_orders_chave", "tenant_id", "chave_idempotencia", unique=True),
        Index(
            "uq_checkout_orders_pendente",
            "conversation_id",
            unique=True,
            postgresql_where=text("status = 'pendente'"),
        ),
        Index("ix_checkout_orders_fila", "tenant_id", "status", "created_at"),
    )

    id: Mapped[UuidPk]
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversation.id", ondelete="SET NULL")
    )
    plano_tier: Mapped[str] = mapped_column(String(12))
    valor_centavos: Mapped[int | None]
    email: Mapped[str | None] = mapped_column(String(254))
    cnpj: Mapped[str | None] = mapped_column(String(14))
    status: Mapped[str] = mapped_column(String(10), server_default=CheckoutStatus.PENDENTE)
    chave_idempotencia: Mapped[str] = mapped_column(String(80))
    id_externo: Mapped[str | None] = mapped_column(String(80))
    link_url: Mapped[str | None] = mapped_column(String(500))
    expira_em: Mapped[datetime | None]
    pago_em: Mapped[datetime | None]
    evento_pagamento_id: Mapped[str | None] = mapped_column(String(80))
    cliente_tenant_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    """Imobiliária ativada com esta cobrança (preenchido pelo CLI de operação, D131)."""
    ativado_em: Mapped[datetime | None]


class KitExpedicao(TenantScoped, Timestamped, Base):
    """Envelope do Kit Físico pelos Correios (D130/D131). Mora no tenant da imobiliária dona do
    kit; a operação (gráfica, postagem, entrega) atua pelo modo suporte, sob RLS."""

    __tablename__ = "kit_expedicoes_correios"
    __table_args__ = (
        CheckConstraint(check_in("status", STATUS_EXPEDICAO), name="status"),
        CheckConstraint(
            "transportadora_modalidade IS NULL OR "
            + check_in("transportadora_modalidade", MODALIDADES),
            name="modalidade",
        ),
        CheckConstraint(
            "codigo_rastreio IS NULL OR codigo_rastreio ~ '^[A-Z]{2}[0-9]{9}[A-Z]{2}$'",
            name="rastreio_formato",
        ),
        CheckConstraint(
            "status NOT IN ('postado_correios', 'entregue') OR "
            "(codigo_rastreio IS NOT NULL AND transportadora_modalidade IS NOT NULL)",
            name="postado_com_rastreio",
        ),
        Index("ix_kit_expedicoes_correios_fila", "tenant_id", "status", "updated_at"),
    )

    id: Mapped[UuidPk]
    kit_order_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("kit_fisico_orders.id", ondelete="SET NULL")
    )
    status: Mapped[str] = mapped_column(String(30), server_default="aguardando_pagamento")
    codigo_rastreio: Mapped[str | None] = mapped_column(String(13))
    transportadora_modalidade: Mapped[str | None] = mapped_column(String(30))
    motivo_excecao: Mapped[str | None] = mapped_column(String(160))
    postado_em: Mapped[datetime | None]
    entregue_em: Mapped[datetime | None]
    atualizado_por: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("app_user.id", ondelete="SET NULL")
    )
