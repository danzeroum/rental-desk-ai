"""Kit Físico (D131): pedido, seleção com débito atômico, trava, lote avulso, pareamento e PDFs.

Tudo no tenant da imobiliária dona do kit, sob `tenant_session` (RLS). A cota vem do catálogo
comercial pelo plano que a operação ativou (`tenant.plano_tier`); test-drive nunca tem kit.

- **Débito atômico:** marcar/desmarcar um imóvel é um único `UPDATE ... WHERE status='rascunho'
  AND quantidade_selecionada < cota_total AND NOT refs_json ? :ref`. Dois cliques simultâneos não
  passam da cota nem duplicam a REF (o `CHECK` do banco é a última barreira).
- **Trava:** confirmar é outro `UPDATE` condicional (`rascunho` → `confirmado`); o segundo
  clique não acha a linha e recebe "já confirmado". Na confirmação nascem os adesivos numerados
  já pareados e o envelope segue na fila "Expedição Correios".
- **Livro de decisões:** só `KIT_FISICO_PEDIDO_CRIADO` e `KIT_FISICO_LOTE_GERADO`, anônimos.
"""

from __future__ import annotations

import secrets
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Final

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.audit import append_audit
from app.core.rls import tenant_session
from app.domain import kit_fisico as pdf
from app.domain.comercial.catalogo import Catalogo
from app.domain.comercial.livro import registro_comercial
from app.domain.comercial.motor import Evento
from app.domain.comercial.regras_dmn import Regra, em_horario_comercial
from app.domain.divulgacao import Agency
from app.domain.expedicao import StatusExpedicao
from app.domain.kit_pedido import (
    OrigemKit,
    PedidoKitError,
    StatusKit,
    cota_liberada,
    espelho,
    sede_normalizada,
)
from app.domain.sharing import PublicListing, parse_ref
from app.models import KitAdesivo, KitExpedicao, KitFisicoOrder, Tenant
from app.workers.decision_ledger import DecisionLedgerWriter
from app.workers.divulgacao import agency
from app.workers.sharing import active_properties, active_property, public_view, storefront

LOTES_AVULSOS: Final = (10, 20)
ABERTOS: Final = (StatusKit.RASCUNHO, StatusKit.CONFIRMADO, StatusKit.NA_GRAFICA, StatusKit.ENVIADO)
MENSAGENS: Final = {
    "sem_plano": "O Kit Físico vem com os planos Carro-Chefe e Escala, depois do pagamento.",
    "cota": "A cota do plano já foi atingida. Desmarque um imóvel para escolher outro.",
    "imovel": "Esse imóvel não está no catálogo aprovado em uso.",
    "travado": "O pedido já foi confirmado e não muda mais.",
    "sede": "Confira o endereço da sede: destinatário, rua, número, bairro, cidade, UF e CEP "
    "com 8 dígitos.",
    "vazio": "Escolha ao menos um imóvel e preencha o endereço da sede antes de confirmar.",
    "avulso": "Lote avulso só de 10 ou 20 adesivos, com o endereço da sede já informado.",
    "adesivo": "Código de adesivo não encontrado nesta imobiliária.",
    "pdf": "Um imóvel do lote saiu do catálogo aprovado; ajuste antes de gerar o arquivo.",
}


def prefixo_novo() -> str:
    return secrets.token_hex(3).upper()


def cota(tenant: Tenant, catalogo: Catalogo) -> int:
    return cota_liberada(
        catalogo.kit_fisico_politica.cota(tenant.plano_tier), is_demo=tenant.is_demo
    )


async def _livro(ledger: DecisionLedgerWriter | None, tenant_id: uuid.UUID, evento: Evento,
                 now: datetime) -> None:  # fmt: skip
    if ledger is None:
        return
    await ledger.record(
        tenant_id,
        registro_comercial(
            correlation_id=str(uuid.uuid4()), evento=evento, regra=Regra.KIT,
            fora_horario=not em_horario_comercial(now),
        ),
    )  # fmt: skip


async def registrar_pedido(
    ledger: DecisionLedgerWriter, tenant_id: uuid.UUID, now: datetime
) -> None:
    """`KIT_FISICO_PEDIDO_CRIADO` anônimo (usado pelo CLI `ativar-plano`)."""
    await _livro(ledger, tenant_id, Evento.KIT_PEDIDO_CRIADO, now)


# --- Leitura para a tela ------------------------------------------------------------------------


@dataclass(frozen=True)
class Imovel:
    ref: str
    titulo: str
    bairro: str | None


@dataclass(frozen=True)
class TelaKit:
    cota: int
    plano: str | None
    pedido: KitFisicoOrder | None
    expedicao: KitExpedicao | None
    imoveis: list[Imovel]
    avulsos: list[KitFisicoOrder]
    para_parear: list[KitAdesivo]
    sede_padrao: dict[str, Any] | None
    envelopes_avulsos: dict[uuid.UUID, str]
    """Etapa do envelope de cada lote avulso (o avulso só segue depois do pagamento)."""


async def _pedido_principal(session: AsyncSession) -> KitFisicoOrder | None:
    query = (
        select(KitFisicoOrder)
        .where(
            KitFisicoOrder.origem == OrigemKit.PLANO, KitFisicoOrder.status != StatusKit.CANCELADO
        )
        .order_by(KitFisicoOrder.created_at.desc())
        .limit(1)
    )
    row: KitFisicoOrder | None = await session.scalar(query)
    return row


async def _sede_conhecida(session: AsyncSession) -> dict[str, Any] | None:
    query = (
        select(KitFisicoOrder.destino_sede_json)
        .where(KitFisicoOrder.destino_sede_json.is_not(None))
        .order_by(KitFisicoOrder.updated_at.desc())
        .limit(1)
    )
    sede: dict[str, Any] | None = await session.scalar(query)
    return sede


async def tela(session: AsyncSession, tenant: Tenant, catalogo: Catalogo) -> TelaKit:
    pedido = await _pedido_principal(session)
    expedicao = None
    if pedido is not None:
        expedicao = await session.scalar(
            select(KitExpedicao).where(KitExpedicao.kit_order_id == pedido.id).limit(1)
        )
    imoveis = [
        Imovel(p.code, p.title, p.neighborhood) for p in await active_properties(session, tenant)
    ]
    avulsos = list(await session.scalars(
        select(KitFisicoOrder).where(KitFisicoOrder.origem == OrigemKit.AVULSO)
        .order_by(KitFisicoOrder.created_at.desc()).limit(20)
    ))  # fmt: skip
    para_parear = list(await session.scalars(
        select(KitAdesivo).where(KitAdesivo.property_ref.is_(None)).order_by(KitAdesivo.codigo)
        .limit(200)
    ))  # fmt: skip
    envelopes: dict[uuid.UUID, str] = {}
    if avulsos:
        linhas = await session.execute(
            select(KitExpedicao.kit_order_id, KitExpedicao.status)
            .where(KitExpedicao.kit_order_id.in_([a.id for a in avulsos]))
        )  # fmt: skip
        envelopes = {pedido_id: status for pedido_id, status in linhas if pedido_id}
    return TelaKit(
        cota(tenant, catalogo), tenant.plano_tier, pedido, expedicao, imoveis, avulsos,
        para_parear, await _sede_conhecida(session), envelopes,
    )  # fmt: skip


# --- Criação (operação) -------------------------------------------------------------------------


async def criar_pedido_do_plano(
    session: AsyncSession, tenant: Tenant, catalogo: Catalogo, *, now: datetime
) -> KitFisicoOrder | None:
    """Chamado por `ativar-plano` (operação): rascunho com a cota congelada + envelope
    `pago_aguardando_selecao`. Plano sem kit ou test-drive: nada é criado. Idempotente."""
    total = cota(tenant, catalogo)
    if total == 0:
        return None
    existente = await _pedido_principal(session)
    if existente is not None and existente.status == StatusKit.RASCUNHO:
        return existente
    pedido = KitFisicoOrder(
        tenant_id=tenant.id, origem=OrigemKit.PLANO.value, plano_tier=tenant.plano_tier,
        cota_total=total, prefixo=prefixo_novo(), refs_json=[],
    )  # fmt: skip
    session.add(pedido)
    await session.flush()
    session.add(KitExpedicao(
        tenant_id=tenant.id, kit_order_id=pedido.id,
        status=StatusExpedicao.PAGO_AGUARDANDO_SELECAO.value, updated_at=now,
    ))  # fmt: skip
    await append_audit(
        session, tenant_id=tenant.id, event_type="kit_fisico_pedido_criado",
        payload={"pedido": str(pedido.id), "origem": "plano", "cota": total},
    )  # fmt: skip
    return pedido


# --- Atos do painel -----------------------------------------------------------------------------


@dataclass
class PainelKit:
    sessions: async_sessionmaker[AsyncSession]
    tenant_id: uuid.UUID
    user_id: uuid.UUID
    now: datetime
    ledger: DecisionLedgerWriter | None = None

    def _db(self) -> Any:
        return tenant_session(self.sessions, self.tenant_id, user_id=self.user_id)

    async def marcar(self, pedido_id: uuid.UUID, ref: str, *, incluir: bool) -> None:
        codigo = parse_ref(ref)
        async with self._db() as session:
            tenant = await session.get(Tenant, self.tenant_id)
            if (
                codigo is None
                or tenant is None
                or await active_property(session, tenant, codigo) is None
            ):
                raise PedidoKitError("imovel")
            alvo = KitFisicoOrder.id == pedido_id
            rascunho = KitFisicoOrder.status == StatusKit.RASCUNHO
            tem = KitFisicoOrder.refs_json.has_key(codigo)
            if incluir:
                stmt = update(KitFisicoOrder).where(
                    alvo, rascunho, ~tem,
                    KitFisicoOrder.quantidade_selecionada < KitFisicoOrder.cota_total,
                ).values(
                    refs_json=KitFisicoOrder.refs_json.op("||")(func.jsonb_build_array(codigo)),
                    quantidade_selecionada=KitFisicoOrder.quantidade_selecionada + 1,
                    updated_at=self.now,
                )  # fmt: skip
            else:
                stmt = update(KitFisicoOrder).where(alvo, rascunho, tem).values(
                    refs_json=KitFisicoOrder.refs_json.op("-")(codigo),
                    quantidade_selecionada=KitFisicoOrder.quantidade_selecionada - 1,
                    updated_at=self.now,
                )  # fmt: skip
            mudou = (await session.execute(stmt.returning(KitFisicoOrder.id))).first()
            if mudou is None:
                await self._por_que_nao(session, pedido_id, incluir=incluir)

    @staticmethod
    async def _por_que_nao(session: AsyncSession, pedido_id: uuid.UUID, *, incluir: bool) -> None:
        pedido = await session.get(KitFisicoOrder, pedido_id)
        if pedido is None:
            raise LookupError("pedido não encontrado")
        if pedido.status != StatusKit.RASCUNHO:
            raise PedidoKitError("travado")
        if incluir and pedido.quantidade_selecionada >= pedido.cota_total:
            raise PedidoKitError("cota")
        # REF já marcada (inclusão) ou já desmarcada (remoção): nada a fazer, sem erro.

    async def salvar_sede(self, pedido_id: uuid.UUID, dados: Mapping[str, object]) -> None:
        sede = sede_normalizada(dados)
        async with self._db() as session:
            feito = (await session.execute(
                update(KitFisicoOrder)
                .where(KitFisicoOrder.id == pedido_id, KitFisicoOrder.status == StatusKit.RASCUNHO)
                .values(destino_sede_json=sede, updated_at=self.now)
                .returning(KitFisicoOrder.id)
            )).first()  # fmt: skip
            if feito is None:
                await self._por_que_nao(session, pedido_id, incluir=False)
                raise PedidoKitError("travado")

    async def confirmar(self, pedido_id: uuid.UUID) -> None:
        """Trava: um só `UPDATE` condicional; o segundo clique recebe `travado`."""
        async with self._db() as session:
            row = (await session.execute(
                update(KitFisicoOrder)
                .where(
                    KitFisicoOrder.id == pedido_id, KitFisicoOrder.status == StatusKit.RASCUNHO,
                    KitFisicoOrder.quantidade_selecionada > 0,
                    KitFisicoOrder.destino_sede_json.is_not(None),
                )
                .values(status=StatusKit.CONFIRMADO.value, confirmed_at=self.now,
                        confirmed_by=self.user_id, updated_at=self.now)
                .returning(KitFisicoOrder.prefixo, KitFisicoOrder.refs_json)
            )).first()  # fmt: skip
            if row is None:
                pedido = await session.get(KitFisicoOrder, pedido_id)
                if pedido is None:
                    raise LookupError("pedido não encontrado")
                raise PedidoKitError("travado" if pedido.status != StatusKit.RASCUNHO else "vazio")
            prefixo, refs = row
            self._adesivos(session, pedido_id, prefixo, list(refs))
            await self._garantir_envelope(
                session, pedido_id, StatusExpedicao.PAGO_AGUARDANDO_SELECAO
            )
            await append_audit(
                session, tenant_id=self.tenant_id, event_type="kit_fisico_confirmado",
                payload={"pedido": str(pedido_id), "quantidade": len(refs),
                         "by": str(self.user_id)},
            )  # fmt: skip

    def _adesivos(self, session: AsyncSession, pedido_id: uuid.UUID, prefixo: str,
                  refs: Sequence[str | None]) -> None:  # fmt: skip
        for numero, ref in enumerate(refs, start=1):
            session.add(KitAdesivo(
                tenant_id=self.tenant_id, kit_order_id=pedido_id,
                codigo=pdf.codigo_adesivo(prefixo, numero), property_ref=ref,
                pareado_em=self.now if ref else None, pareado_por=self.user_id if ref else None,
            ))  # fmt: skip

    async def _garantir_envelope(self, session: AsyncSession, pedido_id: uuid.UUID,
                                 inicial: StatusExpedicao) -> None:  # fmt: skip
        existe = await session.scalar(
            select(KitExpedicao.id).where(KitExpedicao.kit_order_id == pedido_id).limit(1)
        )
        if existe is None:
            session.add(KitExpedicao(tenant_id=self.tenant_id, kit_order_id=pedido_id,
                                     status=inicial.value, updated_at=self.now))  # fmt: skip

    async def pedir_avulso(self, quantidade: int, catalogo: Catalogo) -> uuid.UUID:
        """Lote avulso (+10/+20) para plano com kit: adesivos em branco, numerados, pareáveis.
        O envelope começa em `aguardando_pagamento` até a operação confirmar o pagamento."""
        if (
            quantidade not in LOTES_AVULSOS
            or quantidade not in catalogo.kit_fisico_politica.lotes_avulsos
        ):
            raise PedidoKitError("avulso")
        async with self._db() as session:
            tenant = await session.get(Tenant, self.tenant_id)
            if tenant is None or cota(tenant, catalogo) == 0:
                raise PedidoKitError("sem_plano")
            sede = await _sede_conhecida(session)
            if sede is None:
                raise PedidoKitError("avulso")
            pedido = KitFisicoOrder(
                tenant_id=self.tenant_id, origem=OrigemKit.AVULSO.value,
                plano_tier=tenant.plano_tier, cota_total=quantidade,
                quantidade_selecionada=quantidade, status=StatusKit.CONFIRMADO.value,
                prefixo=prefixo_novo(), destino_sede_json=sede, refs_json=[],
                confirmed_at=self.now, confirmed_by=self.user_id,
            )  # fmt: skip
            session.add(pedido)
            await session.flush()
            self._adesivos(session, pedido.id, pedido.prefixo, [None] * quantidade)
            await self._garantir_envelope(session, pedido.id, StatusExpedicao.AGUARDANDO_PAGAMENTO)
            await append_audit(
                session, tenant_id=self.tenant_id, event_type="kit_fisico_pedido_criado",
                payload={"pedido": str(pedido.id), "origem": "avulso", "cota": quantidade},
            )  # fmt: skip
            pedido_id = pedido.id
        await _livro(self.ledger, self.tenant_id, Evento.KIT_PEDIDO_CRIADO, self.now)
        return pedido_id

    async def parear(self, codigo: str, ref: str) -> None:
        alvo = parse_ref(ref)
        async with self._db() as session:
            tenant = await session.get(Tenant, self.tenant_id)
            if (
                alvo is None
                or tenant is None
                or await active_property(session, tenant, alvo) is None
            ):
                raise PedidoKitError("imovel")
            feito = (await session.execute(
                update(KitAdesivo).where(KitAdesivo.codigo == codigo.strip().upper()[:10])
                .values(property_ref=alvo, pareado_em=self.now, pareado_por=self.user_id,
                        updated_at=self.now)
                .returning(KitAdesivo.id)
            )).first()  # fmt: skip
            if feito is None:
                raise PedidoKitError("adesivo")
            await append_audit(
                session, tenant_id=self.tenant_id, event_type="kit_adesivo_pareado",
                payload={"adesivo": str(feito[0]), "by": str(self.user_id)},
            )  # fmt: skip


# --- Arquivos para a gráfica (operação) ---------------------------------------------------------


@dataclass(frozen=True)
class Arquivo:
    nome: str
    conteudo: bytes


async def _lote(session: AsyncSession, tenant: Tenant, pedido: KitFisicoOrder, dono: Agency,
                today: date) -> tuple[list[pdf.Adesivo], list[Any]]:  # fmt: skip
    if pedido.origem == OrigemKit.AVULSO:
        return pdf.adesivos_avulsos(dono, pedido.prefixo, pedido.cota_total), []
    store = await storefront(session, tenant)
    itens: list[tuple[PublicListing, Any]] = []
    for ref in pedido.refs_json:
        prop = await active_property(session, tenant, ref)
        if prop is None:
            raise PedidoKitError("pdf")
        itens.append((await public_view(session, tenant, store, prop, today), prop))
    return pdf.adesivos_do_lote(itens, dono, pedido.prefixo), [p for _, p in itens]


async def gerar_arquivo(
    sessions: async_sessionmaker[AsyncSession], *, tenant_id: uuid.UUID, user_id: uuid.UUID,
    pedido_id: uuid.UUID, tipo: str, origin: str, now: datetime, today: date,
    ledger: DecisionLedgerWriter | None,
) -> Arquivo:  # fmt: skip
    """PDF do lote (`lote`) ou romaneio A4 (`romaneio`), só de pedido já confirmado."""
    async with tenant_session(sessions, tenant_id, user_id=user_id) as session:
        tenant = await session.get(Tenant, tenant_id)
        pedido = await session.get(KitFisicoOrder, pedido_id)
        if (
            tenant is None
            or pedido is None
            or pedido.status in (StatusKit.RASCUNHO, StatusKit.CANCELADO)
        ):
            raise LookupError("pedido não encontrado ou ainda em rascunho")
        dono = agency(await storefront(session, tenant), origin)
        adesivos, props = await _lote(session, tenant, pedido, dono, today)
        if tipo == "romaneio":
            cab = pdf.CabecalhoRomaneio(dono.name, pedido.prefixo, today.strftime("%d/%m/%Y"))
            arquivo = Arquivo(
                f"romaneio-{pedido.prefixo}.pdf", pdf.gerar_romaneio(cab, adesivos, props)
            )
        else:
            arquivo = Arquivo(f"lote-{pedido.prefixo}.pdf", pdf.gerar_lote(adesivos))
        await append_audit(
            session, tenant_id=tenant_id, event_type="kit_lote_gerado",
            payload={"pedido": str(pedido_id), "tipo": tipo, "by": str(user_id)},
        )  # fmt: skip
    await _livro(ledger, tenant_id, Evento.KIT_LOTE_GERADO, now)
    return arquivo


# --- Espelho da expedição -----------------------------------------------------------------------


async def sincronizar_kit(
    session: AsyncSession, envelope: KitExpedicao, status: StatusExpedicao, now: datetime
) -> None:
    """Gancho de `expedicao.atualizar`: a etapa do envelope move o pedido (mesma transação)."""
    novo = espelho(status)
    if envelope.kit_order_id is None or novo is None:
        return
    await session.execute(
        update(KitFisicoOrder)
        .where(
            KitFisicoOrder.id == envelope.kit_order_id,
            KitFisicoOrder.status.in_([s.value for s in ABERTOS if s != StatusKit.RASCUNHO]),
        )
        .values(status=novo.value, updated_at=now)
    )


async def adesivo_publico(session: AsyncSession, codigo: str) -> str | None:
    """REF pareada ao código (página pública `/a/...`); `None` = adesivo sem par (fallback
    DMN-04). Código que esta imobiliária não emitiu → `LookupError` (o mesmo 404 público)."""
    row = (await session.execute(
        select(KitAdesivo.property_ref).where(KitAdesivo.codigo == codigo).limit(1)
    )).first()  # fmt: skip
    if row is None:
        raise LookupError("adesivo não encontrado")
    ref: str | None = row[0]
    return ref


__all__ = [
    "MENSAGENS",
    "Arquivo",
    "PainelKit",
    "TelaKit",
    "adesivo_publico",
    "cota",
    "criar_pedido_do_plano",
    "gerar_arquivo",
    "registrar_pedido",
    "sincronizar_kit",
    "tela",
]
