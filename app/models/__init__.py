"""Modelos do banco. Importar este pacote registra todas as tabelas em `Base.metadata`."""

from app.models.agenda import AvailabilityRule, Booking, CalendarConnection, Resource
from app.models.app_session import AppDevice, AppSession
from app.models.base import Base
from app.models.catalog import Block, CalendarFeed, DataSnapshot, Property, Rate, SheetLink
from app.models.compliance import AuditLog, Consent, PrivacyNotice, WeeklyReport
from app.models.conversation import (
    Contact,
    Conversation,
    ConversationMedia,
    Handoff,
    Intent,
    Message,
    SearchResult,
)
from app.models.demo import DemoLink
from app.models.tenant import (
    AppUser,
    Tenant,
    TenantChannel,
    TenantMember,
    TenantRoute,
    WhatsAppAccount,
)

GLOBAL_TABLES = frozenset({"app_user", "tenant_route", "demo_link", "alembic_version"})
"""Tabelas sem `tenant_id`, de propósito (ver DECISIONS, D011 e D045). `tenant` usa `id`."""

__all__ = [
    "GLOBAL_TABLES",
    "AppDevice",
    "AppSession",
    "AppUser",
    "AuditLog",
    "AvailabilityRule",
    "Base",
    "Block",
    "Booking",
    "CalendarConnection",
    "CalendarFeed",
    "Consent",
    "Contact",
    "Conversation",
    "ConversationMedia",
    "DataSnapshot",
    "DemoLink",
    "Handoff",
    "Intent",
    "Message",
    "PrivacyNotice",
    "Property",
    "Rate",
    "Resource",
    "SearchResult",
    "SheetLink",
    "Tenant",
    "TenantChannel",
    "TenantMember",
    "TenantRoute",
    "WeeklyReport",
    "WhatsAppAccount",
]
