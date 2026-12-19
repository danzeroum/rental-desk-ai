"""Leitura dos fatos do Dossiê LGPD & Governança (D120) para `app/domain/lgpd_dossier.py`.

Roda dentro de uma `tenant_session` (RLS por `tenant_id`, papel da aplicação, sem BYPASSRLS) e
lê **só** os campos do quadro "Item do Dossiê → Fonte" (D120): nada de telefone, nome, e-mail,
texto de conversa, endereço ou CEP de imóvel, URL de feed ou segredo. A configuração entra
pelo nome do provedor e o host público do serviço, nunca pela chave.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping
from datetime import datetime
from typing import Any, Final
from urllib.parse import urlsplit

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import (
    LLMProvider,
    PushProvider,
    Settings,
    TranscriberProvider,
    WhatsAppProvider,
)
from app.domain import actor_mask
from app.domain import lgpd_dossier as dossier
from app.domain.institutional import profile_from
from app.models import (
    AppUser,
    AuditLog,
    DataSnapshot,
    DemoLink,
    PrivacyNotice,
    Property,
    Tenant,
    TenantChannel,
    TenantMember,
    TenantRoute,
    WhatsAppAccount,
)
from app.onboarding import SLUG_CHANNEL
from app.workers.test_drive import PURGE_EVERY_SECONDS

PROFILE_KEYS: Final = ("creci", "service_region", "office_address")
"""Só o que o dossiê mostra do perfil institucional (o telefone da imobiliária fica fora)."""
ACTOR_KEYS: Final = ("user_id", "approved_by", "by")
SYSTEM: Final = actor_mask.SISTEMA


def _host(url: str) -> str:
    return (urlsplit(url).hostname or "").lower() or dossier.NOT_DECLARED


def providers(settings: Settings, channels: dossier.ChannelFacts) -> tuple[dossier.Provider, ...]:
    """Subprocessadores efetivos da configuração: nome do provedor e host público, sem chave."""
    return tuple(
        item
        for item in (
            _llm(settings),
            _whatsapp(settings),
            _transcriber(settings),
            _telegram(settings, channels),
            _mail(settings),
            _push(settings),
            *_google(settings),
        )
        if item is not None
    )


def _llm(settings: Settings) -> dossier.Provider:
    model = f", modelo {settings.llm_model}" if settings.llm_model else ""
    names = {
        LLMProvider.ANTHROPIC: f"Anthropic (API){model}",
        LLMProvider.OPENAI_COMPATIBLE: f"API compatível em {_host(settings.llm_base_url)}{model}",
        LLMProvider.OLLAMA: f"Ollama em {_host(settings.llm_ollama_base_url)}{model}",
    }
    fake = settings.llm_provider is LLMProvider.FAKE
    return dossier.Provider(
        "Inteligência artificial", "entender o pedido e escrever frases curtas, sem decidir fatos",
        dossier.SIMULATED_PROVIDER if fake else names[settings.llm_provider], not fake,
        "LLM_PROVIDER",
    )  # fmt: skip


def _whatsapp(settings: Settings) -> dossier.Provider:
    fake = settings.whatsapp_provider is WhatsAppProvider.FAKE
    host = _host(settings.whatsapp_api_base_url)
    name = f"WhatsApp Cloud API (Meta, direta ou via parceiro oficial) em {host}"
    return dossier.Provider(
        "Mensageria WhatsApp", "receber e enviar as mensagens do atendimento",
        dossier.SIMULATED_PROVIDER if fake else name, not fake, "WHATSAPP_PROVIDER",
    )  # fmt: skip


def _transcriber(settings: Settings) -> dossier.Provider:
    fake = settings.transcriber_provider is TranscriberProvider.FAKE
    host, model = _host(settings.transcriber_api_url), settings.transcriber_model
    name = f"API de transcrição em {host}, modelo {model}"
    return dossier.Provider(
        "Transcrição de áudio", "converter áudio em texto; o áudio é apagado depois",
        dossier.SIMULATED_PROVIDER if fake else name, not fake, "TRANSCRIBER_PROVIDER",
    )  # fmt: skip


def _telegram(settings: Settings, channels: dossier.ChannelFacts) -> dossier.Provider | None:
    if not channels.telegram_enabled:
        return None
    return dossier.Provider(
        "Mensageria Telegram", "atendimento pelo bot da imobiliária",
        f"Telegram Bot API em {_host(settings.telegram_api_base_url)}", True,
        "TELEGRAM_PROVIDER",
    )  # fmt: skip


def _mail(settings: Settings) -> dossier.Provider:
    host = settings.smtp_host.strip()
    return dossier.Provider(
        "E-mail", "convites, recuperação de senha e relatórios à equipe (não ao cliente)",
        f"Servidor SMTP {host}" if host else dossier.NOT_CONFIGURED, bool(host), "SMTP_HOST",
    )  # fmt: skip


def _push(settings: Settings) -> dossier.Provider:
    on = settings.push_provider is PushProvider.FCM
    return dossier.Provider(
        "Notificação no app da equipe", "avisos de passagem ao corretor (sem texto do cliente)",
        "Firebase Cloud Messaging (Google)" if on else dossier.NOT_CONFIGURED, on,
        "PUSH_PROVIDER",
    )  # fmt: skip


def _google(settings: Settings) -> Iterable[dossier.Provider]:
    if settings.google_service_account_json is not None:
        yield dossier.Provider(
            "Planilha Google", "ler a planilha de disponibilidade compartilhada pela imobiliária",
            "Google Sheets API", True, "GOOGLE_SERVICE_ACCOUNT_JSON",
        )  # fmt: skip
    if settings.google_oauth_client_id:
        yield dossier.Provider(
            "Agenda Google", "agenda de visitas do corretor que conectar a conta dele",
            "Google Calendar API", True, "GOOGLE_OAUTH_CLIENT_ID",
        )  # fmt: skip


async def _tenant_facts(session: AsyncSession, tenant: Tenant) -> dossier.TenantFacts:
    slug = await session.scalar(
        # `tenant_route` é global e sem RLS (consultada antes de saber o tenant): filtro explícito.
        select(TenantRoute.external_id)
        .where(TenantRoute.tenant_id == tenant.id, TenantRoute.channel == SLUG_CHANNEL)
        .limit(1)
    )
    profile = profile_from(tenant.institutional_profile)
    return dossier.TenantFacts(
        name=tenant.name, status=tenant.status, paused=tenant.paused_at is not None,
        modalities=tuple(tenant.modalities or ()),
        profile={k: profile[k] for k in PROFILE_KEYS if k in profile},
        privacy_path=f"/privacidade/{slug}" if slug else None,
    )  # fmt: skip


async def actor_labels(
    session: AsyncSession, ids: set[uuid.UUID]
) -> dict[uuid.UUID, actor_mask.ActorLabel]:
    """Rótulo mascarado de cada pessoa (`actor_mask`, D121), sem nome nem e-mail."""
    if not ids:
        return {}
    roles = {
        row.user_id: actor_mask.mask_actor(str(row.role))
        for row in await session.execute(
            select(TenantMember.user_id, TenantMember.role).where(TenantMember.user_id.in_(ids))
        )
    }
    operators = await session.scalars(
        select(AppUser.id).where(AppUser.id.in_(ids), AppUser.is_operator)
    )
    roles.update(dict.fromkeys(operators, actor_mask.OPERADOR))
    return roles


async def _catalog(session: AsyncSession, tenant: Tenant) -> dossier.CatalogFacts | None:
    if tenant.active_snapshot_id is None:
        return None
    snapshot = await session.get(DataSnapshot, tenant.active_snapshot_id)
    if snapshot is None:  # pragma: no cover - FK de tenant.active_snapshot_id
        return None
    modality = func.unnest(Property.modalities).label("modality")
    per_modality = select(modality).where(Property.snapshot_id == snapshot.id).subquery()
    counts = {
        str(row.modality): int(row.n)
        for row in await session.execute(
            select(per_modality.c.modality, func.count().label("n")).group_by(
                per_modality.c.modality
            )
        )
    }
    total = await session.scalar(
        select(func.count()).select_from(Property).where(Property.snapshot_id == snapshot.id)
    )
    approver = snapshot.approved_by
    roles = await actor_labels(session, {approver} if approver else set())
    return dossier.CatalogFacts(
        version=snapshot.version, content_hash=snapshot.content_hash,
        approved_at=snapshot.approved_at, source=snapshot.source,
        approver_role=roles.get(approver, SYSTEM) if approver else SYSTEM,
        counts=counts, total=int(total or 0),
    )  # fmt: skip


async def _notice(session: AsyncSession) -> dossier.NoticeFacts | None:
    notice = await session.scalar(
        select(PrivacyNotice).order_by(PrivacyNotice.version.desc()).limit(1)
    )
    if notice is None:
        return None
    return dossier.NoticeFacts(
        notice.version, notice.content_hash, notice.published_at, notice.content
    )


async def _channels(session: AsyncSession) -> dossier.ChannelFacts:
    rows = {
        row.channel: bool(row.enabled)
        for row in await session.execute(select(TenantChannel.channel, TenantChannel.enabled))
    }
    has_number = bool(await session.scalar(select(func.count()).select_from(WhatsAppAccount)))
    return dossier.ChannelFacts(
        whatsapp_connected=has_number and rows.get("whatsapp", True),
        telegram_enabled=rows.get("telegram", False),
        webchat_enabled=rows.get("web", False),
    )


async def _retention(
    session: AsyncSession, settings: Settings, now: datetime
) -> dossier.RetentionFacts:
    def count(*where: Any) -> Any:
        return select(func.count()).select_from(DemoLink).where(*where)

    is_open = (DemoLink.purged_at.is_(None), DemoLink.revoked_at.is_(None))
    return dossier.RetentionFacts(
        retention_days=settings.retention_days,
        media_retention_days=settings.media_retention_days,
        test_drive_purge_minutes=max(int(PURGE_EVERY_SECONDS // 60), 1),
        test_drive_links=int(await session.scalar(count()) or 0),
        test_drive_open=int(await session.scalar(count(*is_open, DemoLink.expires_at > now)) or 0),
        test_drive_purged=int(await session.scalar(count(DemoLink.purged_at.is_not(None))) or 0),
        test_drive_summaries=int(
            await session.scalar(count(DemoLink.summary_snapshot.is_not(None))) or 0
        ),
        decision_ledger_enabled=settings.decision_ledger_enabled,
        decision_ledger_retention_days=settings.decision_ledger_retention_days,
    )  # fmt: skip


async def _subject(session: AsyncSession) -> dossier.SubjectFacts:
    async def stats(event_type: str) -> tuple[int, datetime | None]:
        row = (
            await session.execute(
                select(func.count(), func.max(AuditLog.created_at)).where(
                    AuditLog.event_type == event_type
                )
            )
        ).one()
        return int(row[0] or 0), row[1]

    erasures, last_erasure = await stats("subject_erased")
    runs, last_run = await stats("retention_applied")
    return dossier.SubjectFacts(erasures, last_erasure, runs, last_run)


def actor_id(payload: Mapping[str, Any]) -> uuid.UUID | None:
    for key in ACTOR_KEYS:
        try:
            return uuid.UUID(str(payload.get(key)))
        except ValueError:
            continue
    return None


async def _events(session: AsyncSession) -> tuple[dossier.RawEvent, ...]:
    """Últimos eventos da lista fechada (D120); o payload segue só para o resumo do domínio."""
    rows = list(
        await session.scalars(
            select(AuditLog)
            .where(AuditLog.event_type.in_(tuple(dossier.GOVERNANCE_EVENTS)))
            .order_by(AuditLog.seq.desc())
            .limit(dossier.MAX_EVENTS)
        )
    )
    actors = {actor_id(row.payload) for row in rows} - {None}
    roles = await actor_labels(session, {a for a in actors if a is not None})
    return tuple(_raw(row, roles) for row in rows)


def _raw(row: AuditLog, roles: Mapping[uuid.UUID, str]) -> dossier.RawEvent:
    actor = actor_id(row.payload)
    return dossier.RawEvent(
        event_type=row.event_type, created_at=row.created_at, payload=row.payload,
        snapshot_hash=row.snapshot_hash, actor_role=roles.get(actor, SYSTEM) if actor else SYSTEM,
    )  # fmt: skip


async def collect(
    session: AsyncSession, tenant_id: uuid.UUID, settings: Settings, now: datetime
) -> dossier.DossierFacts | None:
    """Fatos do dossiê de uma imobiliária, numa sessão já escopada a ela; `None` se não existe."""
    tenant = await session.get(Tenant, tenant_id)
    if tenant is None:
        return None
    channels = await _channels(session)
    return dossier.DossierFacts(
        tenant=await _tenant_facts(session, tenant),
        catalog=await _catalog(session, tenant),
        notice=await _notice(session),
        channels=channels,
        providers=providers(settings, channels),
        retention=await _retention(session, settings, now),
        subject=await _subject(session),
        events=await _events(session),
    )
