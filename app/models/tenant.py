"""Imobiliária (tenant), identidade de usuários e roteamento de canais."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Final

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    LargeBinary,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.domain.ficha_web import ModoFicha
from app.models.base import Base, CreatedAt, TenantScoped, Timestamped, UuidPk, check_in
from app.models.enums import DutyStatus, MemberRole, TenantStatus, Tone, values

MODALITIES_CHECK = (
    "cardinality(modalities) >= 1 AND "
    "modalities <@ ARRAY['temporada', 'locacao_anual', 'venda']::varchar[]"
)


class Tenant(Timestamped, Base):
    """Imobiliária. RLS: cada sessão só enxerga o próprio tenant (`id`)."""

    __tablename__ = "tenant"
    __table_args__ = (
        CheckConstraint(check_in("status", values(TenantStatus)), name="status"),
        CheckConstraint(check_in("tone", values(Tone)), name="tone"),
        CheckConstraint("slug ~ '^[a-z0-9]([a-z0-9-]*[a-z0-9])?$'", name="slug_format"),
        CheckConstraint(MODALITIES_CHECK, name="modalities"),
        CheckConstraint(
            "jsonb_typeof(institutional_profile) = 'object'", name="institutional_profile_object"
        ),
        CheckConstraint(
            "status_before_suspension IS NULL OR status_before_suspension IN "
            "('onboarding', 'shadow', 'active')",
            name="status_before_suspension",
        ),
        CheckConstraint(
            "human_takeover_minutes IN (30, 60, 120, 240, 1440)", name="human_takeover_minutes"
        ),
        CheckConstraint("tenant_mode IN ('imobiliaria', 'comercial_saas')", name="tenant_mode"),
        CheckConstraint(
            "plano_tier IS NULL OR plano_tier IN ('basico', 'carro_chefe', 'escala')",
            name="plano_tier",
        ),
        CheckConstraint(
            "cost_cap_monthly_brl IS NULL OR cost_cap_monthly_brl > 0", name="cost_cap_positivo"
        ),
        CheckConstraint(check_in("ficha_web", values(ModoFicha)), name="ficha_web"),
    )

    id: Mapped[UuidPk]
    name: Mapped[str] = mapped_column(String(120))
    slug: Mapped[str] = mapped_column(String(60), unique=True)
    status: Mapped[str] = mapped_column(String(20), server_default=TenantStatus.ONBOARDING.value)
    status_before_suspension: Mapped[str | None] = mapped_column(String(20))
    """D084: situação em que estava ao ser suspensa (a reativação parte dela)."""
    suspended_at: Mapped[datetime | None]
    archived_at: Mapped[datetime | None]
    """D097: quando foi arquivada (a imobiliária só é arquivada depois de suspensa)."""
    paused_at: Mapped[datetime | None]
    """RF19: botão "pausar assistente"; efeito imediato quando preenchido."""
    is_demo: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    plano_tier: Mapped[str | None] = mapped_column(String(12))
    """D131: plano contratado (basico | carro_chefe | escala), gravado só pela operação
    (`ativar-plano`, papel de operações); define a cota do Kit Físico."""
    cost_cap_monthly_brl: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    """D135: teto mensal de custo do LLM em BRL (`definir-teto-custo`, papel de operações).
    Atingido, só o LLM pausa; a Tela-Ponte segue no ar. Nulo = sem teto."""
    ficha_web: Mapped[str] = mapped_column(String(14), server_default="off")
    """D137: modo da Ficha Web (`off`, `galeria`, `galeria_chat`). Só a operação grava
    (`definir-ficha-web`, papel de operações); a aplicação não tem GRANT na coluna."""
    assistant_name: Mapped[str] = mapped_column(String(60), server_default="Assistente virtual")
    tone: Mapped[str] = mapped_column(String(20), server_default=Tone.FORMAL.value)
    contact_phone: Mapped[str | None] = mapped_column(String(20))
    broker_hours: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'"))
    """RF24: horário dos corretores, por dia da semana."""
    active_snapshot_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("data_snapshot.id", ondelete="RESTRICT", use_alter=True),
    )
    availability_updated_at: Mapped[datetime | None]
    """RF13: última confirmação das datas (lembrete, painel, iCal). Mais de 24 h = vencido."""
    modalities: Mapped[list[str]] = mapped_column(
        ARRAY(String(20)), server_default=text("'{temporada}'")
    )
    """Modalidades atendidas (D052): temporada, locacao_anual, venda. Padrão: só temporada."""
    institutional_profile: Mapped[dict[str, Any]] = mapped_column(
        JSONB, server_default=text("'{}'")
    )
    """Endereço, horário, telefone, CRECI e região (D058); responde perguntas institucionais."""
    menu_config: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'"))
    human_takeover_minutes: Mapped[int] = mapped_column(server_default=text("1440"))
    """D087: silêncio do assistente na conversa depois de resposta pelo app (eco)."""
    tenant_mode: Mapped[str] = mapped_column(String(20), server_default="imobiliaria")
    """D130: `comercial_saas` só no Tenant Zero (atendimento comercial do próprio produto), por
    configuração explícita do operador (`set-commercial-mode`). Todo o resto: `imobiliaria`."""
    responsavel_nome: Mapped[str | None] = mapped_column(String(80))
    """D130: nome do responsável humano citado nos textos comerciais (nunca fixo no código)."""
    agenda_config: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'"))
    """D085: duração da visita, passo, folga, antecedência, horizonte e validade do
    pré-agendamento (`agenda.Settings.from_json`); vazio = padrões."""
    """Cardápio numérico configurado pela imobiliária (D064); vazio = padrão do domínio."""


class TenantRoute(Base):
    """Endereço externo → tenant, consultado antes de saber o tenant (ex.: webhook).

    Tabela global sem RLS e sem segredos: só o identificador público do canal.
    """

    __tablename__ = "tenant_route"
    __table_args__ = (
        UniqueConstraint("channel", "external_id"),
        CheckConstraint(
            check_in("channel", ("whatsapp", "slug", "telegram", "web", "ical", "placement")),
            name="channel",
        ),
    )

    id: Mapped[UuidPk]
    channel: Mapped[str] = mapped_column(String(20))
    external_id: Mapped[str] = mapped_column(String(64))
    """WhatsApp: `phone_number_id` da Cloud API. Telegram: id do `tenant_channel` (D061). Web:
    chave pública do canal (`wc_…`, D082)."""
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenant.id", ondelete="CASCADE"), index=True
    )
    created_at: Mapped[CreatedAt]


class WhatsAppAccount(TenantScoped, Timestamped, Base):
    """Número da imobiliária na Cloud API (via parceiro). Token cifrado pela aplicação."""

    __tablename__ = "whatsapp_account"
    __table_args__ = (UniqueConstraint("tenant_id", "phone_number_id"),)

    id: Mapped[UuidPk]
    phone_number_id: Mapped[str] = mapped_column(String(64))
    display_phone: Mapped[str] = mapped_column(String(20))
    waba_id: Mapped[str | None] = mapped_column(String(64))
    access_token_enc: Mapped[bytes | None] = mapped_column(LargeBinary)
    quality_rating: Mapped[str | None] = mapped_column(String(20))
    is_test_number: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))


CHANNELS: Final = ("whatsapp", "telegram", "web")


class TenantChannel(TenantScoped, Timestamped, Base):
    """Canal de atendimento de uma imobiliária (D061): liga/desliga e credenciais cifradas.

    WhatsApp sem linha aqui segue ativo (compatível com o que já existia); Telegram precisa da
    linha com o token do bot. O webhook do Telegram chega por `tenant_route` (canal `telegram`,
    `external_id` = id desta linha) e o segredo do cabeçalho é conferido aqui, sob RLS.
    """

    __tablename__ = "tenant_channel"
    __table_args__ = (
        UniqueConstraint("tenant_id", "channel"),
        CheckConstraint(check_in("channel", CHANNELS), name="channel"),
        CheckConstraint("jsonb_typeof(config_json) = 'object'", name="config_object"),
        Index(
            "uq_tenant_channel_account",
            "channel",
            "external_account_id",
            unique=True,
            postgresql_where=text("external_account_id IS NOT NULL"),
        ),
    )

    id: Mapped[UuidPk]
    channel: Mapped[str] = mapped_column(String(20))
    enabled: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    external_account_id: Mapped[str | None] = mapped_column(String(64))
    """Telegram: id numérico do bot (`getMe`); um bot atende uma imobiliária só."""
    bot_username: Mapped[str | None] = mapped_column(String(64))
    credentials_enc: Mapped[bytes | None] = mapped_column(LargeBinary)
    """Token do bot, cifrado pela aplicação; nunca volta à tela nem aos logs."""
    webhook_secret_enc: Mapped[bytes | None] = mapped_column(LargeBinary)
    """Segredo do cabeçalho `X-Telegram-Bot-Api-Secret-Token`, cifrado."""
    webhook_registered_at: Mapped[datetime | None]
    config_json: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'"))
    """Ex.: `allowed_chat_ids` (piloto: só estes chats recebem resposta)."""
    last_inbound_at: Mapped[datetime | None]
    last_outbound_at: Mapped[datetime | None]


class AppUser(Timestamped, Base):
    """Conta do painel (identidade global). O vínculo com imobiliárias fica em `tenant_member`.

    Login: e-mail + senha + TOTP obrigatório para todos (SPEC, seção 5).
    """

    __tablename__ = "app_user"
    __table_args__ = (CheckConstraint("email = lower(email)", name="email_lowercase"),)

    id: Mapped[UuidPk]
    email: Mapped[str] = mapped_column(String(254), unique=True)
    display_name: Mapped[str] = mapped_column(String(120))
    password_hash: Mapped[str | None] = mapped_column(Text)
    totp_secret_enc: Mapped[bytes | None] = mapped_column(LargeBinary)
    is_operator: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    failed_logins: Mapped[int] = mapped_column(server_default=text("0"))
    locked_until: Mapped[datetime | None]
    last_login_at: Mapped[datetime | None]


class TenantMember(TenantScoped, Timestamped, Base):
    """Papel de um usuário numa imobiliária (gestor ou corretor)."""

    __tablename__ = "tenant_member"
    __table_args__ = (
        UniqueConstraint("tenant_id", "user_id"),
        CheckConstraint(check_in("role", values(MemberRole)), name="role"),
        CheckConstraint(check_in("duty_status", values(DutyStatus)), name="duty_status"),
    )

    id: Mapped[UuidPk]
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("app_user.id", ondelete="CASCADE"), index=True
    )
    role: Mapped[str] = mapped_column(String(20))
    whatsapp_phone: Mapped[str | None] = mapped_column(String(20))
    """Corretor: WhatsApp pessoal para avisos de passagem (só com consentimento)."""
    duty_hours: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    """RF29: escala de plantão do corretor (formato do horário da imobiliária); vazio = segue
    o horário da imobiliária."""
    duty_status: Mapped[str] = mapped_column(
        String(10), server_default=DutyStatus.ONLINE.value, nullable=False
    )
    """D098: plantão no app. `pausa` tira a pessoa só dos avisos de passagem nova."""
    weekly_email_off_at: Mapped[datetime | None]
    """Gestor desligou o relatório semanal por e-mail em "Meus avisos" (sai sem pedir aceite)."""
