"""Imobiliária pronta para test-drive em um comando (`provision-demo`, D119).

Duas etapas, nesta ordem:

1. **Plano** (sem gravar nada): perfil institucional, catálogo (`.xlsx`, `.xml` VRSync ou link
   de feed) pela rota única de importação (`prepare_import` / `prepare_feed_import`, D118),
   modalidades derivadas do catálogo válido, configuração do link pelo parser oficial do
   test-drive e conferências de banco (operador ativo, e-mail do gestor livre). O `--dry-run`
   para aqui, com o mesmo plano e o mesmo `catalog_hash` da execução real.
2. **Execução**: tudo numa única transação, com o papel da aplicação e o operador identificado
   (a política `tenant_operator_insert` aceita a imobiliária nova; o resto entra sob o RLS dela):
   imobiliária, gestor, perfil, `save_draft`, `approve_snapshot`, link do test-drive e as trilhas.
   O token do convite (Redis) é gerado antes do commit; qualquer falha desfaz tudo.

O link do feed nunca é gravado, impresso nem posto em mensagem de erro (pode levar token): só
`source_type` e o SHA-256 do conteúdo.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Final

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.adapters.feed_fetch import FeedFetcher, FeedFetchError, looks_like_xml
from app.adapters.link_checker import FakeLinkChecker
from app.core.audit import append_audit
from app.core.config import TIMEZONE
from app.core.rls import global_session, tenant_session
from app.core.security import new_token
from app.domain import test_drive as td
from app.domain.hours import BusinessHours, InvalidHoursError
from app.domain.institutional import MAX_FIELD, InstitutionalProfile
from app.domain.modality import ORDER, InvalidModalityError, Modality, labels, parse_list
from app.importer.model import ImportReport
from app.importer.service import approve_snapshot, prepare_import, save_draft
from app.importer.vrsync import VRSyncError
from app.importer.vrsync_service import prepare_feed_import
from app.importer.workbook import MAX_FILE_BYTES
from app.models import AppUser, Tenant
from app.models.enums import TenantStatus
from app.onboarding import (
    OnboardingError,
    add_tenant_setup,
    check_new_tenant,
    free_slug,
    gestor_user,
    slugify,
)
from app.workers.test_drive import TestDriveError, audit_link_created, insert_link

ZIP_MAGIC: Final = b"PK\x03\x04"
SOURCE_XLSX: Final = "xlsx"
SOURCE_VRSYNC_FILE: Final = "vrsync_file"
SOURCE_VRSYNC_URL: Final = "vrsync_url"
DAYS_TO_VALIDITY: Final = {3: "3d", 7: "7d"}
"""Validades do test-drive em dias (`td.VALIDITIES`); a de 4 horas fica só no painel."""
PROFILE_FIELDS: Final = {
    "creci": "creci",
    "endereco": "office_address",
    "horario_atendimento": "business_hours",
    "telefone": "contact_phone",
    "regiao_atendida": "service_region",
}
"""Chave do JSON de perfil → campo do perfil institucional (D058)."""
PROFILE_KEYS: Final = frozenset({*PROFILE_FIELDS, "razao_social", "email", "horarios_semana"})
MAX_PROFILE_BYTES: Final = 64 * 1024
ISSUES_SHOWN: Final = 5

Clock = Callable[[], datetime]


class ProvisionError(Exception):
    """Mensagem pronta para o terminal (nunca com o link do feed)."""


# --- Perfil -------------------------------------------------------------------------------


@dataclass(frozen=True)
class Profile:
    name: str | None
    institutional: dict[str, str]
    broker_hours: dict[str, list[list[str]]] | None
    not_stored: tuple[str, ...]
    """Chaves aceitas que o produto não tem onde guardar (ex.: `email`): ficam de fora."""


def load_profile(path: Path | None) -> Profile:
    """JSON de perfil → campos do produto. Ausente fica vazio; chave desconhecida, texto acima
    do limite ou horário inválido falham (nada é inventado nem cortado)."""
    if path is None:
        return Profile(None, {}, None, ())
    raw = _read_profile(path)
    unknown = sorted(set(raw) - PROFILE_KEYS)
    if unknown:
        raise ProvisionError(f"perfil com chave desconhecida: {', '.join(unknown)}")
    texts = {PROFILE_FIELDS[k]: raw[k] for k in PROFILE_FIELDS if raw.get(k) is not None}
    if not all(isinstance(v, str) for v in texts.values()):
        raise ProvisionError("os campos de texto do perfil precisam ser texto")
    try:
        institutional = InstitutionalProfile.model_validate(texts).stored()
    except ValidationError:
        raise ProvisionError(f"cada campo do perfil aceita até {MAX_FIELD} caracteres") from None
    name = raw.get("razao_social")
    if name is not None and not isinstance(name, str):
        raise ProvisionError("razao_social precisa ser texto")
    hours = _broker_hours(raw.get("horarios_semana"))
    not_stored = ("email",) if raw.get("email") else ()
    return Profile((name or "").strip() or None, institutional, hours, not_stored)


def _read_profile(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise ProvisionError(f"perfil não encontrado: {path.name}")
    if path.stat().st_size > MAX_PROFILE_BYTES:
        raise ProvisionError("perfil grande demais (máximo 64 KB)")
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ProvisionError("o perfil não é um JSON válido em UTF-8") from None
    if not isinstance(raw, dict):
        raise ProvisionError("o perfil precisa ser um objeto JSON")
    return raw


def _broker_hours(raw: Any) -> dict[str, list[list[str]]] | None:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ProvisionError('horarios_semana precisa ser {"0": [["09:00", "18:00"]], ...}')
    try:
        return BusinessHours.from_json(raw).to_json()
    except InvalidHoursError as exc:
        raise ProvisionError(f"horarios_semana: {exc}") from None


# --- Catálogo -------------------------------------------------------------------------------


@dataclass(frozen=True)
class CatalogSource:
    kind: str
    path: Path | None = None
    url: str | None = field(default=None, repr=False)
    """Só para buscar; nunca sai deste objeto (sem `repr`)."""


def detect_catalog(raw: str) -> CatalogSource:
    """Link http(s) → feed VRSync; outro esquema → erro. Caminho local → extensão **e**
    conteúdo precisam concordar (assinatura ZIP para `.xlsx`, começo de XML para `.xml`)."""
    text = raw.strip()
    lowered = text.lower()
    if lowered.startswith(("http://", "https://")):
        return CatalogSource(SOURCE_VRSYNC_URL, url=text)
    if "://" in text:
        raise ProvisionError("catálogo por link só com http:// ou https:// (feed VRSync)")
    path = Path(text)
    if not path.is_file():
        raise ProvisionError(f"catálogo não encontrado: {path.name}")
    suffix = path.suffix.lower()
    if suffix not in {".xlsx", ".xml"}:
        raise ProvisionError(
            f"formato não suportado ({suffix or 'sem extensão'}): use .xlsx ou .xml"
        )
    with path.open("rb") as handle:
        head = handle.read(512)
    looks = SOURCE_XLSX if head.startswith(ZIP_MAGIC) else "xml" if looks_like_xml(head) else None
    expected = SOURCE_XLSX if suffix == ".xlsx" else "xml"
    if looks != expected:
        found = {"xml": "XML", SOURCE_XLSX: "planilha .xlsx"}.get(looks or "", "outro formato")
        raise ProvisionError(f"{path.name}: a extensão diz {suffix} mas o conteúdo é {found}")
    return CatalogSource(SOURCE_XLSX if suffix == ".xlsx" else SOURCE_VRSYNC_FILE, path=path)


@dataclass(frozen=True)
class Catalog:
    report: ImportReport
    source_type: str
    source_sha256: str
    file_name: str
    excluded: dict[str, int]
    """Só no feed VRSync: imóveis de fora, por motivo (D118)."""

    @property
    def catalog_hash(self) -> str:
        return self.report.data.catalog_hash()

    @property
    def by_modality(self) -> dict[str, int]:
        props = self.report.data.properties
        return {m.value: sum(m in p.modalities for p in props) for m in ORDER}

    @property
    def available(self) -> tuple[Modality, ...]:
        return tuple(m for m in ORDER if self.by_modality[m.value])


@dataclass(frozen=True)
class Limits:
    max_properties: int
    max_feed_bytes: int


async def load_catalog(
    source: CatalogSource, *, today: Any, limits: Limits, fetcher: FeedFetcher
) -> Catalog:
    """Rota única de importação (sem conferir links de fotos, como `importer check`)."""
    content = await _content(source, limits, fetcher)
    checker = FakeLinkChecker()
    sha = hashlib.sha256(content).hexdigest()
    if source.kind == SOURCE_XLSX:
        report = await prepare_import(
            content, today=today, link_checker=checker, max_properties=limits.max_properties
        )
        name = source.path.name if source.path else "planilha.xlsx"
        return _checked(Catalog(report, SOURCE_XLSX, sha, name[:255], {}))
    try:
        feed = await prepare_feed_import(
            content, today=today, link_checker=checker,
            max_properties=limits.max_properties, max_bytes=limits.max_feed_bytes,
        )  # fmt: skip
    except VRSyncError as exc:
        raise ProvisionError(f"feed XML: {exc}") from None
    if not feed.report.reconciles:  # pragma: no cover - garantido pelo conversor
        raise ProvisionError("feed XML: as contas não fecham (lidos ≠ válidos + excluídos)")
    name = source.path.name if source.path else "feed-vrsync.xml"
    excluded = {reason: len(codes) for reason, codes in sorted(feed.report.exclusoes.items())}
    return _checked(Catalog(feed.validation, source.kind, sha, name[:255], excluded))


async def _content(source: CatalogSource, limits: Limits, fetcher: FeedFetcher) -> bytes:
    if source.kind == SOURCE_VRSYNC_URL:
        try:
            return await fetcher.fetch(source.url or "")
        except FeedFetchError as exc:  # a mensagem do fetcher nunca leva o link
            raise ProvisionError(f"feed por link: {exc}") from None
    if source.path is None:  # pragma: no cover - detect_catalog sempre dá o caminho local
        raise ProvisionError("catálogo sem arquivo")
    limit = MAX_FILE_BYTES if source.kind == SOURCE_XLSX else limits.max_feed_bytes
    if source.path.stat().st_size > limit:
        raise ProvisionError(f"{source.path.name}: passa de {limit // (1024 * 1024)} MB")
    return source.path.read_bytes()


def _checked(catalog: Catalog) -> Catalog:
    errors = catalog.report.errors
    if errors:
        shown = "; ".join(i.describe() for i in errors[:ISSUES_SHOWN])
        more = f" (e mais {len(errors) - ISSUES_SHOWN})" if len(errors) > ISSUES_SHOWN else ""
        raise ProvisionError(f"o catálogo tem {len(errors)} erro(s): {shown}{more}")
    if not catalog.report.data.properties:
        raise ProvisionError("o catálogo não tem nenhum imóvel válido")
    return catalog


def choose_modalities(catalog: Catalog, requested: str | None) -> tuple[Modality, ...]:
    """Omitidas: as que o catálogo válido tem. Informadas: todas precisam ter imóvel válido."""
    available = catalog.available
    if requested is None or not requested.strip():
        return available
    try:
        chosen = parse_list(requested)
    except InvalidModalityError as exc:
        raise ProvisionError(f"{exc}; use temporada, locacao_anual e/ou venda") from None
    empty = [m for m in chosen if m not in available]
    if not chosen or empty:
        names = ", ".join(m.value for m in empty) or requested.strip()
        offered = ", ".join(m.value for m in available)
        raise ProvisionError(
            f"modalidade sem imóvel válido no catálogo: {names}; o catálogo tem: {offered}"
        )
    return chosen


# --- Plano ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Request:
    name: str | None
    gestor_email: str
    operator_email: str
    catalog: str
    profile: Path | None
    modalities: str | None
    demo_days: int
    demo_mode: str
    demo_limit: int


@dataclass(frozen=True)
class Plan:
    name: str
    gestor_email: str
    operator_id: uuid.UUID
    profile: Profile
    catalog: Catalog
    modalities: tuple[Modality, ...]
    link: td.LinkSettings

    def to_json(self) -> dict[str, Any]:
        return {
            "imobiliaria": {
                "nome": self.name, "situacao": str(TenantStatus.ONBOARDING),
                "modalidades": [m.value for m in self.modalities],
                "perfil": sorted(self.profile.institutional),
                "horario_corretores": self.profile.broker_hours is not None,
                "nao_gravado": list(self.profile.not_stored),
            },
            "catalogo": {
                "origem": self.catalog.source_type, "source_sha256": self.catalog.source_sha256,
                "catalog_hash": self.catalog.catalog_hash,
                "imoveis": len(self.catalog.report.data.properties),
                "por_modalidade": self.catalog.by_modality,
                "excluidos": self.catalog.excluded, "erros": 0,
                "avisos": len(self.catalog.report.warnings),
            },
            "test_drive": {
                "validade": self.link.validity.label, "modo": self.link.mode.value,
                "limite_mensagens": self.link.max_messages,
            },
        }  # fmt: skip


def link_settings(name: str, days: int, mode: str, limit: int) -> td.LinkSettings:
    validity = DAYS_TO_VALIDITY.get(days)
    if validity is None:
        raise ProvisionError("--demo-days aceita 3 ou 7 (validades do test-drive)")
    try:
        return td.parse_settings(f"Test-drive {name}", validity, str(limit), mode)
    except td.LinkError as exc:
        raise ProvisionError(str(exc)) from None


async def plan(
    request: Request, *, app: async_sessionmaker[AsyncSession], now: datetime,
    limits: Limits, fetcher: FeedFetcher,
) -> Plan:  # fmt: skip
    """Tudo o que a execução vai fazer, sem gravar nada. Mesma função no ensaio e na execução."""
    profile = load_profile(request.profile)
    name = request.name or profile.name
    if not name:
        raise ProvisionError("informe --name ou razao_social no perfil")
    try:
        name, email = check_new_tenant(name, request.gestor_email)
        slugify(name)
    except OnboardingError as exc:
        raise ProvisionError(str(exc)) from None
    settings = link_settings(name, request.demo_days, request.demo_mode, request.demo_limit)
    source = detect_catalog(request.catalog)
    operator_id = await _operator(app, request.operator_email)
    await _email_is_free(app, email)
    catalog = await load_catalog(
        source, today=now.astimezone(TIMEZONE).date(), limits=limits, fetcher=fetcher
    )
    modalities = choose_modalities(catalog, request.modalities)
    return Plan(name, email, operator_id, profile, catalog, modalities, settings)


async def _operator(app: async_sessionmaker[AsyncSession], email: str) -> uuid.UUID:
    async with global_session(app) as session:
        user = await session.scalar(select(AppUser).where(AppUser.email == email.strip().lower()))
    if user is None or not user.is_operator or not user.is_active:
        raise ProvisionError("--operator-email precisa ser de um operador ativo")
    return user.id


async def _email_is_free(app: async_sessionmaker[AsyncSession], email: str) -> None:
    """A demonstração ganha um gestor novo: e-mail já cadastrado é conflito (fail-closed)."""
    async with global_session(app) as session:
        taken = await session.scalar(select(AppUser.id).where(AppUser.email == email))
    if taken is not None:
        raise ProvisionError("o e-mail do gestor já tem conta no painel; use outro e-mail")


# --- Execução -------------------------------------------------------------------------------


@dataclass(frozen=True)
class Provisioned:
    tenant_id: uuid.UUID
    slug: str
    snapshot_version: int
    link_id: uuid.UUID
    token: str = field(repr=False)
    expires_at: datetime
    invite: str = field(repr=False)


InviteIssuer = Callable[[uuid.UUID], Awaitable[str]]


async def execute(
    plan_: Plan, *, app: async_sessionmaker[AsyncSession], now: datetime, invite: InviteIssuer
) -> Provisioned:
    """Uma transação: qualquer erro desfaz imobiliária, gestor, versão, link e trilhas."""
    tenant_id, token = uuid.uuid4(), new_token()
    async with tenant_session(app, tenant_id, user_id=plan_.operator_id) as session:
        slug = await free_slug(session, slugify(plan_.name))
        tenant = Tenant(
            id=tenant_id, name=plan_.name, slug=slug, status=TenantStatus.ONBOARDING,
            modalities=[m.value for m in plan_.modalities],
            institutional_profile=plan_.profile.institutional,
            **({"broker_hours": plan_.profile.broker_hours} if plan_.profile.broker_hours else {}),
        )  # fmt: skip
        session.add(tenant)
        await session.flush()
        gestor_id, _ = await gestor_user(session, plan_.gestor_email, "Gestor")
        await add_tenant_setup(
            session, tenant_id=tenant_id, name=plan_.name, slug=slug, gestor_id=gestor_id,
            is_demo=False, operator_id=plan_.operator_id,
        )  # fmt: skip
        snapshot = await _approved_catalog(session, plan_, tenant_id, now)
        link = await _link(session, tenant, token, plan_, now)
        await append_audit(
            session, tenant_id=tenant_id, event_type="demo_provisioned",
            snapshot_hash=snapshot.content_hash,
            payload={"by": str(plan_.operator_id), "link_id": str(link.id),
                     "snapshot_version": snapshot.version, **_audit_catalog(plan_)},
        )  # fmt: skip
        invite_link = await invite(gestor_id)  # dentro: se o Redis falhar, nada é gravado
    return Provisioned(
        tenant_id, slug, snapshot.version, link.id, token, link.expires_at, invite_link
    )


async def _approved_catalog(
    session: AsyncSession, plan_: Plan, tenant_id: uuid.UUID, now: datetime
) -> Any:
    draft = await save_draft(
        session, tenant_id=tenant_id, user_id=plan_.operator_id, report=plan_.catalog.report,
        file_name=plan_.catalog.file_name,
    )  # fmt: skip
    return await approve_snapshot(
        session, tenant_id=tenant_id, snapshot_id=draft.id, user_id=plan_.operator_id, now=now
    )


async def _link(
    session: AsyncSession, tenant: Tenant, token: str, plan_: Plan, now: datetime
) -> Any:
    await session.refresh(tenant)
    try:
        link = await insert_link(
            session, tenant, token=token, settings=plan_.link,
            operator_id=plan_.operator_id, now=now,
        )  # fmt: skip
    except TestDriveError as exc:
        raise ProvisionError(f"test-drive: {exc}") from None
    await audit_link_created(session, link, plan_.operator_id)
    return link


def _audit_catalog(plan_: Plan) -> dict[str, Any]:
    """Metadados seguros: origem, hashes e contagens. Nunca o link do feed."""
    catalog = plan_.catalog
    return {
        "source_type": catalog.source_type, "source_sha256": catalog.source_sha256,
        "catalog_hash": catalog.catalog_hash,
        "properties": len(catalog.report.data.properties),
        "by_modality": catalog.by_modality, "excluded": catalog.excluded,
        "modalities": [m.value for m in plan_.modalities],
    }  # fmt: skip


def describe(plan_: Plan) -> list[str]:
    """Plano em português, pronto para o terminal (ensaio e execução)."""
    data = plan_.to_json()
    catalog = data["catalogo"]
    counts = " · ".join(f"{k}: {v}" for k, v in catalog["por_modalidade"].items())
    lines = [
        f"Imobiliária: {plan_.name} (situação: em implantação)",
        f"Modalidades: {', '.join(labels(plan_.modalities))}",
        f"Perfil: {', '.join(data['imobiliaria']['perfil']) or 'vazio'}"
        + (" · horário dos corretores" if plan_.profile.broker_hours else ""),
        f"Catálogo ({catalog['origem']}): {catalog['imoveis']} imóveis válidos · {counts}",
        f"catalog_hash: {catalog['catalog_hash']}",
        f"source_sha256: {catalog['source_sha256']}",
        f"Erros: 0 · avisos: {catalog['avisos']}",
        f"Test-drive: {plan_.link.validity.label} · modo {plan_.link.mode.value} · "
        f"limite {plan_.link.max_messages} mensagens",
    ]
    if catalog["excluidos"]:
        lines.insert(4, "De fora do feed: " + ", ".join(
            f"{k}: {v}" for k, v in catalog["excluidos"].items()
        ))  # fmt: skip
    if plan_.profile.not_stored:
        lines.append(f"Sem campo no produto (não gravado): {', '.join(plan_.profile.not_stored)}")
    return lines
