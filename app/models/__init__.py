"""Modelos do banco. Importar este pacote registra todas as tabelas em `Base.metadata`."""

from app.models.agenda import AvailabilityRule, Booking, CalendarConnection, Resource
from app.models.app_session import AppDevice, AppSession
from app.models.base import Base
from app.models.catalog import Block, CalendarFeed, DataSnapshot, Property, Rate, SheetLink
from app.models.comercial import CheckoutOrder, ComercialInteressado, KitExpedicao
from app.models.compliance import (
    AuditLog,
    Consent,
    DecisionLedger,
    PrivacyNotice,
    WeeklyReport,
)
from app.models.conversation import (
    Contact,
    Conversation,
    ConversationMedia,
    Handoff,
    Intent,
    Message,
    SearchResult,
)
from app.models.demo import DemoLink, DemoVisitor
from app.models.ficha import PropertyPhoto
from app.models.kit_fisico import KitAdesivo, KitFisicoOrder
from app.models.proposal import Proposal
from app.models.sharing import ShareCounter
from app.models.sync import SyncRun, SyncSource
from app.models.tenant import (
    AppUser,
    Tenant,
    TenantChannel,
    TenantMember,
    TenantRoute,
    WhatsAppAccount,
)
from app.models.unidade import (
    AtribuicaoEvento,
    CostEvent,
    PartnerCuratedLink,
    QrTelemetryEvent,
    Unidade,
)

GLOBAL_TABLES = frozenset({"app_user", "tenant_route", "alembic_version"})
"""Tabelas sem `tenant_id`, de propósito (ver DECISIONS, D011). `tenant` usa `id`. O
`demo_link` deixou de ser global na D106: pertence a uma imobiliária, com FORCE RLS."""

__all__ = [
    "GLOBAL_TABLES",
    "AppDevice",
    "AppSession",
    "AppUser",
    "AtribuicaoEvento",
    "AuditLog",
    "AvailabilityRule",
    "Base",
    "Block",
    "Booking",
    "CalendarConnection",
    "CalendarFeed",
    "CheckoutOrder",
    "ComercialInteressado",
    "Consent",
    "Contact",
    "Conversation",
    "ConversationMedia",
    "CostEvent",
    "DataSnapshot",
    "DecisionLedger",
    "DemoLink",
    "DemoVisitor",
    "Handoff",
    "Intent",
    "KitAdesivo",
    "KitExpedicao",
    "KitFisicoOrder",
    "Message",
    "PartnerCuratedLink",
    "PrivacyNotice",
    "Property",
    "PropertyPhoto",
    "Proposal",
    "QrTelemetryEvent",
    "Rate",
    "Resource",
    "SearchResult",
    "ShareCounter",
    "SheetLink",
    "SyncRun",
    "SyncSource",
    "Tenant",
    "TenantChannel",
    "TenantMember",
    "TenantRoute",
    "Unidade",
    "WeeklyReport",
    "WhatsAppAccount",
]
