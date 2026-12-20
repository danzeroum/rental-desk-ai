"""Kit Físico em lote (D131) ponta a ponta, contra o banco real.

Ativação do plano pelo CLI da operação, débito atômico da cota sob cliques simultâneos, trava do
rascunho, isolamento entre imobiliárias (RLS), lote avulso com adesivos em branco, pareamento e a
página pública do adesivo com fallback, arquivos da gráfica só para a operação e sem endereço de
imóvel (D101), espelho do envelope na etapa do pedido e retenção do endereço da sede. Endereços,
CEPs e nomes são sintéticos.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import Iterator
from datetime import timedelta
from types import SimpleNamespace
from typing import Any, cast

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.cli import CliError, ativar_plano
from app.core.config import Settings
from app.core.crypto import Keyring
from app.core.rls import global_session, tenant_session
from app.domain import kit_fisico as pdf
from app.domain.kit_pedido import PedidoKitError
from app.models import (
    AuditLog,
    DecisionLedger,
    KitAdesivo,
    KitExpedicao,
    KitFisicoOrder,
    Property,
    Tenant,
    TenantRoute,
)
from app.models.enums import MemberRole
from app.onboarding import SLUG_CHANNEL
from app.web.auth import AuthService
from app.workers import expedicao, kit_fisico
from app.workers.comercial import carregar_catalogo
from app.workers.decision_ledger import DecisionLedgerWriter
from app.workers.retention import anonymize_tenant
from tests.conftest import TEST_DATABASE_OPS_URL, make_settings
from tests.integration.panel_client import PanelClient, panel_client
from tests.integration.test_comercial import _eventos, _membro, _usuario
from tests.integration.test_pipeline import NOW, keyring, redis, setup_tenant

pytestmark = pytest.mark.integration
Sessions = async_sessionmaker[AsyncSession]
__all__ = ["keyring", "redis"]  # fixtures reaproveitadas do teste do pipeline

SEDE = {
    "destinatario": "Recepção da Imobiliária Fictícia",
    "logradouro": "Avenida das Gaivotas Fictícias",
    "numero": "500",
    "complemento": "sala 2",
    "bairro": "Centro",
    "cidade": "Cidade Exemplo",
    "uf": "SC",
    "cep": "88000-000",
}
RUA_PRIVADA = "Rua dos Coqueiros Imaginários, 77"
CEP_PRIVADO = "88999-123"


@pytest.fixture
def settings() -> Settings:
    return make_settings(decision_ledger_enabled=True)


@pytest.fixture
def panel(settings: Settings) -> Iterator[PanelClient]:
    with panel_client(settings, flush=False) as client:
        yield client


def _servico(app: Sessions) -> AuthService:
    """`ativar_plano` só usa `service.db` (sessões do papel da aplicação)."""
    return cast(AuthService, SimpleNamespace(db=app))


async def _slug(app: Sessions, tenant_id: uuid.UUID) -> str:
    """O slug público, com a rota que o CLI e a página `/a/...` usam para achar a imobiliária."""
    async with tenant_session(app, tenant_id) as session:
        tenant = await session.get(Tenant, tenant_id)
        assert tenant is not None
        rota = await session.scalar(
            select(TenantRoute.id).where(
                TenantRoute.channel == SLUG_CHANNEL, TenantRoute.external_id == tenant.slug
            )
        )
        if rota is None:
            session.add(
                TenantRoute(channel=SLUG_CHANNEL, external_id=tenant.slug, tenant_id=tenant_id)
            )
        return tenant.slug


async def _refs(app: Sessions, tenant_id: uuid.UUID) -> list[str]:
    async with tenant_session(app, tenant_id) as session:
        tenant = await session.get(Tenant, tenant_id)
        assert tenant is not None
        dados = await kit_fisico.tela(session, tenant, carregar_catalogo())
    return [i.ref for i in dados.imoveis]


async def _com_plano(
    app: Sessions, ops: Sessions, keyring: Keyring, plano: str = "carro_chefe"
) -> tuple[uuid.UUID, uuid.UUID]:
    """Imobiliária com catálogo aprovado e o plano ativado pela operação (CLI)."""
    tenant_id, _ = await setup_tenant(app, ops, keyring)
    slug = await _slug(app, tenant_id)
    await ativar_plano(_servico(app), TEST_DATABASE_OPS_URL, slug, plano, None, now=NOW, livro=True)
    return tenant_id, await _pedido_id(app, tenant_id)


async def _pedido_id(app: Sessions, tenant_id: uuid.UUID) -> uuid.UUID:
    async with tenant_session(app, tenant_id) as session:
        pedido_id = await session.scalar(
            select(KitFisicoOrder.id).where(KitFisicoOrder.origem == "plano")
        )
    assert pedido_id is not None
    return pedido_id


async def _pedido(app: Sessions, tenant_id: uuid.UUID, pedido_id: uuid.UUID) -> KitFisicoOrder:
    async with tenant_session(app, tenant_id) as session:
        row = await session.get(KitFisicoOrder, pedido_id)
    assert row is not None
    return row


async def _adesivos(app: Sessions, tenant_id: uuid.UUID, pedido_id: uuid.UUID) -> list[KitAdesivo]:
    async with tenant_session(app, tenant_id) as session:
        query = (
            select(KitAdesivo)
            .where(KitAdesivo.kit_order_id == pedido_id)
            .order_by(KitAdesivo.codigo)
        )
        return list(await session.scalars(query))


async def _envelopes(
    app: Sessions, tenant_id: uuid.UUID, pedido_id: uuid.UUID
) -> list[KitExpedicao]:
    async with tenant_session(app, tenant_id) as session:
        query = select(KitExpedicao).where(KitExpedicao.kit_order_id == pedido_id)
        return list(await session.scalars(query))


def _painel(app: Sessions, tenant_id: uuid.UUID, user_id: uuid.UUID) -> kit_fisico.PainelKit:
    return kit_fisico.PainelKit(
        sessions=app, tenant_id=tenant_id, user_id=user_id, now=NOW,
        ledger=DecisionLedgerWriter(app),
    )  # fmt: skip


async def _gestor(app: Sessions, tenant_id: uuid.UUID) -> uuid.UUID:
    user_id, _ = await _usuario(app, operador=False)
    return user_id


# --- Ativação do plano pela operação ------------------------------------------------------------


async def test_ativar_plano_cria_o_rascunho_uma_vez_so(
    app_sessions: Sessions, ops_sessions: Sessions, keyring: Keyring
) -> None:
    tenant_id, _ = await setup_tenant(app_sessions, ops_sessions, keyring)
    slug = await _slug(app_sessions, tenant_id)
    service = _servico(app_sessions)
    texto = await ativar_plano(
        service, TEST_DATABASE_OPS_URL, slug, "carro_chefe", None, now=NOW, livro=True
    )
    assert "cota de 10 adesivos" in texto
    de_novo = await ativar_plano(
        service, TEST_DATABASE_OPS_URL, slug, "carro_chefe", None, now=NOW, livro=True
    )
    assert de_novo == texto  # idempotente: o mesmo rascunho

    async with tenant_session(app_sessions, tenant_id) as session:
        pedidos = list(await session.scalars(select(KitFisicoOrder)))
        tenant = await session.get(Tenant, tenant_id)
    assert len(pedidos) == 1 and tenant is not None and tenant.plano_tier == "carro_chefe"
    assert (pedidos[0].status, pedidos[0].cota_total, pedidos[0].quantidade_selecionada) == (
        "rascunho", 10, 0,
    )  # fmt: skip
    envelopes = await _envelopes(app_sessions, tenant_id, pedidos[0].id)
    assert [e.status for e in envelopes] == ["pago_aguardando_selecao"]
    assert (await _eventos(app_sessions, tenant_id)).count("KIT_FISICO_PEDIDO_CRIADO") == 2


async def test_ativar_plano_basico_test_drive_e_referencia_invalida(
    app_sessions: Sessions, ops_sessions: Sessions, keyring: Keyring
) -> None:
    service = _servico(app_sessions)
    basico, _ = await setup_tenant(app_sessions, ops_sessions, keyring)
    texto = await ativar_plano(
        service, TEST_DATABASE_OPS_URL, await _slug(app_sessions, basico), "basico", None, now=NOW
    )
    assert "sem Kit Físico" in texto
    async with tenant_session(app_sessions, basico) as session:
        assert list(await session.scalars(select(KitFisicoOrder))) == []

    demo, _ = await setup_tenant(app_sessions, ops_sessions, keyring)
    async with global_session(ops_sessions) as session:
        await session.execute(update(Tenant).where(Tenant.id == demo).values(is_demo=True))
    with pytest.raises(CliError, match="test-drive"):
        await ativar_plano(
            service, TEST_DATABASE_OPS_URL, await _slug(app_sessions, demo), "escala", None
        )
    with pytest.raises(CliError, match="referência"):
        await ativar_plano(service, TEST_DATABASE_OPS_URL, "qualquer", "escala", "sem-ponto")
    with pytest.raises(CliError, match="não encontrada"):
        await ativar_plano(service, TEST_DATABASE_OPS_URL, "nao-existe", "escala", None)


async def test_aplicacao_nao_grava_o_plano(
    app_sessions: Sessions, ops_sessions: Sessions, keyring: Keyring
) -> None:
    """Sem GRANT na coluna: só a operação grava o plano que libera a cota."""
    tenant_id, _ = await setup_tenant(app_sessions, ops_sessions, keyring)
    with pytest.raises(Exception, match="permission denied"):
        async with tenant_session(app_sessions, tenant_id) as session:
            await session.execute(
                update(Tenant).where(Tenant.id == tenant_id).values(plano_tier="escala")
            )


# --- Débito atômico e trava ---------------------------------------------------------------------


async def test_debito_atomico_sob_cliques_simultaneos(
    app_sessions: Sessions, ops_sessions: Sessions, keyring: Keyring
) -> None:
    tenant_id, pedido_id = await _com_plano(app_sessions, ops_sessions, keyring)
    async with tenant_session(app_sessions, tenant_id) as session:  # cota pequena para o limite
        await session.execute(
            update(KitFisicoOrder).where(KitFisicoOrder.id == pedido_id).values(cota_total=2)
        )
    painel = _painel(app_sessions, tenant_id, await _gestor(app_sessions, tenant_id))
    refs = await _refs(app_sessions, tenant_id)
    assert len(refs) >= 3

    duplo = await asyncio.gather(
        *(painel.marcar(pedido_id, refs[0], incluir=True) for _ in range(4)),
        return_exceptions=True,
    )
    assert all(r is None for r in duplo)  # o mesmo imóvel duas vezes não conta duas vezes
    assert (await _pedido(app_sessions, tenant_id, pedido_id)).quantidade_selecionada == 1

    corrida = await asyncio.gather(
        painel.marcar(pedido_id, refs[1], incluir=True),
        painel.marcar(pedido_id, refs[2], incluir=True),
        return_exceptions=True,
    )
    erros = [r for r in corrida if isinstance(r, PedidoKitError)]
    assert len(erros) == 1 and erros[0].codigo == "cota"
    pedido = await _pedido(app_sessions, tenant_id, pedido_id)
    assert pedido.quantidade_selecionada == 2 == len(pedido.refs_json)
    assert refs[0] in pedido.refs_json

    await painel.marcar(pedido_id, refs[0], incluir=False)
    await painel.marcar(pedido_id, refs[0], incluir=False)  # desmarcar de novo: sem efeito
    pedido = await _pedido(app_sessions, tenant_id, pedido_id)
    assert pedido.quantidade_selecionada == 1 == len(pedido.refs_json)
    with pytest.raises(PedidoKitError) as fora:
        await painel.marcar(pedido_id, "NAOEXISTE", incluir=True)
    assert fora.value.codigo == "imovel"


async def test_trava_do_rascunho_e_adesivos_pareados(
    app_sessions: Sessions, ops_sessions: Sessions, keyring: Keyring
) -> None:
    tenant_id, pedido_id = await _com_plano(app_sessions, ops_sessions, keyring)
    painel = _painel(app_sessions, tenant_id, await _gestor(app_sessions, tenant_id))
    refs = (await _refs(app_sessions, tenant_id))[:3]

    with pytest.raises(PedidoKitError) as vazio:
        await painel.confirmar(pedido_id)
    assert vazio.value.codigo == "vazio"
    for ref in refs:
        await painel.marcar(pedido_id, ref, incluir=True)
    with pytest.raises(PedidoKitError) as sem_sede:
        await painel.confirmar(pedido_id)
    assert sem_sede.value.codigo == "vazio"
    with pytest.raises(PedidoKitError) as cep:
        await painel.salvar_sede(pedido_id, {**SEDE, "cep": "123"})
    assert cep.value.codigo == "sede"
    await painel.salvar_sede(pedido_id, SEDE)

    duplo = await asyncio.gather(
        painel.confirmar(pedido_id), painel.confirmar(pedido_id), return_exceptions=True
    )
    erros = [r for r in duplo if isinstance(r, PedidoKitError)]
    assert len(erros) == 1 and erros[0].codigo == "travado"
    pedido = await _pedido(app_sessions, tenant_id, pedido_id)
    assert pedido.status == "confirmado" and pedido.confirmed_at is not None

    adesivos = await _adesivos(app_sessions, tenant_id, pedido_id)
    assert [a.codigo for a in adesivos] == [f"{pedido.prefixo}-00{n}" for n in (1, 2, 3)]
    assert [a.property_ref for a in adesivos] == refs
    assert len(await _envelopes(app_sessions, tenant_id, pedido_id)) == 1

    for ato in (
        painel.marcar(pedido_id, refs[0], incluir=False),
        painel.marcar(pedido_id, "CASA01", incluir=True),
        painel.salvar_sede(pedido_id, SEDE),
    ):
        with pytest.raises(PedidoKitError) as travado:
            await ato
        assert travado.value.codigo == "travado"


async def test_outra_imobiliaria_nao_toca_no_kit(
    app_sessions: Sessions, ops_sessions: Sessions, keyring: Keyring
) -> None:
    mine, pedido_id = await _com_plano(app_sessions, ops_sessions, keyring)
    other, _ = await _com_plano(app_sessions, ops_sessions, keyring, "escala")
    dono = _painel(app_sessions, mine, await _gestor(app_sessions, mine))
    ref = (await _refs(app_sessions, mine))[0]
    await dono.marcar(pedido_id, ref, incluir=True)
    await dono.salvar_sede(pedido_id, SEDE)
    await dono.confirmar(pedido_id)
    codigo = (await _adesivos(app_sessions, mine, pedido_id))[0].codigo

    intruso = _painel(app_sessions, other, await _gestor(app_sessions, other))
    with pytest.raises(LookupError):
        await intruso.marcar(pedido_id, ref, incluir=True)
    with pytest.raises(LookupError):
        await intruso.confirmar(pedido_id)
    with pytest.raises(PedidoKitError) as alheio:
        await intruso.parear(codigo, ref)
    assert alheio.value.codigo == "adesivo"
    with pytest.raises(LookupError):
        await kit_fisico.gerar_arquivo(
            app_sessions, tenant_id=other, user_id=uuid.uuid4(), pedido_id=pedido_id,
            tipo="lote", origin="https://painel.exemplo.test", now=NOW, today=NOW.date(),
            ledger=None,
        )  # fmt: skip
    async with tenant_session(app_sessions, other) as session:
        assert await session.get(KitFisicoOrder, pedido_id) is None
        with pytest.raises(LookupError):  # RLS: o código da outra não existe aqui
            await kit_fisico.adesivo_publico(session, codigo)
        assert list(await session.scalars(select(KitFisicoOrder.destino_sede_json).where(
            KitFisicoOrder.destino_sede_json.is_not(None)
        ))) == []  # fmt: skip
    pedido = await _pedido(app_sessions, mine, pedido_id)
    assert pedido.status == "confirmado" and pedido.refs_json == [ref]


# --- Lote avulso e pareamento -------------------------------------------------------------------


async def test_lote_avulso_em_branco_e_pareamento(
    app_sessions: Sessions, ops_sessions: Sessions, keyring: Keyring
) -> None:
    tenant_id, pedido_id = await _com_plano(app_sessions, ops_sessions, keyring)
    painel = _painel(app_sessions, tenant_id, await _gestor(app_sessions, tenant_id))
    catalogo = carregar_catalogo()

    with pytest.raises(PedidoKitError) as sem_sede:  # sede ainda desconhecida
        await painel.pedir_avulso(10, catalogo)
    assert sem_sede.value.codigo == "avulso"
    await painel.salvar_sede(pedido_id, SEDE)
    with pytest.raises(PedidoKitError) as tamanho:
        await painel.pedir_avulso(15, catalogo)
    assert tamanho.value.codigo == "avulso"

    avulso = await painel.pedir_avulso(10, catalogo)
    pedido = await _pedido(app_sessions, tenant_id, avulso)
    assert (pedido.origem, pedido.status, pedido.cota_total) == ("avulso", "confirmado", 10)
    assert pedido.destino_sede_json is not None
    assert pedido.destino_sede_json["cep"] == "88000000"
    adesivos = await _adesivos(app_sessions, tenant_id, avulso)
    assert len(adesivos) == 10 and all(a.property_ref is None for a in adesivos)
    assert [e.status for e in await _envelopes(app_sessions, tenant_id, avulso)] == [
        "aguardando_pagamento"
    ]

    ref = (await _refs(app_sessions, tenant_id))[1]
    await painel.parear(adesivos[0].codigo.lower(), ref)
    pareado = (await _adesivos(app_sessions, tenant_id, avulso))[0]
    assert pareado.property_ref == ref and pareado.pareado_em is not None
    with pytest.raises(PedidoKitError) as desconhecido:
        await painel.parear(f"{pedido.prefixo}-999", ref)
    assert desconhecido.value.codigo == "adesivo"
    with pytest.raises(PedidoKitError) as fora:
        await painel.parear(adesivos[1].codigo, "NAOEXISTE")
    assert fora.value.codigo == "imovel"

    basico, _ = await _com_plano_basico(app_sessions, ops_sessions, keyring)
    sem_plano = _painel(app_sessions, basico, await _gestor(app_sessions, basico))
    with pytest.raises(PedidoKitError) as negado:
        await sem_plano.pedir_avulso(10, catalogo)
    assert negado.value.codigo == "sem_plano"

    async with tenant_session(app_sessions, tenant_id) as session:
        tipos = list(await session.scalars(select(AuditLog.event_type).where(
            AuditLog.event_type.in_(["kit_fisico_pedido_criado", "kit_adesivo_pareado"])
        )))  # fmt: skip
    assert sorted(tipos) == [
        "kit_adesivo_pareado", "kit_fisico_pedido_criado", "kit_fisico_pedido_criado",
    ]  # fmt: skip


async def _com_plano_basico(
    app: Sessions, ops: Sessions, keyring: Keyring
) -> tuple[uuid.UUID, str]:
    tenant_id, pnid = await setup_tenant(app, ops, keyring)
    await ativar_plano(
        _servico(app), TEST_DATABASE_OPS_URL, await _slug(app, tenant_id), "basico", None, now=NOW
    )
    return tenant_id, pnid


# --- Espelho do envelope e retenção -------------------------------------------------------------


async def test_envelope_move_o_pedido_e_retencao_limpa_a_sede(
    app_sessions: Sessions, ops_sessions: Sessions, keyring: Keyring
) -> None:
    tenant_id, pedido_id = await _com_plano(app_sessions, ops_sessions, keyring)
    operador, _ = await _usuario(app_sessions, operador=True)
    painel = _painel(app_sessions, tenant_id, await _gestor(app_sessions, tenant_id))
    await painel.marcar(pedido_id, (await _refs(app_sessions, tenant_id))[0], incluir=True)
    await painel.salvar_sede(pedido_id, SEDE)
    await painel.confirmar(pedido_id)
    envelope = (await _envelopes(app_sessions, tenant_id, pedido_id))[0].id

    etapas: tuple[tuple[str, dict[str, str], str], ...] = (
        ("lote_pronto", {}, "na_grafica"),
        ("postado_correios", {"rastreio": "AA123456789BR", "modalidade": "correios_pac"},
         "enviado"),
        ("entregue", {}, "entregue"),
    )  # fmt: skip
    for novo, extra, esperado in etapas:
        await expedicao.atualizar(
            app_sessions, tenant_id=tenant_id, user_id=operador, expedicao_id=envelope,
            novo=novo, rastreio=extra.get("rastreio"), modalidade=extra.get("modalidade"),
            motivo=None, now=NOW, ledger=None, sync_kit=kit_fisico.sincronizar_kit,
        )  # fmt: skip
        assert (await _pedido(app_sessions, tenant_id, pedido_id)).status == esperado

    await anonymize_tenant(app_sessions, tenant_id, now=NOW + timedelta(days=30), days=365)
    assert (await _pedido(app_sessions, tenant_id, pedido_id)).destino_sede_json is not None
    await anonymize_tenant(app_sessions, tenant_id, now=NOW + timedelta(days=400), days=365)
    assert (await _pedido(app_sessions, tenant_id, pedido_id)).destino_sede_json is None


# --- Painel, arquivos da gráfica e página pública do adesivo ------------------------------------


async def _endereco_privado(app: Sessions, tenant_id: uuid.UUID, ref: str) -> None:
    """D101: rua, número e CEP só para a equipe; nenhum arquivo do kit pode repeti-los."""
    async with tenant_session(app, tenant_id) as session:
        await session.execute(
            update(Property).where(Property.code == ref)
            .values(address=RUA_PRIVADA, postal_code=CEP_PRIVADO)
        )  # fmt: skip


def _sem_endereco(conteudo: bytes) -> None:
    assert conteudo.startswith(b"%PDF-1.4")
    textos = " ".join(pdf.textos_do_pdf(conteudo))
    for proibido in ("Coqueiros", "77", "88999", "999-123", "Gaivotas", "88000"):
        assert proibido not in textos, proibido


def _entrar_como_operacao(panel: PanelClient, email: str, tenant_id: uuid.UUID) -> None:
    assert panel.login(email).headers["location"] == "/operador"
    entrou = panel.post(
        "/painel/escolher", {"tenant_id": str(tenant_id), "motivo": "chamado", "detalhe": "kit"}
    )
    assert entrou.headers["location"] == "/painel"


async def test_tela_do_kit_no_painel_ponta_a_ponta(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions, keyring: Keyring
) -> None:
    tenant_id, pedido_id = await _com_plano(app_sessions, ops_sessions, keyring)
    refs = await _refs(app_sessions, tenant_id)
    await _endereco_privado(app_sessions, tenant_id, refs[0])
    panel.login(await _membro(app_sessions, tenant_id, MemberRole.GESTOR))

    page = panel.get("/painel/kit").text
    assert "Meu Kit Físico" in page and "0 / 10" in page and refs[0] in page
    assert "Baixar lote" not in page  # arquivos da gráfica só para a operação
    for termo in ("lead", "handoff", "parceiro", "Coqueiros", "88999"):
        assert termo not in page.lower() and termo not in page, termo

    for ref in refs[:2]:
        feito = panel.post(f"/painel/kit/{pedido_id}/marcar", {"ref": ref, "acao": "incluir"})
        assert feito.headers["location"].endswith("ok=marcado")
    assert "2 / 10" in panel.get("/painel/kit").text
    sem_csrf = panel.http.post(f"/painel/kit/{pedido_id}/confirmar", follow_redirects=False)
    assert sem_csrf.status_code in {400, 403}
    ruim = panel.post(f"/painel/kit/{pedido_id}/sede", {**SEDE, "uf": "XX"})
    assert ruim.headers["location"].endswith("erro=sede")
    assert panel.post(f"/painel/kit/{pedido_id}/sede", SEDE).headers["location"].endswith("ok=sede")
    ok = panel.post(f"/painel/kit/{pedido_id}/confirmar")
    assert ok.headers["location"].endswith("ok=confirmado")
    de_novo = panel.post(f"/painel/kit/{pedido_id}/confirmar")
    assert de_novo.headers["location"].endswith("erro=travado")
    assert panel.post(f"/painel/kit/{uuid.uuid4()}/confirmar").status_code == 404
    assert (
        panel.post("/painel/kit/avulso", {"quantidade": "20"})
        .headers["location"]
        .endswith("ok=avulso")
    )
    negado = panel.get(f"/painel/kit/{pedido_id}/arquivo/lote")
    assert negado.status_code == 403

    page = panel.get("/painel/kit").text
    assert "Confirmado" in page and "Pedir +10" in page and "Adesivos para vincular" in page
    assert "Seleção confirmada · aguardando a gráfica" in page  # não "aguardando a escolha"
    assert "20 adesivos · Aguardando pagamento" in page  # o avulso só segue depois do pagamento

    slug = await _slug(app_sessions, tenant_id)
    adesivos = await _adesivos(app_sessions, tenant_id, pedido_id)
    placa = panel.get(f"/a/{slug}/{adesivos[0].codigo.lower()}")
    assert placa.status_code == 303
    assert placa.headers["location"] == f"/i/{slug}/{refs[0]}?src=placa"
    async with tenant_session(app_sessions, tenant_id) as session:
        branco = await session.scalar(
            select(KitAdesivo.codigo).where(KitAdesivo.property_ref.is_(None)).limit(1)
        )
    assert branco is not None
    fallback = panel.get(f"/a/{slug}/{branco}")
    assert fallback.status_code == 200 and branco in fallback.text
    assert "noindex" in fallback.headers.get("x-robots-tag", "")
    assert panel.get(f"/a/{slug}/ZZZZZZ-001").status_code == 404
    assert panel.get(f"/a/{slug}/malformado").status_code == 404
    outro, _ = await setup_tenant(app_sessions, ops_sessions, keyring)
    assert panel.get(f"/a/{await _slug(app_sessions, outro)}/{adesivos[0].codigo}").status_code == (
        404
    )


async def test_arquivos_da_grafica_so_para_a_operacao_e_sem_endereco(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions, keyring: Keyring
) -> None:
    tenant_id, pedido_id = await _com_plano(app_sessions, ops_sessions, keyring)
    refs = await _refs(app_sessions, tenant_id)
    for ref in refs[:2]:
        await _endereco_privado(app_sessions, tenant_id, ref)
    painel = _painel(app_sessions, tenant_id, await _gestor(app_sessions, tenant_id))
    assert panel.get(f"/painel/kit/{pedido_id}/arquivo/lote").status_code in {303, 401, 403}
    for ref in refs[:2]:
        await painel.marcar(pedido_id, ref, incluir=True)
    await painel.salvar_sede(pedido_id, SEDE)

    _, email = await _usuario(app_sessions, operador=True)
    _entrar_como_operacao(panel, email, tenant_id)
    rascunho = panel.get(f"/painel/kit/{pedido_id}/arquivo/lote")
    assert rascunho.status_code == 404  # rascunho ainda muda: nada vai para a gráfica
    await painel.confirmar(pedido_id)

    assert "Baixar lote para a gráfica" in panel.get("/painel/kit").text
    lote = panel.get(f"/painel/kit/{pedido_id}/arquivo/lote")
    assert lote.status_code == 200 and lote.headers["content-type"] == "application/pdf"
    assert "attachment" in lote.headers["content-disposition"]
    _sem_endereco(lote.content)
    textos = pdf.textos_do_pdf(lote.content)
    pedido = await _pedido(app_sessions, tenant_id, pedido_id)
    assert f"{pedido.prefixo}-001" in " ".join(textos)
    romaneio = panel.get(f"/painel/kit/{pedido_id}/arquivo/romaneio")
    assert romaneio.status_code == 200
    _sem_endereco(romaneio.content)
    assert refs[0] in " ".join(pdf.textos_do_pdf(romaneio.content))
    assert panel.get(f"/painel/kit/{pedido_id}/arquivo/outro").status_code == 404

    async with tenant_session(app_sessions, tenant_id) as session:
        tipos = list(await session.scalars(
            select(AuditLog.event_type).where(AuditLog.event_type == "kit_lote_gerado")
        ))  # fmt: skip
        livro = list(await session.scalars(select(DecisionLedger)))
    assert len(tipos) == 2
    eventos = await _eventos(app_sessions, tenant_id)
    assert eventos.count("KIT_FISICO_LOTE_GERADO") == 2
    bruto = json.dumps([_linha(r) for r in livro], default=str)
    for pessoal in ("Gaivotas", "88000", "Recepção", *refs[:2], pedido.prefixo):
        assert pessoal not in bruto, pessoal


def _linha(row: DecisionLedger) -> dict[str, Any]:
    return {c.name: getattr(row, c.name) for c in DecisionLedger.__table__.columns}


async def test_menu_do_kit_so_com_plano(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions, keyring: Keyring
) -> None:
    sem_plano, _ = await setup_tenant(app_sessions, ops_sessions, keyring)
    panel.login(await _membro(app_sessions, sem_plano, MemberRole.GESTOR))
    assert 'href="/painel/kit"' not in panel.get("/painel").text
    vazio = panel.get("/painel/kit").text
    assert "Kit Físico não incluído" in vazio and "Pedir +10" not in vazio
