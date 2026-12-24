"""Motor de sincronização de catálogo (Fase N+2).

Orquestra um ciclo completo por imobiliária/fonte:

1. busca a configuração (`sync_sources`) e o endereço do feed;
2. faz GET condicional (`If-None-Match`/`If-Modified-Since`) — HTTP 304 vira
   `not_modified`, que **renova** `last_success_at` sem baixar nada (S2/S3);
3. extrai os imóveis em streaming (`adapter.parse_feed_stream`);
4. monta o estado por item com hash canônico (S5) e calcula novos/mudados/repetidos;
5. decide com o disjuntor S4 (`evaluate_circuit_breaker`), com override humano auditável;
6. registra UM registro em `sync_runs` (append-only) e aplica (ou descarta) as mudanças.

Nunca existe coluna de frescor estática nem boolean `not_modified`: o status é fechado e
todos os textos públicos passam pelo saneamento D101 antes de qualquer uso.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any

from btv_sync import (
    SyncPolicy,
    evaluate_circuit_breaker,
    evaluate_freshness,
)
from btv_sync.freshness import Freshness
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.adapters.feed_fetch import (
    ConditionalGet,
    FeedFetcher,
    FeedFetchError,
    FetchNotModified,
    FetchOk,
    HttpFeedFetcher,
)
from app.core.config import get_settings
from app.core.rls import tenant_session
from app.models.catalog import Property
from app.models.sync import SyncRun, SyncSource
from app.services.vrsync.adapter import AdapterError, parse_feed_stream
from app.services.vrsync.catalogo import (
    HASH_ALGORITHM,
    SOURCE_KIND_XML_FEED,
    SYNC_DOMAIN_CATALOGO,
    hash_item,
    item_payload,
)

DEFAULT_CONNECTOR_ID = "vrsync-principal"
ERRO_NENHUMA = "none"
ERRO_INTERNO = "internal"
ERRO_SCHEMA = "schema_mismatch"
ERRO_ORIGEM = "source_unavailable"


class CicloError(Exception):
    """Ciclo interrompido; guarda a classe de erro fechada para o registro."""

    def __init__(self, message: str, error_class: str = ERRO_INTERNO) -> None:
        super().__init__(message)
        self.error_class = error_class


def politica_da_fonte(row: SyncSource) -> SyncPolicy:
    """Monta o contrato S4/S2 a partir da linha configurada da fonte."""
    return SyncPolicy(
        sync_domain=row.sync_domain,
        max_age_seconds=row.max_age_seconds,
        max_drop_pct=float(row.max_drop_pct),
        min_drop_count=row.min_drop_count,
        block_on_empty=row.block_on_empty,
        allow_manual_exempt=row.allow_manual_exempt,
    )


FAILED_REFS_MAX = 500


def amostra_failed_refs(refs: Iterable[str], limite: int = FAILED_REFS_MAX) -> list[str]:
    """Amostra ordenada das refs com falha, truncada ao teto (S6).

    O total real é registrado em `items_failed`; aqui só vai a amostra auditável.
    """
    return sorted(refs)[:limite]


def decisao_do_disjuntor(
    row: SyncSource,
    incoming_count: int,
    *,
    batch_status: str = "ok",
    force_override: bool = False,
    force_reason: str | None = None,
    actor_id: str | None = None,
) -> Any:
    """Delega a decisão ao pacote S4 — sempre com auditoria humana possível."""
    return evaluate_circuit_breaker(
        row.last_active_count,
        incoming_count,
        politica_da_fonte(row),
        batch_status=batch_status,
        force_override=force_override,
        force_reason=force_reason,
        actor_id=actor_id,
    )


def resumo_para_json(decision: Any) -> dict[str, Any]:
    """Forma JSONB compatível com `btv.sync.circuit-decision.v1`."""
    return {
        "action": decision.action,
        "reason_code": decision.reason_code,
        "previous_active_count": decision.previous_active_count,
        "incoming_count": decision.incoming_count,
        "drop_count": decision.drop_count,
        "drop_pct": decision.drop_pct,
        "actor_id": decision.actor_id,
        "force_reason": decision.force_reason,
    }


async def carregar_fontes(session: AsyncSession, connector_id: str) -> SyncSource | None:
    """Lê a fonte configurada desta sessão (RLS já limita à imobiliária atual)."""
    stmt = select(SyncSource).where(
        SyncSource.connector_id == connector_id,
        SyncSource.sync_domain == SYNC_DOMAIN_CATALOGO,
    )
    return await session.scalar(stmt)


def preparar_estados(
    itens: list[dict[str, Any]], hashes_existentes: dict[str, str], synced_at: datetime
) -> tuple[list[dict[str, Any]], int, int, set[str]]:
    """Converte itens e compara com o hash anterior (S5).

    Devolve `(estados, novos, atualizados, refs)`; um imóvel só conta como mudado quando
    o hash canônico difere do gravado — idempotência garante zero trabalho repetido.
    """
    estados: list[dict[str, Any]] = []
    refs: set[str] = set()
    novos = atualizados = 0
    for item in itens:
        payload = item_payload(item, synced_at=synced_at)
        ref = payload["external_ref"]
        refs.add(ref)
        h = hash_item(payload)
        anterior = hashes_existentes.get(ref)
        if anterior is None:
            novos += 1
        elif anterior != h:
            atualizados += 1
        estados.append({"ref": ref, "hash": h, "payload": payload})
    return estados, novos, atualizados, refs


async def ler_estado_inicial(
    factory: async_sessionmaker[AsyncSession], tenant_id: uuid.UUID, connector_id: str
) -> tuple[SyncSource | None, dict[str, str]]:
    """Leitura CURTA (fora da rede): configuração da fonte + hashes já gravados por imóvel.

    Fechar a sessão antes do fetch evita segurar conexão de banco durante I/O de rede.
    """
    async with tenant_session(factory, tenant_id) as session:
        fonte = await carregar_fontes(session, connector_id)
        linhas = (
            await session.execute(
                select(Property.code, Property.catalog_content_hash).where(
                    Property.catalog_source_kind.isnot(None)
                )
            )
        ).all()
        hashes = {str(c): h for c, h in linhas if h}
        return fonte, hashes


async def aplicar_estados(
    factory: async_sessionmaker[AsyncSession],
    tenant_id: uuid.UUID,
    connector_id: str,
    estados: list[dict[str, Any]],
    refs: set[str],
    now: datetime,
) -> int:
    """Grava os imóveis afetados: atualização em LINHA ÚNICA com o estado do catálogo.

    Só muda o que o feed fornece; nada é apagado (`refs` ausentes ficam intactos);
    imóveis ainda sem linha no catálogo são ignorados neste ciclo (aprovação inicial
    continua sendo humana, pelo fluxo oficial).
    """
    aplicados = 0
    async with tenant_session(factory, tenant_id) as session:
        por_codigo = {e["ref"]: e for e in estados}
        result = await session.execute(select(Property).where(Property.code.in_(por_codigo.keys())))
        for prop in result.scalars():
            estado = por_codigo.get(prop.code)
            if estado is None:
                continue
            payload = estado["payload"]
            mudancas = {
                "title": payload.get("title") or prop.title,
                "neighborhood": payload.get("neighborhood") or prop.neighborhood,
                "modalities": payload.get("modalities") or [],
                "max_guests": payload.get("max_guests"),
                "bedrooms": payload.get("bedrooms"),
                "suites": payload.get("suites"),
                "bathrooms": payload.get("bathrooms"),
                "parking_spots": payload.get("parking_spots"),
                "photos_url": payload.get("photos_url"),
                "sale_price_cents": payload.get("sale_price_cents"),
                "monthly_rent_cents": payload.get("monthly_rent_cents"),
                "condo_fee_cents": payload.get("condo_fee_cents"),
                "iptu_cents": payload.get("iptu_cents"),
            }
            valores_novos = {k: v for k, v in mudancas.items() if getattr(prop, k) != v}
            if not valores_novos and prop.catalog_content_hash == estado["hash"]:
                continue
            for k, v in valores_novos.items():
                setattr(prop, k, v)
            prop.catalog_synced_at = now
            prop.catalog_source_kind = SOURCE_KIND_XML_FEED
            prop.catalog_content_hash = estado["hash"]
            aplicados += 1
        # Renova a contagem ativa da fonte (base do disjuntor no próximo ciclo).
        fonte = await carregar_fontes(session, connector_id)
        if fonte is not None:
            fonte.last_active_count = len(refs)
        await session.flush()
    return aplicados


async def registrar_run(
    factory: async_sessionmaker[AsyncSession],
    tenant_id: uuid.UUID,
    *,
    connector_id: str,
    status: str,
    items_ok: int,
    items_failed: int,
    failed_refs: list[str] | None,
    error_class: str,
    decision: Any | None,
    started_at: datetime,
    finished_at: datetime,
    last_success_at: datetime | None,
) -> None:
    """Registra UM ciclo em `sync_runs` (append-only, jamais UPDATE/DELETE)."""
    async with tenant_session(factory, tenant_id) as session:
        run = SyncRun(
            tenant_id=tenant_id,
            connector_id=connector_id,
            sync_domain=SYNC_DOMAIN_CATALOGO,
            source_kind=SOURCE_KIND_XML_FEED,
            status=status,
            items_ok=items_ok,
            items_failed=items_failed,
            failed_refs=failed_refs,
            error_class=error_class,
            circuit_decision=resumo_para_json(decision) if decision is not None else None,
            started_at=started_at,
            finished_at=finished_at,
            last_success_at=last_success_at,
            hash_algorithm=HASH_ALGORITHM,
        )
        session.add(run)
        await session.flush()


async def _registrar_falha(
    factory: async_sessionmaker[AsyncSession],
    tenant_id: uuid.UUID,
    connector_id: str,
    status: str,
    error_class: str,
    started: datetime,
    finished: datetime,
    decision: Any | None,
    items_ok: int,
    items_failed: int,
) -> None:
    """Registra um ciclo encerrado sem sucesso (falha ou disjuntor aberto)."""
    await registrar_run(
        factory, tenant_id, connector_id=connector_id, status=status,
        items_ok=items_ok, items_failed=items_failed, failed_refs=None,
        error_class=error_class, decision=decision, started_at=started,
        finished_at=finished, last_success_at=None,
    )  # fmt: skip


async def sincronizar_catalogo(
    factory: async_sessionmaker[AsyncSession],
    tenant_id: uuid.UUID,
    *,
    connector_id: str = DEFAULT_CONNECTOR_ID,
    dry_run: bool = False,
    force: bool = False,
    reason: str | None = None,
    actor_id: str | None = None,
    fetcher: FeedFetcher | None = None,
    now: datetime | None = None,
    max_bytes: int | None = None,
) -> dict[str, Any]:
    """Um ciclo completo de sincronização.

    Devolve um relatório legível (refs opacos, nunca PII): status, contagens, decisão do
    disjuntor e aplicação real (ou só prevista, em `dry_run`).
    """
    started = (now or datetime.now(UTC)).astimezone(UTC)
    # O limite de bytes só precisa do ambiente quando ninguém injeta um teto explícito.
    limite_bytes = max_bytes if max_bytes is not None else get_settings().feed_xml_max_bytes
    fonte, hashes = await ler_estado_inicial(factory, tenant_id, connector_id)
    if fonte is None:
        raise CicloError("fonte de catálogo não configurada para esta imobiliária", ERRO_SCHEMA)
    if not fonte.feed_url:
        raise CicloError("a fonte não tem endereço de feed definido", ERRO_SCHEMA)

    if fetcher is None:
        s = get_settings()
        fetcher = HttpFeedFetcher(
            max_bytes=limite_bytes,
            total_seconds=s.feed_http_timeout_s * 3,
            connect_seconds=s.feed_http_timeout_s,
            read_seconds=s.feed_http_timeout_s,
        )  # fmt: skip

    status_final = "ok"
    erro_class = ERRO_NENHUMA
    itens_ok = 0
    itens_failed = 0
    failed_refs: list[str] = []
    decision = None
    aplicados = 0
    novos = atualizados = 0
    refs: set[str] = set()
    finished = started
    try:
        resultado = await fetcher.fetch_conditional(
            fonte.feed_url,
            conditional=ConditionalGet(etag=fonte.etag, last_modified=fonte.last_modified),
        )  # fmt: skip
        if isinstance(resultado, FetchNotModified):
            status_final = "not_modified"
            finished = datetime.now(UTC)
            if not dry_run:
                async with tenant_session(factory, tenant_id) as session:
                    f2 = await carregar_fontes(session, connector_id)
                    if f2 is not None:
                        f2.last_success_at = finished  # renova o frescor SEM baixar nada
                await registrar_run(
                    factory, tenant_id, connector_id=connector_id, status="not_modified",
                    items_ok=0, items_failed=0, failed_refs=None, error_class=ERRO_NENHUMA,
                    decision=None, started_at=started, finished_at=finished,
                    last_success_at=finished,
                )  # fmt: skip
            return {
                "status": "not_modified",
                "novos": 0,
                "atualizados": 0,
                "aplicados": 0,
                "itens_ok": 0,
                "itens_failed": 0,
                "error_class": ERRO_NENHUMA,
                "decisao": None,
                "dry_run": dry_run,
            }
        if not isinstance(resultado, FetchOk):
            raise CicloError("a origem respondeu de forma inesperada", ERRO_ORIGEM)
        itens, stats = parse_feed_stream(resultado.content, max_bytes=limite_bytes)
        estados, novos, atualizados, refs = preparar_estados(itens, hashes, started)
        itens_ok = len(estados)
        itens_failed = stats["sem_ref"]
        failed_refs = amostra_failed_refs(refs)
        decision = decisao_do_disjuntor(
            fonte, len(estados), batch_status=status_final,
            force_override=force, force_reason=reason, actor_id=actor_id,
        )  # fmt: skip
        action = decision.action
        if action == "trip_circuit":
            status_final = "circuit_open"
            erro_class = "circuit_breaker"
        elif not dry_run:
            aplicados = await aplicar_estados(
                factory, tenant_id, connector_id, estados, refs, started
            )
            async with tenant_session(factory, tenant_id) as session:
                f2 = await carregar_fontes(session, connector_id)
                if f2 is not None:
                    f2.etag = resultado.etag
                    f2.last_modified = resultado.last_modified
                    f2.last_success_at = started
                    f2.last_active_count = len(refs)
            await registrar_run(
                factory, tenant_id, connector_id=connector_id, status="ok",
                items_ok=itens_ok, items_failed=itens_failed,
                failed_refs=failed_refs if failed_refs else None,
                error_class=ERRO_NENHUMA, decision=decision, started_at=started,
                finished_at=datetime.now(UTC), last_success_at=started,
            )  # fmt: skip
        finished = datetime.now(UTC)
    except CicloError:
        raise
    except AdapterError as exc:
        if not dry_run:
            await _registrar_falha(
                factory, tenant_id, connector_id, "failed", ERRO_SCHEMA, started, finished,
                decision, itens_ok, 0,
            )  # fmt: skip
        raise CicloError("o feed não pôde ser lido (formato inesperado)", ERRO_SCHEMA) from exc
    except FeedFetchError as exc:
        if not dry_run:
            await _registrar_falha(
                factory, tenant_id, connector_id, "failed", ERRO_ORIGEM, started, finished,
                decision, itens_ok, 0,
            )  # fmt: skip
        raise CicloError("a origem não respondeu ou recusou o acesso", ERRO_ORIGEM) from exc
    except Exception as exc:
        if not dry_run:
            await _registrar_falha(
                factory, tenant_id, connector_id, "failed", ERRO_INTERNO, started, finished,
                decision, itens_ok, 0,
            )  # fmt: skip
        raise CicloError("falha interna durante a sincronização", ERRO_INTERNO) from exc

    if not dry_run and status_final == "circuit_open":
        await _registrar_falha(
            factory, tenant_id, connector_id, "circuit_open", erro_class, started, finished,
            decision, itens_ok, itens_failed,
        )  # fmt: skip
        # O disjuntor aberto é um resultado legítimo do ciclo: retorna como relatório.

    relatorio = {
        "status": status_final,
        "novos": novos,
        "atualizados": atualizados,
        "aplicados": aplicados,
        "itens_ok": itens_ok,
        "itens_failed": itens_failed,
        "error_class": erro_class,
        "decisao": resumo_para_json(decision) if decision is not None else None,
        "dry_run": dry_run,
    }
    return relatorio


def frescor_do_catalogo(fonte: SyncSource | None, now: datetime | None = None) -> dict[str, Any]:
    """Frescor CALCULADO na leitura (S2) — nada é gravado como frescor estático."""
    if fonte is None:
        return {"freshness": Freshness.UNKNOWN.value, "age_seconds": None, "max_age_seconds": None}
    policy = politica_da_fonte(fonte)
    result = evaluate_freshness(fonte.last_success_at, policy, fonte.source_kind, now=now)
    return {
        "freshness": result.freshness.value,
        "age_seconds": result.age_seconds,
        "max_age_seconds": result.max_age_seconds,
    }
