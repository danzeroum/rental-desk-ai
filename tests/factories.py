"""Criação de dados de teste: um tenant com pelo menos uma linha em cada tabela."""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any, Final

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.rls import global_session, tenant_session
from app.models import (
    AppDevice,
    AppSession,
    AppUser,
    AtribuicaoEvento,
    AuditLog,
    AvailabilityRule,
    Block,
    Booking,
    CalendarConnection,
    CalendarFeed,
    CheckoutOrder,
    ComercialInteressado,
    Consent,
    Contact,
    Conversation,
    ConversationMedia,
    CostEvent,
    DataSnapshot,
    DecisionLedger,
    DemoLink,
    DemoVisitor,
    Handoff,
    Intent,
    KitAdesivo,
    KitExpedicao,
    KitFisicoOrder,
    Message,
    PartnerCuratedLink,
    PrivacyNotice,
    Property,
    PropertyPhoto,
    Proposal,
    QrTelemetryEvent,
    Rate,
    Resource,
    SearchResult,
    ShareCounter,
    SheetLink,
    SyncRun,
    SyncSource,
    Tenant,
    TenantChannel,
    TenantMember,
    TenantRoute,
    Unidade,
    WeeklyReport,
    WhatsAppAccount,
)
from app.models.enums import (
    BlockSource,
    ConsentPurpose,
    Direction,
    MemberRole,
    MessageKind,
    SnapshotSource,
    SnapshotStatus,
    TenantStatus,
)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


async def create_tenant(
    ops: async_sessionmaker[AsyncSession],
    name: str = "Imobiliária",
    status: TenantStatus = TenantStatus.ACTIVE,
) -> uuid.UUID:
    """Cria a imobiliária com o papel do operador (o app não insere tenants)."""
    tenant_id = uuid.uuid4()
    async with ops() as session, session.begin():
        session.add(Tenant(id=tenant_id, name=name, slug=tenant_slug(tenant_id), status=status))
    return tenant_id


_LETTERS: Final = str.maketrans("0123456789", "ghijklmnop")


def tenant_slug(tenant_id: uuid.UUID) -> str:
    """Slug de teste só com letras: o link do aviso de privacidade (`/privacidade/<slug>`) vai
    na 1ª resposta, e um trecho do uuid com 8+ dígitos seguidos casava a regra de telefone dos
    cenários (falha intermitente do A13 no CI)."""
    return f"t-{tenant_id.hex[:12].translate(_LETTERS)}"


async def create_user(
    app: async_sessionmaker[AsyncSession], *, operator: bool = False
) -> uuid.UUID:
    user_id = uuid.uuid4()
    async with global_session(app) as session:
        session.add(
            AppUser(
                id=user_id,
                email=f"u-{user_id.hex[:12]}@exemplo.com",
                display_name="Pessoa de Teste",
                is_operator=operator,
            )
        )
    return user_id


async def seed_tenant_data(
    app: async_sessionmaker[AsyncSession], tenant_id: uuid.UUID, user_id: uuid.UUID
) -> dict[str, Any]:
    """Uma linha (ou mais) em cada tabela de negócio, usando o papel da aplicação."""
    ids: dict[str, Any] = {}
    now = datetime.now(UTC)
    async with tenant_session(app, tenant_id, user_id=user_id) as s:
        snapshot = DataSnapshot(
            tenant_id=tenant_id,
            version=1,
            source=SnapshotSource.UPLOAD,
            status=SnapshotStatus.APPROVED,
            content_hash=_sha(str(tenant_id)),
            approved_at=now,
            approved_by=user_id,
        )
        notice = PrivacyNotice(
            tenant_id=tenant_id, version=1, content="Aviso", content_hash=_sha("Aviso")
        )
        contact = Contact(tenant_id=tenant_id, phone_e164=f"+55119{uuid.uuid4().int % 10**8:08d}")
        s.add_all([snapshot, notice, contact])
        await s.flush()
        conversation = Conversation(
            tenant_id=tenant_id, contact_id=contact.id, privacy_notice_id=notice.id
        )
        s.add(conversation)
        await s.flush()
        s.add_all(
            [
                TenantMember(tenant_id=tenant_id, user_id=user_id, role=MemberRole.GESTOR),
                TenantRoute(channel="whatsapp", external_id=uuid.uuid4().hex, tenant_id=tenant_id),
                WhatsAppAccount(
                    tenant_id=tenant_id, phone_number_id=uuid.uuid4().hex, display_phone="+5511"
                ),
                TenantChannel(tenant_id=tenant_id, channel="telegram", enabled=False),
                Property(
                    tenant_id=tenant_id,
                    snapshot_id=snapshot.id,
                    code="CASA01",
                    title="Casa de teste",
                    max_guests=10,
                    has_pool=True,
                ),
                Rate(
                    tenant_id=tenant_id,
                    snapshot_id=snapshot.id,
                    property_code="CASA01",
                    start_date=date(2026, 12, 1),
                    end_date=date(2027, 3, 1),
                    daily_cents=150_000,
                ),
                Block(
                    tenant_id=tenant_id,
                    property_code="CASA01",
                    start_date=date(2026, 12, 28),
                    end_date=date(2027, 1, 2),
                    source=BlockSource.PANEL,
                ),
                Message(
                    tenant_id=tenant_id,
                    conversation_id=conversation.id,
                    direction=Direction.INBOUND,
                    kind=MessageKind.TEXT,
                    external_id=f"wamid.{uuid.uuid4().hex}",
                    body="Casa para 12 no Réveillon",
                ),
                image := Message(
                    tenant_id=tenant_id,
                    conversation_id=conversation.id,
                    direction=Direction.OUTBOUND,
                    kind=MessageKind.IMAGE,
                    external_id=f"wamid.{uuid.uuid4().hex}",
                    body="",
                ),
                Intent(
                    tenant_id=tenant_id,
                    conversation_id=conversation.id,
                    schema_version=1,
                    payload={"intent": "search"},
                ),
                SearchResult(
                    tenant_id=tenant_id,
                    conversation_id=conversation.id,
                    snapshot_id=snapshot.id,
                    query={"guests": 12},
                    results=[],
                ),
                Handoff(
                    tenant_id=tenant_id,
                    conversation_id=conversation.id,
                    reason="choose",
                    summary={"pedido": "teste"},
                ),
                Consent(
                    tenant_id=tenant_id,
                    user_id=user_id,
                    phone_e164="+5511999999999",
                    purpose=ConsentPurpose.WEEKLY_REPORT,
                    granted_at=now,
                    evidence="aceite no painel",
                ),
                CalendarFeed(
                    tenant_id=tenant_id,
                    property_code="CASA01",
                    label="Airbnb",
                    url_enc=b"cifrado-de-teste",
                    url_hint="airbnb.com/…/ical",
                ),
                SheetLink(tenant_id=tenant_id, sheet_id="planilha-de-teste"),
                WeeklyReport(
                    tenant_id=tenant_id,
                    period_start=date(2026, 11, 16),
                    period_end=date(2026, 11, 23),
                    metrics={"contatos": 1},
                ),
                AuditLog(
                    tenant_id=tenant_id,
                    conversation_id=conversation.id,
                    event_type="response_sent",
                    snapshot_hash=snapshot.content_hash,
                    payload={"texto": "ok"},
                ),
            ]
        )
        await s.flush()
        ids.update(snapshot_id=snapshot.id, conversation_id=conversation.id, contact_id=contact.id)
        # Agenda de visitas (D085): corretor, bloqueio e um pré-agendamento.
        resource = Resource(tenant_id=tenant_id, name="Corretor de teste")
        s.add(resource)
        await s.flush()
        s.add_all([
            AvailabilityRule(tenant_id=tenant_id, kind="block", resource_id=resource.id,
                             starts_at=now, ends_at=now + timedelta(hours=1), note="folga"),
            Booking(tenant_id=tenant_id, resource_id=resource.id, property_code="CASA01",
                    conversation_id=conversation.id, starts_at=now + timedelta(days=1),
                    ends_at=now + timedelta(days=1, hours=1), status="hold",
                    hold_expires_at=now + timedelta(hours=2)),
            # App móvel (D098): sessão e aparelho.
            AppSession(tenant_id=tenant_id, user_id=user_id, family_id=uuid.uuid4(),
                       secret_hash=uuid.uuid4().hex * 2, expires_at=now + timedelta(days=30)),
            AppDevice(tenant_id=tenant_id, user_id=user_id, platform="android",
                      token_hash=uuid.uuid4().hex * 2, token_cipher=b"cifrado"),
            # Google Agenda do corretor (D089): tokens cifrados de mentira.
            CalendarConnection(tenant_id=tenant_id, resource_id=resource.id,
                               access_token_enc=b"x", token_expires_at=now, scopes="s"),
            # Imagem no chat (D101): só o registro (o arquivo não importa ao isolamento).
            ConversationMedia(tenant_id=tenant_id, conversation_id=conversation.id,
                              message_id=image.id, storage_key=f"{tenant_id}/{uuid.uuid4()}.jpg",
                              mime_type="image/jpeg", size_bytes=10, sha256="0" * 64,
                              expires_at=now + timedelta(days=90)),
        ])  # fmt: skip
        # Test-drive por link (D106): um link e um visitante por imobiliária.
        link = DemoLink(
            tenant_id=tenant_id,
            token_hash=uuid.uuid4().hex * 2,
            label="teste",
            mode="cliente",
            expires_at=now + timedelta(hours=4),
            max_messages=200,
        )
        s.add(link)
        await s.flush()
        s.add(DemoVisitor(tenant_id=tenant_id, link_id=link.id, cookie_hash=uuid.uuid4().hex * 2,
                          phone_e164=f"+{uuid.uuid4().int % 10**13:013d}"))  # fmt: skip
        # Livro de decisões (D123): só categorias e números, nada de pessoa.
        s.add(DecisionLedger(tenant_id=tenant_id, correlation_id=uuid.uuid4().hex,
                             validator_outcome="approved", property_codes=["CASA01"]))  # fmt: skip
        # Divulgação (D129): contador anônimo da Tela-Ponte.
        s.add(ShareCounter(tenant_id=tenant_id, day=now.date(), property_ref="CASA01",
                           source="placa", visitor_bucket="visitante_humano", event_type="view",
                           count=1))  # fmt: skip
        # Fila de propostas (D129): intenção não vinculante, trecho já mascarado.
        s.add(Proposal(tenant_id=tenant_id, conversation_id=conversation.id,
                       property_ref="CASA01", kind="valor", amount_cents=150_000,
                       conditions=["a_vista"], excerpt="Ofereço 1.500 à vista",
                       in_business_hours=True, template_version="proposta-v1"))  # fmt: skip
        # Tenant Zero (D130): ficha do interessado, cobrança de assinatura e envelope do kit.
        s.add(ComercialInteressado(tenant_id=tenant_id, conversation_id=conversation.id,
                                   origem="landing", triagem_perguntas=[]))  # fmt: skip
        s.add(CheckoutOrder(tenant_id=tenant_id, conversation_id=conversation.id,
                            plano_tier="escala", valor_centavos=100, status="pendente",
                            chave_idempotencia=uuid.uuid4().hex))  # fmt: skip
        # Kit Físico (D131): pedido do lote, adesivo pareado e o envelope ligado a ele.
        kit = KitFisicoOrder(
            tenant_id=tenant_id,
            origem="plano",
            plano_tier="escala",
            cota_total=10,
            prefixo=uuid.uuid4().hex[:6].upper(),
            refs_json=[],
        )
        s.add(kit)
        await s.flush()
        s.add(KitAdesivo(tenant_id=tenant_id, kit_order_id=kit.id,
                         codigo=f"{kit.prefixo}-001", property_ref="CASA01"))  # fmt: skip
        s.add(KitExpedicao(tenant_id=tenant_id, status="aguardando_pagamento",
                           kit_order_id=kit.id))  # fmt: skip
        # QR do quarto (D135): unidade, parceiro curado, telemetria anônima e custo do LLM.
        unidade = Unidade(tenant_id=tenant_id, nome_interno="Suíte 1",
                          token=uuid.uuid4().hex[:22], regras_json=[])  # fmt: skip
        s.add(unidade)
        s.add(PartnerCuratedLink(tenant_id=tenant_id, nome="Passeio de teste", tags=[],
                                 faixa_min_cents=0, faixa_max_cents=100, numero=1,
                                 whatsapp="48999990000"))  # fmt: skip
        await s.flush()
        s.add(QrTelemetryEvent(tenant_id=tenant_id, funil="utility", evento="qr_scan_opened",
                               unidade_id=unidade.id, idempotency_key=uuid.uuid4().hex,
                               trace_id=uuid.uuid4().hex,
                               rule_version="telemetria-qr-v1"))  # fmt: skip
        s.add(CostEvent(tenant_id=tenant_id, provider="fake", model="m", tokens_in=1,
                        tokens_out=1, idempotency_key=uuid.uuid4().hex,
                        trace_id=uuid.uuid4().hex, rule_version="custo-llm-v1"))  # fmt: skip
        # Ponte com o turismo (D136): livro de idempotência do webhook, Zero-PII.
        s.add(AtribuicaoEvento(tenant_id=tenant_id, occurred_at=datetime.now(UTC),
                               event_id=uuid.uuid4().hex, event_type="partner_claimed",
                               unidade_id=unidade.id, trace_id=uuid.uuid4().hex,
                               rule_version="atribuicao-turismo-v1"))  # fmt: skip
        # Ficha Web (D137): foto do imóvel, isolada por FORCE RLS.
        s.add(PropertyPhoto(tenant_id=tenant_id, property_code="CASA-01", position=1,
                            webp_hash="0" * 16, jpg_hash="1" * 16, og_hash="2" * 16,
                            width=1600, height=1067))  # fmt: skip
        # Conector VRSync (D143): a fonte configurada e um ciclo registrado.
        s.add(
            SyncSource(
                tenant_id=tenant_id,
                connector_id="vrsync-principal",
                sync_domain="catalog",
                source_kind="xml_feed",
                feed_url="https://feed.exemplo.com/feed.xml",
            )
        )
        s.add(SyncRun(
            tenant_id=tenant_id, connector_id="vrsync-principal",
            sync_domain="catalog", source_kind="xml_feed", status="ok",
            started_at=now, finished_at=now,
        ))  # fmt: skip
        ids.update(resource_id=resource.id)
    return ids
