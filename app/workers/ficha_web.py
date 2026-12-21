"""Ficha Web com fotos (D137, PR-C1): leitura pública, conferência da foto e painel do gestor.

- **Leitura pública** (`extras_da_ficha`): roda dentro da `tenant_session` da Tela-Ponte, já
  com o imóvel ativo do catálogo aprovado em mãos. Com o modo `off` devolve `None` e a página
  fica exatamente como a D129.
- **Foto pública** (`sharing.foto_publica`, junto da Tela-Ponte): slug → imobiliária pela
  rota global; o resto sob RLS e filtro por `tenant_id`. Só serve se a imobiliária está em
  serviço, o modo tem galeria, o imóvel está no catálogo ativo aprovado e o hash é de uma
  foto **daquele** imóvel. Qualquer falha devolve `None` (404 igual para todos os casos).
- **Painel** (`FichaFotos`): enviar, legendar, reordenar e apagar, só pelo gestor (a rota
  confere o papel). Cada mudança grava `audit_log` sem conteúdo de imagem nem legenda.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.ficha_storage import FichaFotoStorage, foto_key
from app.core.audit import append_audit
from app.core.logging import get_logger
from app.domain import ficha_frescor, ficha_midia, ficha_web
from app.domain.catalog import PropertyData
from app.domain.modality import Modality
from app.models import CalendarFeed, PropertyPhoto, Tenant

log = get_logger(__name__)


class FotoRecusadaError(ValueError):
    """Pedido do painel recusado; `codigo` é a chave de `ficha_midia.ERROS`."""

    def __init__(self, codigo: str) -> None:
        super().__init__(codigo)
        self.codigo = codigo


@dataclass(frozen=True)
class FotoPublica:
    posicao: int
    webp: str
    jpg: str
    largura: int
    altura: int
    legenda: str | None


@dataclass(frozen=True)
class FichaExtra:
    modo: ficha_web.ModoFicha
    fotos: tuple[FotoPublica, ...]
    agenda: ficha_frescor.Agenda | None
    og_path: str | None


def caminho(slug: str, code: str, hash_: str, extensao: str) -> str:
    return f"/m/{slug}/{code}/{hash_}.{extensao}"


async def fotos_do_imovel(
    session: AsyncSession, tenant_id: uuid.UUID, code: str
) -> list[PropertyPhoto]:
    rows = await session.scalars(
        select(PropertyPhoto)
        .where(PropertyPhoto.tenant_id == tenant_id, PropertyPhoto.property_code == code)
        .order_by(PropertyPhoto.position)
    )
    return list(rows)


async def agenda_do_imovel(
    session: AsyncSession, tenant: Tenant, prop: PropertyData, now: datetime
) -> ficha_frescor.Agenda | None:
    """DMN-07 por anúncio; `None` para venda/locação anual (sem agenda por data)."""
    if not prop.offers(Modality.TEMPORADA):
        return None
    feeds = await session.scalars(
        select(CalendarFeed.last_success_at).where(
            CalendarFeed.tenant_id == tenant.id, CalendarFeed.property_code == prop.code
        )
    )
    leitura = ficha_frescor.leitura_congelada(list(feeds), tenant.availability_updated_at)
    return ficha_frescor.avaliar(leitura, now)


async def extras_da_ficha(
    session: AsyncSession, tenant: Tenant, prop: PropertyData, now: datetime
) -> FichaExtra | None:
    modo = ficha_web.parse(tenant.ficha_web)
    if not ficha_web.com_galeria(modo):
        return None
    rows = await fotos_do_imovel(session, tenant.id, prop.code)
    fotos = tuple(
        FotoPublica(
            posicao=r.position,
            webp=caminho(tenant.slug, prop.code, r.webp_hash, "webp"),
            jpg=caminho(tenant.slug, prop.code, r.jpg_hash, "jpg"),
            largura=r.width,
            altura=r.height,
            legenda=r.caption,
        )
        for r in rows
    )
    og = caminho(tenant.slug, prop.code, rows[0].og_hash, "jpg") if rows else None
    agenda = await agenda_do_imovel(session, tenant, prop, now)
    return FichaExtra(modo=modo, fotos=fotos, agenda=agenda, og_path=og)


@dataclass
class FichaFotos:
    """Operações do gestor no painel (a rota já conferiu papel, CSRF e imobiliária)."""

    storage: FichaFotoStorage

    async def adicionar(
        self,
        session: AsyncSession,
        *,
        tenant_id: uuid.UUID,
        prop: PropertyData,
        content: bytes,
        legenda: str,
        user_id: uuid.UUID | None,
    ) -> PropertyPhoto:
        if (problema := ficha_midia.legenda_problema(legenda, prop)) is not None:
            raise FotoRecusadaError(problema)
        atuais = await self._travar(session, tenant_id, prop.code)
        if not ficha_midia.cabe_mais(len(atuais)):
            raise FotoRecusadaError("limite")
        foto = ficha_midia.processar(content)  # MediaRejectedError sobe para a rota
        for arquivo, ext in ((foto.webp, "webp"), (foto.jpg, "jpg"), (foto.og, "jpg")):
            chave = foto_key(tenant_id, arquivo.hash, ext)
            await self.storage.save(tenant_id, chave, arquivo.content)
        row = PropertyPhoto(
            tenant_id=tenant_id, property_code=prop.code, position=len(atuais) + 1,
            caption=legenda.strip() or None, webp_hash=foto.webp.hash, jpg_hash=foto.jpg.hash,
            og_hash=foto.og.hash, width=foto.webp.largura, height=foto.webp.altura,
            created_by=user_id,
        )  # fmt: skip
        session.add(row)
        await session.flush()
        await self._auditar(
            session, tenant_id, prop.code, acao="adicionada", posicao=row.position, user_id=user_id
        )
        return row

    async def legendar(
        self,
        session: AsyncSession,
        *,
        tenant_id: uuid.UUID,
        prop: PropertyData,
        foto_id: uuid.UUID,
        legenda: str,
        user_id: uuid.UUID | None,
    ) -> None:
        if (problema := ficha_midia.legenda_problema(legenda, prop)) is not None:
            raise FotoRecusadaError(problema)
        row = await self._foto(session, tenant_id, prop.code, foto_id)
        row.caption = legenda.strip() or None
        await self._auditar(
            session, tenant_id, prop.code, acao="legenda", posicao=row.position, user_id=user_id
        )

    async def mover(
        self,
        session: AsyncSession,
        *,
        tenant_id: uuid.UUID,
        code: str,
        foto_id: uuid.UUID,
        passo: int,
        user_id: uuid.UUID | None,
    ) -> None:
        atuais = await self._travar(session, tenant_id, code)
        ids = [str(r.id) for r in atuais]
        nova = ficha_midia.mover(ids, str(foto_id), passo)
        if nova == ids:
            return
        await self._renumerar(session, atuais, nova)
        await self._auditar(
            session,
            tenant_id,
            code,
            acao="ordem",
            posicao=nova.index(str(foto_id)) + 1,
            user_id=user_id,
        )

    async def apagar(
        self,
        session: AsyncSession,
        *,
        tenant_id: uuid.UUID,
        code: str,
        foto_id: uuid.UUID,
        user_id: uuid.UUID | None,
    ) -> None:
        atuais = await self._travar(session, tenant_id, code)
        alvo = next((r for r in atuais if r.id == foto_id), None)
        if alvo is None:
            raise FotoRecusadaError("nao_encontrada")
        hashes = alvo.hashes()
        await session.delete(alvo)
        await session.flush()
        restantes = [r for r in atuais if r.id != foto_id]
        await self._renumerar(session, restantes, [str(r.id) for r in restantes])
        await self._auditar(
            session, tenant_id, code, acao="apagada", posicao=alvo.position, user_id=user_id
        )
        await self._apagar_arquivos(session, tenant_id, hashes)

    async def _travar(
        self, session: AsyncSession, tenant_id: uuid.UUID, code: str
    ) -> list[PropertyPhoto]:
        """As fotos do imóvel com `FOR UPDATE`: dois envios ao mesmo tempo não passam de 8."""
        rows = await session.scalars(
            select(PropertyPhoto)
            .where(PropertyPhoto.tenant_id == tenant_id, PropertyPhoto.property_code == code)
            .order_by(PropertyPhoto.position)
            .with_for_update()
        )
        return list(rows)

    async def _foto(
        self, session: AsyncSession, tenant_id: uuid.UUID, code: str, foto_id: uuid.UUID
    ) -> PropertyPhoto:
        row = await session.scalar(
            select(PropertyPhoto).where(
                PropertyPhoto.tenant_id == tenant_id,
                PropertyPhoto.property_code == code,
                PropertyPhoto.id == foto_id,
            )
        )
        if row is None:
            raise FotoRecusadaError("nao_encontrada")
        return row

    async def _renumerar(
        self, session: AsyncSession, rows: list[PropertyPhoto], ordem: list[str]
    ) -> None:
        """Posição 1..n na ordem pedida (a unicidade é conferida só no fim da transação)."""
        por_id = {str(r.id): r for r in rows}
        for posicao, foto_id in enumerate(ordem, start=1):
            await session.execute(
                update(PropertyPhoto)
                .where(PropertyPhoto.id == por_id[foto_id].id)
                .values(position=posicao)
            )

    async def _apagar_arquivos(
        self, session: AsyncSession, tenant_id: uuid.UUID, hashes: tuple[str, str, str]
    ) -> None:
        """Apaga do disco só o arquivo que nenhuma outra foto da imobiliária usa."""
        webp, jpg, og = hashes
        for hash_, ext, coluna in (
            (webp, "webp", PropertyPhoto.webp_hash),
            (jpg, "jpg", PropertyPhoto.jpg_hash),
            (og, "jpg", PropertyPhoto.og_hash),
        ):
            em_uso = await session.scalar(
                select(func.count()).where(PropertyPhoto.tenant_id == tenant_id, coluna == hash_)
            )
            if not em_uso:
                await self.storage.delete(tenant_id, foto_key(tenant_id, hash_, ext))

    async def _auditar(
        self,
        session: AsyncSession,
        tenant_id: uuid.UUID,
        code: str,
        *,
        acao: str,
        posicao: int,
        user_id: uuid.UUID | None,
    ) -> None:
        await append_audit(
            session, tenant_id=tenant_id, event_type="ficha_photo_changed",
            payload={"ref": code, "acao": acao, "posicao": posicao,
                     "user_id": str(user_id) if user_id else None},
        )  # fmt: skip
        log.info("ficha_foto", acao=acao, posicao=posicao)
