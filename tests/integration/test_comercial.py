"""Tenant Zero (D130) ponta a ponta, contra o banco real.

Pipeline de verdade com o processador: fechamento pelo chat com a cobrança fake (link oficial,
um pedido pendente por conversa), webhook de pagamento assinado e idempotente, silêncio absoluto
no Takeover e retomada automática depois que a janela de 24 h anterior fecha, fila "Expedição
Correios" com transições conferidas, isolamento entre imobiliárias e zero dado pessoal no livro
de decisões. Valores de plano, e-mail e CNPJ são sintéticos.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta

import pytest
from redis.asyncio import Redis
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.adapters.cobranca import FakeCobrancaGateway
from app.adapters.fake_llm import FakeLLM
from app.adapters.mailer import FakeMailer
from app.adapters.whatsapp import FakeWhatsAppGateway
from app.core.config import Settings
from app.core.crypto import Keyring
from app.core.rls import global_session, tenant_session
from app.domain.comercial.catalogo import parse_catalogo
from app.domain.expedicao import StatusExpedicao
from app.models import (
    AppUser,
    AuditLog,
    CheckoutOrder,
    ComercialInteressado,
    Conversation,
    DecisionLedger,
    KitExpedicao,
    Tenant,
    TenantMember,
)
from app.models.enums import MemberRole
from app.workers import expedicao
from app.workers.checkout import CheckoutService, ResultadoEvento, TipoEvento, referencia
from app.workers.comercial import ComercialService
from app.workers.decision_ledger import DecisionLedgerWriter
from app.workers.processor import SkipReason
from tests.conftest import make_settings
from tests.integration.panel_client import PanelClient, panel_client, user_with_password
from tests.integration.test_pipeline import GUEST, NOW, World, keyring, redis, setup_tenant
from tests.unit.domain.comercial.conftest import com_preco
from tests.unit.domain.comercial.test_fechamento import cnpj_sintetico

pytestmark = pytest.mark.integration
Sessions = async_sessionmaker[AsyncSession]
__all__ = ["keyring", "redis"]  # fixtures reaproveitadas do teste do pipeline

SEGREDO = "segredo-do-webhook-de-cobranca-de-teste"
EMAIL = "financeiro@imobiliaria-ficticia.test"
CNPJ = cnpj_sintetico()
VALOR_ESCALA = 149_700  # sintético, do catálogo de teste (conftest)
VENDA = parse_catalogo(com_preco(planos=True, kit="em_habilitacao"))


@dataclass
class Relogio:
    now: datetime = NOW

    def __call__(self) -> datetime:
        return self.now


@dataclass
class Comercial:
    world: World
    tenant_id: uuid.UUID
    pnid: str
    relogio: Relogio
    cobranca: FakeCobrancaGateway
    service: ComercialService


async def _tornar_comercial(ops: Sessions, tenant_id: uuid.UUID) -> None:
    """Como o CLI `set-commercial-mode`: só o papel de operações muda o modo."""
    async with global_session(ops) as session:
        await session.execute(
            update(Tenant)
            .where(Tenant.id == tenant_id)
            .values(tenant_mode="comercial_saas", responsavel_nome="Pessoa Responsável Fictícia")
        )


async def _comercial(
    app: Sessions, ops: Sessions, redis: Redis, keyring: Keyring, *, com_cobranca: bool = True
) -> Comercial:
    tenant_id, pnid = await setup_tenant(app, ops, keyring)
    await _tornar_comercial(ops, tenant_id)
    world = World(app, redis, keyring, FakeLLM())
    relogio = Relogio()
    world.processor.clock = relogio
    fake = FakeCobrancaGateway()
    service = ComercialService(
        sessions=app, gateway=world.gateway, keyring=keyring, mailer=FakeMailer(),
        public_base_url="https://painel.exemplo.test", vitrine_url="https://vitrine.exemplo.test",
        ledger=DecisionLedgerWriter(app), clock=relogio, catalogo=lambda: VENDA,
        checkout_service=CheckoutService(
            sessions=app, gateway=fake if com_cobranca else None, validade=timedelta(hours=72)
        ),
    )  # fmt: skip
    world.processor.comercial = service
    world.processor.ledger = DecisionLedgerWriter(app)
    return Comercial(world, tenant_id, pnid, relogio, fake, service)


async def _say(c: Comercial, texto: str) -> object:
    c.world.now = c.relogio.now
    return await c.world.say(c.pnid, texto)


async def _pedidos(app: Sessions, tenant_id: uuid.UUID) -> list[CheckoutOrder]:
    async with tenant_session(app, tenant_id) as session:
        return list((await session.scalars(select(CheckoutOrder))).all())


async def _ficha(app: Sessions, tenant_id: uuid.UUID) -> ComercialInteressado:
    async with tenant_session(app, tenant_id) as session:
        row: ComercialInteressado | None = await session.scalar(select(ComercialInteressado))
    assert row is not None
    return row


async def _ledger(app: Sessions, tenant_id: uuid.UUID) -> list[DecisionLedger]:
    async with tenant_session(app, tenant_id) as session:
        query = select(DecisionLedger).order_by(DecisionLedger.created_at)
        return list((await session.scalars(query)).all())


async def _eventos(app: Sessions, tenant_id: uuid.UUID) -> list[str]:
    return [
        str((r.elevated_details or {}).get("evento_comercial"))
        for r in await _ledger(app, tenant_id)
    ]


async def _fechar_ate_o_link(c: Comercial) -> CheckoutOrder:
    await _say(c, "Oi, tenho uma imobiliária e quero entender o assistente")
    await _say(c, "quero assinar o plano Escala")
    await _say(c, f"meu e-mail é {EMAIL} e o CNPJ {CNPJ}")
    (pedido,) = await _pedidos(c.world.app, c.tenant_id)
    return pedido


# --- Fechamento pelo chat --------------------------------------------------------------------


async def test_fechamento_gera_um_link_oficial_idempotente(
    app_sessions: Sessions, ops_sessions: Sessions, redis: Redis, keyring: Keyring
) -> None:
    c = await _comercial(app_sessions, ops_sessions, redis, keyring)
    pedido = await _fechar_ate_o_link(c)
    assert pedido.status == "pendente" and pedido.plano_tier == "escala"
    assert pedido.valor_centavos == VALOR_ESCALA and pedido.email == EMAIL and pedido.cnpj == CNPJ
    assert pedido.link_url and pedido.link_url.startswith("https://cobranca.exemplo.test/")
    enviado = c.world.gateway.sent[-1].body
    assert pedido.link_url in enviado
    assert CNPJ not in enviado and EMAIL not in enviado  # sem eco de dado pessoal

    await _say(c, "já paguei")  # reenvia o MESMO link, sem nova cobrança
    assert pedido.link_url in c.world.gateway.sent[-1].body
    assert len(c.cobranca.pedidos) == 1
    assert len(await _pedidos(app_sessions, c.tenant_id)) == 1
    ficha = await _ficha(app_sessions, c.tenant_id)
    assert (ficha.fechamento_etapa, ficha.fechamento_plano) == ("cobranca", "escala")
    assert "COMERCIAL_CHECKOUT_GERADO" in await _eventos(app_sessions, c.tenant_id)


async def test_cartao_no_chat_e_recusado_sem_eco(
    app_sessions: Sessions, ops_sessions: Sessions, redis: Redis, keyring: Keyring
) -> None:
    c = await _comercial(app_sessions, ops_sessions, redis, keyring)
    await _say(c, "Oi, quero contratar")
    await _say(c, "pode cobrar no cartão 4111 1111 1111 1111 validade 12/30")
    resposta = c.world.gateway.sent[-1].body
    assert "4111" not in resposta and "cartão" in resposta.lower()
    assert await _pedidos(app_sessions, c.tenant_id) == []


async def test_sem_cobranca_configurada_vai_ao_responsavel(
    app_sessions: Sessions, ops_sessions: Sessions, redis: Redis, keyring: Keyring
) -> None:
    c = await _comercial(app_sessions, ops_sessions, redis, keyring, com_cobranca=False)
    await _say(c, "quero assinar o plano Escala")
    await _say(c, f"{EMAIL} e CNPJ {CNPJ}")
    (pedido,) = await _pedidos(app_sessions, c.tenant_id)
    assert pedido.link_url is None and pedido.status == "pendente"
    assert "https://" not in c.world.gateway.sent[-1].body.split("vitrine")[0]
    ficha = await _ficha(app_sessions, c.tenant_id)
    assert ficha.passagem_em is not None  # o responsável conclui por outro caminho


# --- Webhook de pagamento -----------------------------------------------------------------------


@pytest.fixture
def settings() -> Settings:
    return make_settings(cobranca_webhook_secret=SEGREDO, decision_ledger_enabled=True)


@pytest.fixture
def panel(settings: Settings) -> Iterator[PanelClient]:
    with panel_client(settings, flush=False) as client:
        yield client


def _assinado(panel: PanelClient, corpo: dict[str, object], *, segredo: str = SEGREDO) -> object:
    bruto = json.dumps(corpo).encode()
    ts = str(int(time.time()))
    mac = hmac.new(segredo.encode(), ts.encode() + b"." + bruto, hashlib.sha256).hexdigest()
    return panel.http.post(
        "/webhooks/cobranca", content=bruto,
        headers={"x-cobranca-timestamp": ts, "x-cobranca-assinatura": f"sha256={mac}",
                 "content-type": "application/json"},
    )  # fmt: skip


def _evento(
    pedido: CheckoutOrder, tipo: str = "pagamento_confirmado", **extra: object
) -> dict[str, object]:
    return {
        "evento_id": f"ev_{uuid.uuid4().hex[:8]}", "tipo": tipo,
        "referencia": referencia(pedido.tenant_id, pedido.id), "id_externo": pedido.id_externo,
        "valor_centavos": pedido.valor_centavos, **extra,
    }  # fmt: skip


async def test_webhook_assinado_confirma_uma_vez_so(
    panel: PanelClient,
    app_sessions: Sessions,
    ops_sessions: Sessions,
    redis: Redis,
    keyring: Keyring,
) -> None:
    c = await _comercial(app_sessions, ops_sessions, redis, keyring)
    pedido = await _fechar_ate_o_link(c)
    evento = _evento(pedido)

    sem_assinatura = panel.http.post("/webhooks/cobranca", json=evento)
    assert sem_assinatura.status_code == 401
    outra_chave = _assinado(panel, evento, segredo="chave-errada")
    assert outra_chave.status_code == 401  # type: ignore[attr-defined]
    divergente = _assinado(panel, {**evento, "valor_centavos": 1})
    assert divergente.status_code == 409  # type: ignore[attr-defined]

    primeiro = _assinado(panel, evento)
    assert primeiro.json() == {"status": "aplicado"}  # type: ignore[attr-defined]
    repetido = _assinado(panel, {**evento, "evento_id": "reenvio"})
    assert repetido.json() == {"status": "ja_processado"}  # type: ignore[attr-defined]
    expirar = _assinado(panel, _evento(pedido, "cobranca_expirada"))
    assert expirar.json()["status"] != "aplicado"  # type: ignore[attr-defined]

    (pago,) = await _pedidos(app_sessions, c.tenant_id)
    assert pago.status == "pago" and pago.pago_em is not None
    ficha = await _ficha(app_sessions, c.tenant_id)
    assert (ficha.status, ficha.fechamento_etapa) == ("fechado", "pago")
    eventos = await _eventos(app_sessions, c.tenant_id)
    assert eventos.count("COMERCIAL_PAGAMENTO_CONFIRMADO") == 1


async def test_webhook_de_imobiliaria_comum_e_ignorado(
    app_sessions: Sessions, ops_sessions: Sessions, keyring: Keyring
) -> None:
    tenant_id, _ = await setup_tenant(app_sessions, ops_sessions, keyring)
    service = ComercialService(
        sessions=app_sessions, gateway=FakeWhatsAppGateway(),
        keyring=keyring, mailer=FakeMailer(), public_base_url="https://painel.exemplo.test",
    )  # fmt: skip
    aplicado = await service.pagamento(
        tenant_id, uuid.uuid4(), tipo=TipoEvento.PAGO, evento_id="e", id_externo=None,
        valor_centavos=None,
    )  # fmt: skip
    assert aplicado.resultado is ResultadoEvento.IGNORADO


# --- Takeover e retomada --------------------------------------------------------------------------


async def _conversa(app: Sessions, tenant_id: uuid.UUID) -> Conversation:
    async with tenant_session(app, tenant_id) as session:
        conv: Conversation | None = await session.scalar(select(Conversation))
    assert conv is not None
    return conv


async def test_takeover_silencia_e_retoma_quando_a_janela_anterior_fecha(
    app_sessions: Sessions, ops_sessions: Sessions, redis: Redis, keyring: Keyring
) -> None:
    c = await _comercial(app_sessions, ops_sessions, redis, keyring)
    await _say(c, "Oi, quero conhecer o assistente")
    await _say(c, "quero falar com um humano")
    conv = await _conversa(app_sessions, c.tenant_id)
    assert conv.muted_until is not None and conv.muted_until > c.relogio.now
    enviados = len(c.world.gateway.sent)

    c.relogio.now += timedelta(hours=2)
    outcome = await _say(c, "alguém aí?")
    assert len(c.world.gateway.sent) == enviados  # silêncio absoluto durante o Takeover
    assert getattr(outcome, "skipped", None) in {SkipReason.MUTED, None}

    # A equipe estende a pausa (respondeu pelo painel); a janela do cliente fecha antes.
    async with tenant_session(app_sessions, c.tenant_id) as session:
        await session.execute(
            update(Conversation).where(Conversation.id == conv.id)
            .values(muted_until=c.relogio.now + timedelta(hours=40))
        )  # fmt: skip
    # A mensagem silenciada também conta para a janela: 25 h depois dela, a janela fechou.
    c.relogio.now += timedelta(hours=25)
    await _say(c, "voltei, ainda tenho interesse")
    assert len(c.world.gateway.sent) == enviados + 1  # o assistente voltou a responder
    depois = await _conversa(app_sessions, c.tenant_id)
    assert depois.muted_until is not None and depois.muted_until <= c.relogio.now
    assert depois.paused_by_user_id is None
    async with tenant_session(app_sessions, c.tenant_id) as session:
        retomadas = list(await session.scalars(
            select(AuditLog.event_type).where(AuditLog.event_type == "comercial_retomada_auto")
        ))  # fmt: skip
    assert retomadas == ["comercial_retomada_auto"]
    eventos = await _eventos(app_sessions, c.tenant_id)
    assert "COMERCIAL_TAKEOVER_HUMANO" in eventos and "COMERCIAL_RETOMADA_AUTO" in eventos


async def test_livro_comercial_sem_dado_pessoal(
    app_sessions: Sessions, ops_sessions: Sessions, redis: Redis, keyring: Keyring
) -> None:
    c = await _comercial(app_sessions, ops_sessions, redis, keyring)
    await _fechar_ate_o_link(c)
    await _say(c, "Pago no máximo metade, sou da cidade Fictícia do Sul")
    linhas = await _ledger(app_sessions, c.tenant_id)
    assert linhas
    for linha in linhas:
        dump = " ".join(str(getattr(linha, col.key)) for col in DecisionLedger.__table__.columns)
        for vazou in (EMAIL, CNPJ, GUEST, "Ana Souza", "Fictícia", "metade", "cobranca.exemplo"):
            assert vazou not in dump, vazou
        assert set(linha.elevated_details or {}) <= {
            "evento_comercial", "regra_dmn", "fora_horario", "trava_saida", "takeover",
        }  # fmt: skip


# --- Expedição Correios e isolamento -------------------------------------------------------------


async def _envelope(app: Sessions, tenant_id: uuid.UUID, status: str) -> uuid.UUID:
    async with tenant_session(app, tenant_id) as session:
        row = KitExpedicao(tenant_id=tenant_id, status=status)
        session.add(row)
        await session.flush()
        return row.id


async def _usuario(app: Sessions, *, operador: bool) -> tuple[uuid.UUID, str]:
    user_id, email, hashed = user_with_password("op" if operador else "g")
    async with global_session(app) as session:
        session.add(
            AppUser(
                id=user_id, email=email, display_name="Pessoa", password_hash=hashed,
                is_operator=operador,
            )
        )  # fmt: skip
    return user_id, email


async def test_transicoes_da_expedicao_no_servico(
    app_sessions: Sessions, ops_sessions: Sessions, keyring: Keyring
) -> None:
    tenant_id, _ = await setup_tenant(app_sessions, ops_sessions, keyring)
    user_id, _ = await _usuario(app_sessions, operador=True)
    envelope = await _envelope(app_sessions, tenant_id, "pago_aguardando_selecao")
    ledger = DecisionLedgerWriter(app_sessions)

    async def mudar(novo: str, **extra: str | None) -> expedicao.LinhaExpedicao:
        return await expedicao.atualizar(
            app_sessions, tenant_id=tenant_id, user_id=user_id, expedicao_id=envelope,
            novo=novo, rastreio=extra.get("rastreio"), modalidade=extra.get("modalidade"),
            motivo=extra.get("motivo"), now=NOW, ledger=ledger,
        )  # fmt: skip

    with pytest.raises(expedicao.TransicaoInvalidaError):
        await mudar("entregue")
    assert (await mudar("lote_pronto")).status is StatusExpedicao.LOTE_PRONTO
    with pytest.raises(expedicao.TransicaoInvalidaError):
        await mudar("postado_correios", rastreio="123", modalidade="correios_pac")
    postado = await mudar("postado_correios", rastreio="aa123456789br", modalidade="correios_pac")
    assert postado.rastreio == "AA123456789BR"
    assert (await mudar("entregue")).status is StatusExpedicao.ENTREGUE
    with pytest.raises(LookupError):  # outra imobiliária não enxerga o envelope
        other, _ = await setup_tenant(app_sessions, ops_sessions, keyring)
        await expedicao.atualizar(
            app_sessions, tenant_id=other, user_id=user_id, expedicao_id=envelope,
            novo="lote_pronto", rastreio=None, modalidade=None, motivo=None, now=NOW,
            ledger=None,
        )  # fmt: skip
    eventos = await _eventos(app_sessions, tenant_id)
    assert eventos.count("COMERCIAL_CORREIOS_ATUALIZADO") == 3
    for linha in await _ledger(app_sessions, tenant_id):
        assert "AA123456789BR" not in json.dumps(linha.elevated_details)


async def _membro(app: Sessions, tenant_id: uuid.UUID, role: MemberRole) -> str:
    user_id, email = await _usuario(app, operador=False)
    async with tenant_session(app, tenant_id) as session:
        session.add(TenantMember(tenant_id=tenant_id, user_id=user_id, role=role))
    return email


async def test_fila_de_expedicao_no_painel_por_imobiliaria(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions, keyring: Keyring
) -> None:
    mine, _ = await setup_tenant(app_sessions, ops_sessions, keyring)
    other, _ = await setup_tenant(app_sessions, ops_sessions, keyring)
    meu = await _envelope(app_sessions, mine, "lote_pronto")
    deles = await _envelope(app_sessions, other, "endereco_incompleto")
    panel.login(await _membro(app_sessions, mine, MemberRole.GESTOR))

    page = panel.get("/painel/expedicao").text
    assert "Expedição Correios" in page and "Lote pronto" in page
    assert "Endereço incompleto" not in page  # nada da outra imobiliária
    assert "não são prazo do software" in page
    assert "Atualizar envelope" not in page  # a etapa é da operação, não do gestor
    for termo in ("lead", "handoff", "parceiro"):
        assert termo not in page.lower(), termo

    negado = panel.post(f"/painel/expedicao/{meu}", {"status": "postado_correios"})
    assert negado.headers["location"].endswith("erro=operacao")
    sem_csrf = panel.http.post(f"/painel/expedicao/{meu}", follow_redirects=False)
    assert sem_csrf.status_code in {400, 403}
    async with tenant_session(app_sessions, mine) as session:
        row = await session.get(KitExpedicao, meu)
    assert row is not None and row.status == "lote_pronto"
    async with tenant_session(app_sessions, other) as session:
        theirs = await session.get(KitExpedicao, deles)
    assert theirs is not None and theirs.status == "endereco_incompleto"


async def test_operacao_em_modo_suporte_posta_com_rastreio(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions, keyring: Keyring
) -> None:
    tenant_id, _ = await setup_tenant(app_sessions, ops_sessions, keyring)
    envelope = await _envelope(app_sessions, tenant_id, "lote_pronto")
    _, email = await _usuario(app_sessions, operador=True)
    assert panel.login(email).headers["location"] == "/operador"
    entrou = panel.post(
        "/painel/escolher", {"tenant_id": str(tenant_id), "motivo": "chamado", "detalhe": "kit"}
    )
    assert entrou.headers["location"] == "/painel"
    assert "Atualizar envelope" in panel.get("/painel/expedicao").text

    ruim = panel.post(
        f"/painel/expedicao/{envelope}", {"status": "postado_correios", "rastreio": "123"}
    )
    assert ruim.headers["location"].endswith("erro=rastreio")
    pulo = panel.post(f"/painel/expedicao/{envelope}", {"status": "entregue"})
    assert pulo.headers["location"].endswith("erro=transicao")
    ok = panel.post(
        f"/painel/expedicao/{envelope}",
        {"status": "postado_correios", "rastreio": "AA123456789BR", "modalidade": "correios_sedex"},
    )
    assert ok.headers["location"].endswith("ok=atualizada")
    page = panel.get("/painel/expedicao").text
    assert "AA123456789BR" in page and "Correios · SEDEX" in page
    assert panel.get(f"/painel/expedicao/{uuid.uuid4()}").status_code in {404, 405}
    perdido = panel.post(f"/painel/expedicao/{uuid.uuid4()}", {"status": "entregue"})
    assert perdido.status_code == 404
    async with tenant_session(app_sessions, tenant_id) as session:
        tipos = list(await session.scalars(
            select(AuditLog.event_type).where(AuditLog.event_type == "kit_expedicao_atualizada")
        ))  # fmt: skip
    assert tipos == ["kit_expedicao_atualizada"]


async def test_caixa_de_interessados_so_no_tenant_zero(
    panel: PanelClient,
    app_sessions: Sessions,
    ops_sessions: Sessions,
    redis: Redis,
    keyring: Keyring,
) -> None:
    c = await _comercial(app_sessions, ops_sessions, redis, keyring)
    await _fechar_ate_o_link(c)
    comum, _ = await setup_tenant(app_sessions, ops_sessions, keyring)
    panel.login(await _membro(app_sessions, comum, MemberRole.GESTOR))
    assert panel.get("/painel/interessados").status_code == 404
    assert "Interessados" not in panel.get("/painel/passagens").text

    panel.http.cookies.clear()
    panel.login(await _membro(app_sessions, c.tenant_id, MemberRole.GESTOR))
    lista = panel.get("/painel/interessados?filtro=pendentes").text
    for numero in ("Conversas novas", "Triagem completa", "Pedidos de test-drive", "Fechamentos"):
        assert numero in lista, numero
    for termo in ("lead", "handoff", "parceiro"):
        assert termo not in lista.lower(), termo
    ficha = await _ficha(app_sessions, c.tenant_id)
    detalhe = panel.get(f"/painel/interessados/{ficha.id}").text
    assert "Escala · Link de pagamento aguardando" in detalhe
    resumo = detalhe.split('id="h-resumo"')[1].split("</section>")[0]
    assert CNPJ not in resumo and EMAIL not in resumo  # a ficha não repete dado de cobrança

    sem_csrf = panel.http.post(f"/painel/interessados/{ficha.id}/assumir", follow_redirects=False)
    assert sem_csrf.status_code in {400, 403}
    assumida = panel.post(f"/painel/interessados/{ficha.id}/assumir")
    assert assumida.headers["location"].endswith("ok=assumida")
    conv = await _conversa(app_sessions, c.tenant_id)
    assert conv.muted_until is not None and conv.paused_by_user_id is not None
    eventos = await _eventos(app_sessions, c.tenant_id)
    assert "COMERCIAL_TAKEOVER_HUMANO" in eventos
