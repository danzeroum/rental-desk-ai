"""Leitura, telemetria e painel do modo `unidade_quarto` (D135).

O slug acha a imobiliária pela rota global (sem RLS, sem segredo); todo o resto roda numa
`tenant_session` com filtro explícito por `tenant_id`. Token desconhecido, imobiliária fora de
serviço ou unidade desligada → `LookupError`, o mesmo 404 público da Tela-Ponte.

Telemetria fail-open: falha no Redis ou no banco nunca derruba a página. Sem Redis não há como
deduplicar, então o evento de campo **não** é contado (zero inflação) e só vira log.
"""

from __future__ import annotations

import re
import secrets
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final

from pydantic import ValidationError
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import TIMEZONE
from app.core.crypto import CryptoError, Keyring
from app.core.logging import get_logger
from app.core.rls import route_session, tenant_session
from app.domain import curadoria
from app.domain import telemetria_qr as tq
from app.domain import unidade_quarto as uq
from app.domain.lifecycle import OUT_OF_SERVICE
from app.models import PartnerCuratedLink, QrTelemetryEvent, Tenant, TenantRoute, Unidade
from app.models.unidade import tags_json
from app.workers.sharing import Storefront, storefront, tenant_by_slug

log = get_logger(__name__)

PLACEMENT_CHANNEL: Final = "placement"
SAL_KEY: Final = "rd:qr_sal:{dia}"
DEDUP_KEY: Final = "rd:qr_dedup:{tenant}:{chave}"


def contexto_wifi(unidade_id: uuid.UUID) -> str:
    return f"unidade-wifi:{unidade_id}"


def contexto_ical(vinculo_id: uuid.UUID) -> str:
    """Contexto do link iCal cifrado do parceiro (D136): preso ao vínculo."""
    return f"parceiro-ical:{vinculo_id}"


@dataclass(frozen=True)
class PaginaUnidade:
    store: Storefront
    unidade_id: uuid.UUID
    vista: uq.VistaUnidade
    cartoes: tuple[curadoria.Cartao, ...]
    tag: curadoria.Tag | None


def _vinculo(row: PartnerCuratedLink) -> curadoria.Vinculo:
    return curadoria.Vinculo(
        id=row.id, nome=row.nome, descricao=row.descricao, condicao=row.condicao,
        tags=row.tags_validas(), faixa_min_cents=row.faixa_min_cents,
        faixa_max_cents=row.faixa_max_cents, whatsapp=row.whatsapp, active=row.active,
        freshness_ok=row.freshness_ok, last_freshness_at=row.last_freshness_at,
        sla_auto_paused=row.sla_auto_paused, missed_handoffs_streak=row.missed_handoffs_streak,
        sla_miss_threshold=row.sla_miss_threshold, ordem=row.ordem, numero=row.numero,
        handoff_mode=curadoria.ModoPassagem(row.handoff_mode),
    )  # fmt: skip


def _senha(keyring: Keyring, unidade: Unidade) -> str:
    if unidade.wifi_senha_enc is None:
        return ""
    try:
        return keyring.decrypt(unidade.wifi_senha_enc, context=contexto_wifi(unidade.id))
    except CryptoError:
        log.warning("unidade_wifi_ilegivel", unit_id=str(unidade.id))
        return ""


async def vinculos(session: AsyncSession, tenant_id: uuid.UUID) -> list[curadoria.Vinculo]:
    rows = await session.scalars(
        select(PartnerCuratedLink)
        .where(PartnerCuratedLink.tenant_id == tenant_id)
        .order_by(PartnerCuratedLink.ordem, PartnerCuratedLink.nome)
    )
    return [_vinculo(r) for r in rows]


async def _abrir(session: AsyncSession, tenant_id: uuid.UUID, token: str) -> tuple[Tenant, Unidade]:
    tenant = await session.get(Tenant, tenant_id)
    if tenant is None or tenant.status in OUT_OF_SERVICE:
        raise LookupError("imobiliária fora de serviço")
    unidade = await session.scalar(
        select(Unidade).where(
            Unidade.tenant_id == tenant_id, Unidade.token == token, Unidade.ativo.is_(True)
        )
    )
    if unidade is None:
        raise LookupError("unidade")
    return tenant, unidade


async def localizar(
    sessions: async_sessionmaker[AsyncSession], slug: str, token: str
) -> tuple[uuid.UUID, uuid.UUID]:
    """`(tenant_id, unidade_id)` de um token válido; senão `LookupError`."""
    if not uq.TOKEN_RE.fullmatch(token) or len(slug) > 60:  # noqa: PLR2004 - coluna tenant.slug
        raise LookupError(token)
    tenant_id = await tenant_by_slug(sessions, slug)
    if tenant_id is None:
        raise LookupError(slug)
    async with tenant_session(sessions, tenant_id) as session:
        _, unidade = await _abrir(session, tenant_id, token)
        return tenant_id, unidade.id


async def pagina(
    sessions: async_sessionmaker[AsyncSession], keyring: Keyring, tenant_id: uuid.UUID,
    unidade_id: uuid.UUID, *, agora: datetime, tag: curadoria.Tag | None,
) -> PaginaUnidade:  # fmt: skip
    async with tenant_session(sessions, tenant_id) as session:
        tenant = await session.get(Tenant, tenant_id)
        unidade = await session.get(Unidade, unidade_id)
        if tenant is None or unidade is None:
            raise LookupError("unidade")
        store = await storefront(session, tenant)
        todos = await vinculos(session, tenant_id)
        vista = uq.VistaUnidade(
            hospedagem=store.name, wifi_ssid=unidade.wifi_ssid or "",
            wifi_senha=_senha(keyring, unidade), checkout=unidade.checkout or "",
            regras=tuple(unidade.regras_json or ()),
            telefone_recepcao=unidade.telefone_recepcao or "",
            whatsapp_recepcao=unidade.telefone_recepcao or store.whatsapp,
        )  # fmt: skip
    return PaginaUnidade(store, unidade_id, vista, tuple(curadoria.cartoes(todos, agora, tag)), tag)


async def vinculo_visivel(
    sessions: async_sessionmaker[AsyncSession], tenant_id: uuid.UUID, vinculo_id: uuid.UUID
) -> curadoria.Vinculo | None:
    async with tenant_session(sessions, tenant_id) as session:
        row = await session.get(PartnerCuratedLink, vinculo_id)
        if row is None or row.tenant_id != tenant_id:
            return None
        vinculo = _vinculo(row)
    return vinculo if curadoria.visivel(vinculo) else None


async def tenant_do_placement(
    sessions: async_sessionmaker[AsyncSession], placement_id: str
) -> uuid.UUID | None:
    """`placement_id` (12 hex) → imobiliária, pela rota global (D136), como o slug."""
    async with route_session(sessions, PLACEMENT_CHANNEL, placement_id) as session:
        tenant_id: uuid.UUID | None = await session.scalar(
            select(TenantRoute.tenant_id).where(
                TenantRoute.channel == PLACEMENT_CHANNEL, TenantRoute.external_id == placement_id
            )
        )
    return tenant_id


@dataclass(frozen=True)
class FichaOrigem:
    """O que o parceiro vê ao abrir a ficha da indicação: nada de endereço, porta, quarto,
    Wi-Fi, token do QR ou dado do hóspede (D101)."""

    hospedagem: str
    cartao: curadoria.Cartao


async def ficha_da_origem(
    sessions: async_sessionmaker[AsyncSession], chave: bytes, token: str, agora: datetime
) -> FichaOrigem:
    """Origem assinada válida, unidade e vínculo visíveis; senão `LookupError` (404 público)."""
    partes = curadoria.verificar_origem(chave, token)
    if partes is None:
        raise LookupError("origem")
    placement, prefixo = partes
    tenant_id = await tenant_do_placement(sessions, placement)
    if tenant_id is None:
        raise LookupError("placement")
    async with tenant_session(sessions, tenant_id) as session:
        tenant = await session.get(Tenant, tenant_id)
        unidades = await session.scalars(select(Unidade.id).where(Unidade.ativo.is_(True)))
        if (
            tenant is None
            or tenant.status in OUT_OF_SERVICE
            or not any(u.hex[:12] == placement for u in unidades)
        ):
            raise LookupError("unidade")
        todos = await vinculos(session, tenant_id)
    vinculo = next((v for v in todos if v.id.hex[:8] == prefixo and curadoria.visivel(v)), None)
    if vinculo is None:
        raise LookupError("parceiro")
    cartao = curadoria.cartoes([vinculo], agora)[0]
    return FichaOrigem(tenant.name, cartao)


async def nome_hospedagem(sessions: async_sessionmaker[AsyncSession], tenant_id: uuid.UUID) -> str:
    async with tenant_session(sessions, tenant_id) as session:
        nome = await session.scalar(select(Tenant.name).where(Tenant.id == tenant_id))
    return str(nome or "")


# --- Telemetria ---------------------------------------------------------------------------


async def _sal(redis: Redis, agora: datetime) -> bytes:
    chave = SAL_KEY.format(dia=agora.astimezone(TIMEZONE).date().isoformat())
    await redis.set(chave, secrets.token_hex(32), nx=True, ex=tq.SAL_SEGUNDOS)
    valor = await redis.get(chave)
    if valor is None:
        raise RedisError("sal indisponível")
    return valor if isinstance(valor, bytes) else str(valor).encode()


async def primeira_vez(
    redis: Redis, tenant_id: uuid.UUID, origem: tuple[str, str, str], evento: tq.EventoQR,
    agora: datetime,
) -> bool:  # fmt: skip
    """Deduplicação de 30 min por HMAC efêmero, só no Redis. Redis fora → `False` (não conta)."""
    ip, user_agent, placement = origem
    try:
        chave = tq.chave_dedup(await _sal(redis, agora), ip, user_agent, placement, evento)
        novo = await redis.set(
            DEDUP_KEY.format(tenant=tenant_id.hex, chave=chave), b"1", nx=True,
            ex=tq.DEDUP_SEGUNDOS,
        )  # fmt: skip
    except RedisError as exc:
        log.warning("telemetria_qr_sem_dedup", error_type=type(exc).__name__)
        return False
    return bool(novo)


async def gravar_evento(
    sessions: async_sessionmaker[AsyncSession], tenant_id: uuid.UUID, evento: tq.EventoQR, *,
    unidade_id: uuid.UUID | None, partner_link_id: uuid.UUID | None = None,
    idempotency_key: str | None = None, trace_id: str | None = None,
) -> bool:  # fmt: skip
    """Insere uma linha (idempotente por `idempotency_key`); fail-open. Zero-PII: só categorias."""
    chave = idempotency_key or uuid.uuid4().hex
    rastro = trace_id or uuid.uuid4().hex
    valores: dict[str, Any] = {
        "tenant_id": tenant_id, "funil": tq.FUNIL[evento].value, "evento": evento.value,
        "unidade_id": unidade_id, "partner_link_id": partner_link_id, "idempotency_key": chave,
        "trace_id": rastro, "rule_version": tq.RULE_VERSION,
    }  # fmt: skip
    statement = (
        insert(QrTelemetryEvent)
        .values(**valores)
        .on_conflict_do_nothing(index_elements=["tenant_id", "idempotency_key"])
    )
    try:
        async with tenant_session(sessions, tenant_id) as session:
            result = await session.execute(statement)
    except SQLAlchemyError as exc:
        log.warning("telemetria_qr_falhou", error_type=type(exc).__name__, trace_id=rastro)
        return False
    gravou = bool(getattr(result, "rowcount", 0))
    log.info(
        "telemetria_qr", trace_id=rastro, tenant_id=str(tenant_id),
        unit_id=str(unidade_id) if unidade_id else None, event_type=evento.value,
        rule_version=tq.RULE_VERSION, gravado=gravou,
    )  # fmt: skip
    return gravou


# --- Painel (gestor) ------------------------------------------------------------------------


class UnidadeError(ValueError):
    def __init__(self, codigo: str) -> None:
        super().__init__(codigo)
        self.codigo = codigo


@dataclass(frozen=True)
class LinhaUnidade:
    id: uuid.UUID
    nome_interno: str
    property_ref: str | None
    token: str
    ativo: bool
    campos: uq.CamposPublicos


def _campos(keyring: Keyring, u: Unidade) -> uq.CamposPublicos:
    return uq.CamposPublicos.model_construct(
        wifi_ssid=u.wifi_ssid or "", wifi_senha=_senha(keyring, u), checkout=u.checkout or "",
        regras=tuple(u.regras_json or ()), telefone_recepcao=u.telefone_recepcao or "",
    )  # fmt: skip


async def listar_unidades(
    session: AsyncSession, keyring: Keyring, tenant_id: uuid.UUID
) -> list[LinhaUnidade]:
    rows = await session.scalars(
        select(Unidade).where(Unidade.tenant_id == tenant_id).order_by(Unidade.nome_interno)
    )
    return [
        LinhaUnidade(u.id, u.nome_interno, u.property_ref, u.token, u.ativo, _campos(keyring, u))
        for u in rows
    ]


def validar_campos(dados: dict[str, Any]) -> uq.CamposPublicos:
    try:
        return uq.CamposPublicos.model_validate(dados)
    except ValidationError as exc:
        raise UnidadeError(uq.codigo_erro(exc)) from exc


def _aplicar(keyring: Keyring, u: Unidade, campos: uq.CamposPublicos) -> None:
    u.wifi_ssid = campos.wifi_ssid or None
    u.wifi_senha_enc = (
        keyring.encrypt(campos.wifi_senha, context=contexto_wifi(u.id))
        if campos.wifi_senha
        else None
    )
    u.checkout = campos.checkout or None
    u.regras_json = list(campos.regras)
    u.telefone_recepcao = campos.telefone_recepcao or None


async def _id_de_placement_livre(session: AsyncSession) -> uuid.UUID:
    """O `placement_id` (12 hex) vira rota global (D136): sorteia de novo se já estiver em uso."""
    while True:
        candidato = uuid.uuid4()
        usado = await session.scalar(
            select(TenantRoute.id).where(
                TenantRoute.channel == PLACEMENT_CHANNEL,
                TenantRoute.external_id == curadoria.placement_id(candidato),
            )
        )
        if usado is None:
            return candidato


async def criar_unidade(
    session: AsyncSession, tenant_id: uuid.UUID, nome: str, property_ref: str | None
) -> Unidade:
    nome = nome.strip()
    if not 2 <= len(nome) <= 60:  # noqa: PLR2004 - coluna nome_interno
        raise UnidadeError("nome_invalido")
    ref = (property_ref or "").strip().upper() or None
    if ref is not None and not re.fullmatch(r"[A-Z0-9][A-Z0-9_-]{0,19}", ref):
        raise UnidadeError("ref_invalida")
    unidade = Unidade(
        id=await _id_de_placement_livre(session), tenant_id=tenant_id, nome_interno=nome,
        property_ref=ref, token=uq.novo_token(), regras_json=[],
    )  # fmt: skip
    session.add(unidade)
    session.add(
        TenantRoute(
            channel=PLACEMENT_CHANNEL, external_id=curadoria.placement_id(unidade.id),
            tenant_id=tenant_id,
        )
    )  # fmt: skip
    return unidade


async def atualizar_unidade(
    session: AsyncSession, keyring: Keyring, tenant_id: uuid.UUID, unidade_id: uuid.UUID,
    campos: uq.CamposPublicos, *, ativo: bool,
) -> None:  # fmt: skip
    u = await session.get(Unidade, unidade_id)
    if u is None or u.tenant_id != tenant_id:
        raise LookupError("unidade")
    _aplicar(keyring, u, campos)
    u.ativo = ativo


def validar_parceiro(dados: dict[str, Any]) -> curadoria.DadosParceiro:
    try:
        return curadoria.DadosParceiro.model_validate(dados)
    except ValidationError as exc:
        texto = str(exc)
        codigo = next(
            (c for c in ("faixa_invertida", "whatsapp_invalido", "texto_bloqueado") if c in texto),
            "parceiro_invalido",
        )
        raise UnidadeError(codigo) from exc


@dataclass(frozen=True)
class IcalParceiro:
    """Mudança do link iCal no formulário: `url` novo (já conferido) ou `remover`."""

    url: str = ""
    dica: str = ""
    remover: bool = False


async def _novo_vinculo(session: AsyncSession, tenant_id: uuid.UUID) -> PartnerCuratedLink:
    linhas = (await session.execute(select(PartnerCuratedLink.id, PartnerCuratedLink.numero))).all()
    if len(linhas) >= curadoria.MAX_PARCEIROS:
        raise UnidadeError("parceiros_demais")
    numero = curadoria.numero_livre(n for _, n in linhas)
    if numero is None:
        raise UnidadeError("parceiros_demais")
    prefixos = {i.hex[:8] for i, _ in linhas}
    novo = uuid.uuid4()
    while novo.hex[:8] in prefixos:  # o prefixo vai na origem assinada: único na hospedagem
        novo = uuid.uuid4()
    row = PartnerCuratedLink(id=novo, tenant_id=tenant_id, numero=numero)
    session.add(row)
    return row


def _aplicar_ical(keyring: Keyring, row: PartnerCuratedLink, ical: IcalParceiro | None) -> None:
    if ical is None:
        return
    if ical.remover:
        row.ical_url_enc = row.ical_url_hint = None
    elif ical.url:
        row.ical_url_enc = keyring.encrypt(ical.url, context=contexto_ical(row.id))
        row.ical_url_hint = ical.dica[:80]
    else:
        return
    row.ical_last_attempt_at = row.ical_last_success_at = None
    row.ical_consecutive_failures = 0


async def salvar_parceiro(
    session: AsyncSession, tenant_id: uuid.UUID, dados: curadoria.DadosParceiro,
    vinculo_id: uuid.UUID | None, *, active: bool, retomar: bool = False,
    keyring: Keyring | None = None, ical: IcalParceiro | None = None,
) -> PartnerCuratedLink:  # fmt: skip
    """Grava o vínculo. `retomar`: o gestor tira a pausa automática de SLA (zera a sequência)."""
    if vinculo_id is None:
        row = await _novo_vinculo(session, tenant_id)
    else:
        found = await session.get(PartnerCuratedLink, vinculo_id)
        if found is None or found.tenant_id != tenant_id:
            raise LookupError("parceiro")
        row = found
    row.nome, row.descricao, row.condicao = dados.nome, dados.descricao, dados.condicao
    row.tags = tags_json(dados.tags)
    row.faixa_min_cents, row.faixa_max_cents = dados.faixa_min_cents, dados.faixa_max_cents
    row.whatsapp, row.ordem = dados.whatsapp, dados.ordem
    row.sla_miss_threshold = dados.sla_miss_threshold
    row.handoff_mode = dados.handoff_mode.value
    row.active = active
    if retomar:
        row.missed_handoffs_streak, row.sla_auto_paused = 0, False
    if keyring is not None:
        _aplicar_ical(keyring, row, ical)
    return row


async def listar_parceiros(
    session: AsyncSession, tenant_id: uuid.UUID
) -> Sequence[PartnerCuratedLink]:
    return list(
        await session.scalars(
            select(PartnerCuratedLink)
            .where(PartnerCuratedLink.tenant_id == tenant_id)
            .order_by(PartnerCuratedLink.numero)
        )
    )
