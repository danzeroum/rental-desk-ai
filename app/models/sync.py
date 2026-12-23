"""Tabelas do conector btv-sync (Fase N+2).

Espelham o pacote `danzeroum/btv-sync@v0.1.0` (BTV-SYNC-STD-001 v0.1.0), adaptadas ao host:

- **exatamente duas tabelas**: `sync_sources` e `sync_runs`; não existe `sync_item_states`
  (o estado por imóvel vive nas colunas escopadas por domínio da tabela `property`).
- `sync_runs` é append-only para o papel da aplicação (`REVOKE UPDATE, DELETE, TRUNCATE`,
  feito na migração 0037); sem `data_freshness` estático e sem boolean `not_modified`.
- Os valores fechados (`sync_domain`, `source_kind`, `status`, `error_class`) são validados
  por CHECK no banco; o vocabulário canônico fica em `app/services/vrsync/engine.py`.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Identity,
    Integer,
    Numeric,
    PrimaryKeyConstraint,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TenantScoped

DOMAINOS = ("catalog", "calendar", "rates", "inventory", "registry", "custom")
ORIGENS = ("crm", "erp", "manual", "registry", "sensor", "xml_feed", "ical")
STATUS_RUN = ("ok", "not_modified", "partial", "failed", "circuit_open")
CLASSES_ERRO = (
    "none",
    "timeout",
    "auth",
    "schema_mismatch",
    "source_unavailable",
    "circuit_breaker",
    "internal",
)


def _in(column: str, valores: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in valores)


class SyncSource(TenantScoped, Base):
    """Fonte configurada por imobiliária/conector/domínio (chave natural composta)."""

    __tablename__ = "sync_sources"
    __table_args__ = (
        CheckConstraint(_in("sync_domain", DOMAINOS), name="sync_domain"),
        CheckConstraint(_in("source_kind", ORIGENS), name="source_kind"),
        CheckConstraint("max_age_seconds > 0", name="max_age_seconds"),
        CheckConstraint("max_drop_pct >= 0 AND max_drop_pct <= 100", name="max_drop_pct"),
        CheckConstraint("min_drop_count >= 0", name="min_drop_count"),
        CheckConstraint(
            "last_active_count IS NULL OR last_active_count >= 0", name="last_active_count"
        ),
        PrimaryKeyConstraint("tenant_id", "connector_id", "sync_domain", name="pk_sync_sources"),
    )

    connector_id: Mapped[str] = mapped_column(String(80))
    """Identificador do conector configurado pela imobiliária (ex.: `vrsync-principal`)."""
    sync_domain: Mapped[str] = mapped_column(String(20))
    source_kind: Mapped[str] = mapped_column(String(20))
    feed_url: Mapped[str | None] = mapped_column(Text)
    """URL HTTPS pública do feed VRSync desta fonte (extensão do host no formato btv-sync).
    Sem credenciais embutidas; validação anti-SSRF acontece no fetch."""
    etag: Mapped[str | None] = mapped_column(Text)
    last_modified: Mapped[str | None] = mapped_column(Text)
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    """UTC do último ciclo confirmado — inclusive um `304` (renova em `not_modified`)."""
    last_active_count: Mapped[int | None] = mapped_column(Integer)
    max_age_seconds: Mapped[int] = mapped_column(Integer, server_default="86400")
    """Janela do frescor calculado na leitura (regra S2)."""
    max_drop_pct: Mapped[float] = mapped_column(
        Numeric(precision=6, scale=2), server_default="30.00"
    )
    """Pontos percentuais do disjuntor (contrato S4 do btv-sync)."""
    min_drop_count: Mapped[int] = mapped_column(Integer, server_default="5")
    block_on_empty: Mapped[bool] = mapped_column(Boolean, server_default="true")
    allow_manual_exempt: Mapped[bool] = mapped_column(Boolean, server_default="true")


class SyncRun(TenantScoped, Base):
    """Um ciclo de sincronização — somente inclusão (append-only)."""

    __tablename__ = "sync_runs"
    __table_args__ = (
        CheckConstraint(_in("status", STATUS_RUN), name="status"),
        CheckConstraint(_in("error_class", CLASSES_ERRO), name="error_class"),
        CheckConstraint("items_ok >= 0", name="items_ok"),
        CheckConstraint("items_failed >= 0", name="items_failed"),
        CheckConstraint("finished_at >= started_at", name="finished_ge_started"),
        CheckConstraint("hash_algorithm <> ''", name="hash_algorithm"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), autoincrement=True, primary_key=True)
    """Identidade sequencial (`BIGSERIAL` via `IDENTITY`), espelhada na migração 0037."""
    connector_id: Mapped[str] = mapped_column(String(80))
    sync_domain: Mapped[str] = mapped_column(String(20))
    source_kind: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20))
    items_ok: Mapped[int] = mapped_column(Integer, server_default="0")
    items_failed: Mapped[int] = mapped_column(Integer, server_default="0")
    failed_refs: Mapped[list[str] | None] = mapped_column(JSONB)
    """Refs opacos (Zero-PII) dos itens que falharam, quando houver."""
    error_class: Mapped[str] = mapped_column(String(20), server_default="none")
    circuit_decision: Mapped[dict[str, object] | None] = mapped_column(JSONB)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    hash_algorithm: Mapped[str] = mapped_column(String(20), server_default="sha256")
