"""Ficha Web com fotos (D137, PR-C1), contra o banco real.

Matriz obrigatória (integração):
- (3) 9ª foto recusada e ordem estável (subir, descer, apagar renumera);
- (5) "Sob consulta" mantém tipologia, comodidades, preço de referência e CTA humano;
- (6) IDOR: foto de outra imobiliária, de rascunho, de imóvel retirado ou hash alheio → 404 igual;
- (7) RLS de `property_photos` (também na parametrização de `test_tenant_isolation`);
- (8) D101 fora do HTML, da prévia e da legenda (legenda que vaza é recusada);
- (9) cabeçalhos: `/m/` `immutable` + `nosniff`; ficha `noindex, nofollow` e `no-store`; sem inline;
- (10) modo `off` = Tela-Ponte da D129; só a CLI de operação muda o modo (sem GRANT na coluna);
- (11) robô de prévia acima do limite humano → 200; `og:image` = JPEG próprio e absoluto;
- (12) painel: só o gestor envia/ordena/apaga; corretor só vê; CSRF;
- (13) migração 0035 desce e sobe.
"""

from __future__ import annotations

import io
import random
import re
import uuid
from collections.abc import Iterator
from datetime import timedelta
from types import SimpleNamespace
from typing import Final, cast

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from PIL import Image
from sqlalchemy import select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.cli import CliError, definir_ficha_web
from app.core.config import Settings
from app.core.rls import global_session, tenant_session
from app.models import AppUser, AuditLog, CalendarFeed, PropertyPhoto, Tenant, TenantMember
from app.models.enums import MemberRole, TenantStatus
from app.web.auth import AuthService
from tests.conftest import (
    TEST_DATABASE_MIGRATION_URL,
    TEST_DATABASE_OPS_URL,
    TEST_DATABASE_URL,
    make_settings,
)
from tests.integration.panel_client import PanelClient, panel_client, user_with_password
from tests.integration.test_tela_ponte import HUMAN, NOW, WHATSAPP_PREVIEW, Agency, make_agency

pytestmark = pytest.mark.integration
Sessions = async_sessionmaker[AsyncSession]

INLINE: Final = re.compile(r"<script(?![^>]*\bsrc=)|\son[a-z]+=|\sstyle=", re.IGNORECASE)
PHOTO_RE: Final = re.compile(r"/m/[a-z0-9-]+/MA-101/([0-9a-f]{16})\.(webp|jpg)")


def _foto(seed: int = 1, size: tuple[int, int] = (1800, 1200)) -> bytes:
    rnd = random.Random(seed)  # noqa: S311 - ruído de teste
    base = Image.frombytes("RGB", (64, 64), rnd.randbytes(64 * 64 * 3))
    buffer = io.BytesIO()
    base.resize(size, Image.Resampling.BILINEAR).save(buffer, format="JPEG", quality=90)
    return buffer.getvalue()


@pytest.fixture
def settings() -> Settings:
    return make_settings(public_base_url="https://SEU-SUBDOMINIO.example.com")


@pytest.fixture
def client(settings: Settings) -> Iterator[PanelClient]:
    with panel_client(settings) as panel:
        panel.clock.now = NOW
        yield panel


@pytest.fixture
async def mare(ops_sessions: Sessions, app_sessions: Sessions) -> Agency:
    return await make_agency(ops_sessions, app_sessions, "Imobiliária Maré Alta")


@pytest.fixture
async def outra(ops_sessions: Sessions, app_sessions: Sessions) -> Agency:
    return await make_agency(ops_sessions, app_sessions, "Imobiliária Outra Costa")


async def _membro(app: Sessions, tenant_id: uuid.UUID, role: MemberRole) -> str:
    user_id, email, hashed = user_with_password(role.value)
    async with global_session(app) as session:
        session.add(AppUser(id=user_id, email=email, display_name=role.value, password_hash=hashed))
    async with tenant_session(app, tenant_id) as session:
        session.add(TenantMember(tenant_id=tenant_id, user_id=user_id, role=role))
    return email


async def _modo(ops: Sessions, tenant_id: uuid.UUID, modo: str) -> None:
    async with global_session(ops) as session:
        await session.execute(update(Tenant).where(Tenant.id == tenant_id).values(ficha_web=modo))


async def _agenda(app: Sessions, tenant_id: uuid.UUID, idade: timedelta) -> None:
    """Confirmação de datas da imobiliária (RF13) com a idade pedida em relação a `NOW`."""
    async with tenant_session(app, tenant_id) as session:
        await session.execute(
            update(Tenant).where(Tenant.id == tenant_id)
            .values(availability_updated_at=NOW - idade)
        )  # fmt: skip


def _enviar(client: PanelClient, ref: str, seed: int = 1, legenda: str = "") -> str:
    response = client.post(
        f"/painel/imoveis/{ref}/fotos", {"legenda": legenda},
        files={"foto": ("foto.jpg", _foto(seed), "image/jpeg")},
    )  # fmt: skip
    assert response.status_code == 303, response.text
    return response.headers["location"]


async def _fotos(app: Sessions, tenant_id: uuid.UUID, code: str = "MA-101") -> list[PropertyPhoto]:
    async with tenant_session(app, tenant_id) as session:
        rows = await session.scalars(
            select(PropertyPhoto).where(PropertyPhoto.property_code == code)
            .order_by(PropertyPhoto.position)
        )  # fmt: skip
        return list(rows)


def _meta(html: str, prop: str) -> str:
    found = re.search(rf'<meta (?:property|name)="{re.escape(prop)}" content="([^"]*)"', html)
    assert found, prop
    return found.group(1)


def _sem_privado(texto: str) -> None:
    assert "Privada D101" not in texto and "11260" not in texto and "Chave na" not in texto
    assert "999" not in texto


# --- (10) modo off = D129; (12) painel por papel -----------------------------------------------


async def test_modo_off_mantem_a_tela_ponte_e_fotos_ficam_guardadas(
    client: PanelClient, mare: Agency, app_sessions: Sessions
) -> None:
    client.login(await _membro(app_sessions, mare.tenant_id, MemberRole.GESTOR))
    pagina = client.get("/painel/imoveis/MA-101/fotos")
    assert pagina.status_code == 200 and "ainda está desligada" in pagina.text
    assert _enviar(client, "MA-101").endswith("?ok=enviada")
    [foto] = await _fotos(app_sessions, mare.tenant_id)

    html = client.get(f"/i/{mare.slug}/MA-101", headers=HUMAN).text
    assert "tp-galeria" not in html and "tp-agenda" not in html and "/m/" not in html
    assert "/static/divulgacao/og-imovel.png" in _meta(html, "og:image")  # o da D129
    publica = client.get(f"/m/{mare.slug}/MA-101/{foto.webp_hash}.webp", headers=HUMAN)
    assert publica.status_code == 404  # desligada: nada público
    miniatura = client.get(f"/painel/imoveis/MA-101/fotos/arquivo/{foto.jpg_hash}.jpg")
    assert miniatura.status_code == 200 and miniatura.headers["content-type"] == "image/jpeg"
    assert "no-store" in miniatura.headers["cache-control"]


async def test_corretor_so_ve_e_nao_altera(
    client: PanelClient, mare: Agency, app_sessions: Sessions
) -> None:
    client.login(await _membro(app_sessions, mare.tenant_id, MemberRole.CORRETOR))
    pagina = client.get("/painel/imoveis/MA-101/fotos")
    assert pagina.status_code == 200
    assert "Só o gestor envia" in pagina.text and 'type="file"' not in pagina.text
    response = client.post(
        "/painel/imoveis/MA-101/fotos", files={"foto": ("f.jpg", _foto(), "image/jpeg")}
    )
    assert response.status_code == 403
    assert await _fotos(app_sessions, mare.tenant_id) == []


async def test_envio_sem_csrf_e_anonimo_sao_barrados(
    client: PanelClient, mare: Agency, app_sessions: Sessions
) -> None:
    anonimo = client.get("/painel/imoveis/MA-101/fotos")
    assert anonimo.status_code == 303 and anonimo.headers["location"] == "/login"
    client.login(await _membro(app_sessions, mare.tenant_id, MemberRole.GESTOR))
    sem_csrf = client.http.post(
        "/painel/imoveis/MA-101/fotos", files={"foto": ("f.jpg", _foto(), "image/jpeg")},
        follow_redirects=False,
    )  # fmt: skip
    assert sem_csrf.status_code == 403
    assert await _fotos(app_sessions, mare.tenant_id) == []


async def test_so_a_cli_de_operacao_muda_o_modo(mare: Agency, app_sessions: Sessions) -> None:
    async with tenant_session(app_sessions, mare.tenant_id) as session:
        with pytest.raises(DBAPIError, match="permission denied"):
            await session.execute(
                update(Tenant).where(Tenant.id == mare.tenant_id).values(ficha_web="galeria")
            )
    servico = cast(AuthService, SimpleNamespace(db=app_sessions))
    saida = await definir_ficha_web(servico, TEST_DATABASE_OPS_URL, mare.slug, "galeria")
    assert saida.endswith(": galeria.")
    with pytest.raises(CliError, match="modo inválido"):
        await definir_ficha_web(servico, TEST_DATABASE_OPS_URL, mare.slug, "ligado")
    async with tenant_session(app_sessions, mare.tenant_id) as session:
        assert await session.scalar(select(Tenant.ficha_web)) == "galeria"
        trilha = (await session.scalars(select(AuditLog.payload))).all()
    assert {"ficha_web": "galeria", "via": "cli"} in trilha
    # Os três modos documentados (off, galeria, galeria_chat) precisam persistir.
    for modo in ("off", "galeria_chat"):
        saida = await definir_ficha_web(servico, TEST_DATABASE_OPS_URL, mare.slug, modo)
        assert saida.endswith(f": {modo}.")
    async with tenant_session(app_sessions, mare.tenant_id) as session:
        assert await session.scalar(select(Tenant.ficha_web)) == "galeria_chat"
        trilha = (await session.scalars(select(AuditLog.payload))).all()
    assert {"ficha_web": "galeria_chat", "via": "cli"} in trilha
    # Slug inexistente devolve erro limpo, sem quebrar na frente do usuário.
    with pytest.raises(CliError, match="não encontrada"):
        await definir_ficha_web(servico, TEST_DATABASE_OPS_URL, "slug-que-nao-existe", "off")


# --- galeria ligada: página, cabeçalhos, prévia (9, 11) --------------------------------------


async def test_galeria_ligada_com_cache_imutavel_e_previa_propria(
    client: PanelClient, mare: Agency, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    await _modo(ops_sessions, mare.tenant_id, "galeria")
    await _agenda(app_sessions, mare.tenant_id, timedelta(hours=1))
    client.login(await _membro(app_sessions, mare.tenant_id, MemberRole.GESTOR))
    for seed in (1, 2, 3):
        _enviar(client, "MA-101", seed)
    fotos = await _fotos(app_sessions, mare.tenant_id)

    response = client.get(f"/i/{mare.slug}/MA-101", headers=HUMAN)
    html = response.text
    assert response.headers["x-robots-tag"] == "noindex, nofollow"
    assert response.headers["cache-control"] == "no-store"
    assert '<meta name="robots" content="noindex, nofollow">' in html
    assert "default-src 'none'" in response.headers["content-security-policy"]
    assert INLINE.search(html) is None and "<script" not in html
    assert html.count('<li class="tp-slide">') == 3
    assert html.count('loading="eager" fetchpriority="high"') == 1
    assert html.count('loading="lazy"') == 2
    assert "3 fotos · deslize para o lado" in html
    assert "Agenda conferida nas últimas 24 h" in html
    og = _meta(html, "og:image")
    assert og == (f"https://SEU-SUBDOMINIO.example.com/m/{mare.slug}/MA-101/{fotos[0].og_hash}.jpg")
    assert _meta(html, "twitter:image") == og
    _sem_privado(html)

    for nome, tipo in ((f"{fotos[0].webp_hash}.webp", "image/webp"),
                       (f"{fotos[0].jpg_hash}.jpg", "image/jpeg"),
                       (f"{fotos[0].og_hash}.jpg", "image/jpeg")):  # fmt: skip
        foto = client.get(f"/m/{mare.slug}/MA-101/{nome}", headers=WHATSAPP_PREVIEW)
        assert foto.status_code == 200 and foto.headers["content-type"] == tipo
        assert foto.headers["cache-control"] == "public, max-age=31536000, immutable"
        assert foto.headers["x-content-type-options"] == "nosniff"
        assert "set-cookie" not in foto.headers
        assert len(foto.content) <= 200_000
    previa = Image.open(
        io.BytesIO(client.get(og.removeprefix("https://SEU-SUBDOMINIO.example.com")).content)
    )
    assert (previa.format, previa.size) == ("JPEG", (1200, 630))


async def test_robo_de_previa_tem_balde_proprio(
    mare: Agency, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    await _modo(ops_sessions, mare.tenant_id, "galeria")
    estreito = make_settings(
        share_rate_per_minute=2, public_base_url="https://SEU-SUBDOMINIO.example.com"
    )
    with panel_client(estreito) as c:
        c.clock.now = NOW
        for _ in range(5):  # acima do limite humano (2/min), mesmo IP
            assert c.get(f"/i/{mare.slug}/MA-101", headers=WHATSAPP_PREVIEW).status_code == 200
        humano = [c.get(f"/i/{mare.slug}/MA-101", headers=HUMAN).status_code for _ in range(3)]
    assert humano == [200, 200, 429]


# --- (5) DMN-07 por anúncio ---------------------------------------------------------------------


async def test_sob_consulta_mantem_caracteristicas_preco_e_cta(
    client: PanelClient, mare: Agency, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    await _modo(ops_sessions, mare.tenant_id, "galeria")
    await _agenda(app_sessions, mare.tenant_id, timedelta(hours=24))
    assert "Agenda conferida nas últimas 24 h" in client.get(f"/i/{mare.slug}/MA-101").text

    await _agenda(app_sessions, mare.tenant_id, timedelta(hours=24, minutes=1))
    html = client.get(f"/i/{mare.slug}/MA-101", headers=HUMAN).text
    assert "Sob consulta — confirmar com a equipe" in html
    assert "Agenda conferida" not in html
    assert "R$ 2.030,00" in html  # preço de referência do catálogo aprovado
    assert "Tipologia" in html and "Piscina" in html
    assert f'href="/i/{mare.slug}/MA-101/go/whatsapp' in html


async def test_ical_quebrado_do_imovel_rebaixa_mesmo_com_a_imobiliaria_em_dia(
    client: PanelClient, mare: Agency, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    await _modo(ops_sessions, mare.tenant_id, "galeria")
    await _agenda(app_sessions, mare.tenant_id, timedelta(minutes=5))
    async with tenant_session(app_sessions, mare.tenant_id) as session:
        session.add(CalendarFeed(
            tenant_id=mare.tenant_id, property_code="MA-101", label="Airbnb",
            url_enc=b"x", url_hint="airbnb.com/...123", last_success_at=NOW - timedelta(days=2),
        ))  # fmt: skip
    assert "Sob consulta" in client.get(f"/i/{mare.slug}/MA-101").text
    assert "Agenda conferida" in client.get(f"/i/{mare.slug}/MA-102").text  # sem iCal próprio


# --- (6) IDOR e (7) RLS --------------------------------------------------------------------------


async def test_idor_devolve_o_mesmo_404(
    client: PanelClient, mare: Agency, outra: Agency, app_sessions: Sessions,
    ops_sessions: Sessions,
) -> None:  # fmt: skip
    for agencia in (mare, outra):
        await _modo(ops_sessions, agencia.tenant_id, "galeria")
    client.login(await _membro(app_sessions, mare.tenant_id, MemberRole.GESTOR))
    _enviar(client, "MA-101", 1)
    _enviar(client, "MA-102", 2)
    [foto] = await _fotos(app_sessions, mare.tenant_id)
    [foto_102] = await _fotos(app_sessions, mare.tenant_id, "MA-102")
    async with tenant_session(app_sessions, mare.tenant_id) as session:
        session.add_all([
            PropertyPhoto(tenant_id=mare.tenant_id, property_code=code, position=1,
                          webp_hash=foto.webp_hash, jpg_hash=foto.jpg_hash, og_hash=foto.og_hash,
                          width=foto.width, height=foto.height)
            for code in ("MA-777", "MA-099")  # rascunho e retirado
        ])  # fmt: skip
    nome = f"{foto.webp_hash}.webp"
    assert client.get(f"/m/{mare.slug}/MA-101/{nome}").status_code == 200
    casos = [
        f"/m/{outra.slug}/MA-101/{nome}",  # foto de uma imobiliária pelo slug de outra
        f"/m/{mare.slug}/MA-777/{nome}",  # rascunho
        f"/m/{mare.slug}/MA-099/{nome}",  # retirado
        f"/m/{mare.slug}/MA-101/{foto_102.webp_hash}.webp",  # hash de outro imóvel
        f"/m/{mare.slug}/MA-101/{foto.jpg_hash}.webp",  # extensão trocada
        f"/m/{mare.slug}/MA-101/{'f' * 16}.webp",  # inexistente
        f"/m/nao-existe/MA-101/{nome}",
        f"/m/{mare.slug}/MA-101/{foto.webp_hash}.png",
    ]
    respostas = [client.get(url) for url in casos]
    assert {r.status_code for r in respostas} == {404}
    assert {r.text for r in respostas} == {"Página não encontrada."}
    # Caminho com barra codificada nem chega à rota: o roteador já devolve 404.
    assert client.get(f"/m/{mare.slug}/MA-101/..%2F..%2Fsegredo.jpg").status_code == 404

    async with global_session(ops_sessions) as session:  # só a operação suspende
        await session.execute(
            update(Tenant).where(Tenant.id == mare.tenant_id)
            .values(status=TenantStatus.SUSPENDED, status_before_suspension=TenantStatus.ACTIVE)
        )  # fmt: skip
    assert client.get(f"/m/{mare.slug}/MA-101/{nome}").status_code == 404  # fora de serviço


async def test_rls_isola_as_fotos_e_o_painel_de_outra_imobiliaria(
    client: PanelClient, mare: Agency, outra: Agency, app_sessions: Sessions
) -> None:
    client.login(await _membro(app_sessions, mare.tenant_id, MemberRole.GESTOR))
    _enviar(client, "MA-101")
    [foto] = await _fotos(app_sessions, mare.tenant_id)
    assert await _fotos(app_sessions, outra.tenant_id) == []
    async with tenant_session(app_sessions, outra.tenant_id) as session:
        sem_filtro = (await session.execute(text("SELECT count(*) FROM property_photos"))).scalar()
    assert sem_filtro == 0

    client.login(await _membro(app_sessions, outra.tenant_id, MemberRole.GESTOR))
    assert (
        client.get(f"/painel/imoveis/MA-101/fotos/arquivo/{foto.jpg_hash}.jpg").status_code == 404
    )
    apagar = client.post(f"/painel/imoveis/MA-101/fotos/{foto.id}/apagar")
    assert apagar.headers["location"].endswith("?erro=nao_encontrada")
    assert len(await _fotos(app_sessions, mare.tenant_id)) == 1


# --- (3) teto e ordem; (8) D101 ------------------------------------------------------------------


async def test_teto_de_8_e_ordem_estavel(
    client: PanelClient, mare: Agency, app_sessions: Sessions
) -> None:
    client.login(await _membro(app_sessions, mare.tenant_id, MemberRole.GESTOR))
    for seed in range(1, 9):
        assert _enviar(client, "MA-101", seed).endswith("?ok=enviada")
    assert _enviar(client, "MA-101", 99).endswith("?erro=limite")
    fotos = await _fotos(app_sessions, mare.tenant_id)
    assert [f.position for f in fotos] == list(range(1, 9))
    ids = [f.id for f in fotos]

    client.post(f"/painel/imoveis/MA-101/fotos/{ids[2]}/mover", {"passo": "-1"})
    client.post(f"/painel/imoveis/MA-101/fotos/{ids[0]}/mover", {"passo": "-1"})  # já é a 1ª
    assert [f.id for f in await _fotos(app_sessions, mare.tenant_id)] == [
        ids[0],
        ids[2],
        ids[1],
        *ids[3:],
    ]
    client.post(f"/painel/imoveis/MA-101/fotos/{ids[0]}/apagar")
    depois = await _fotos(app_sessions, mare.tenant_id)
    assert [f.id for f in depois] == [ids[2], ids[1], *ids[3:]]
    assert [f.position for f in depois] == list(range(1, 8))
    pasta = client.app.state.ficha_fotos.root / str(mare.tenant_id)
    assert not (pasta / f"{fotos[0].webp_hash}.webp").exists()  # arquivo sem uso sai do disco
    async with tenant_session(app_sessions, mare.tenant_id) as session:
        acoes = [p["acao"] for p in (await session.scalars(
            select(AuditLog.payload).where(AuditLog.event_type == "ficha_photo_changed")
        )).all()]  # fmt: skip
    assert acoes.count("adicionada") == 8 and "ordem" in acoes and "apagada" in acoes


@pytest.mark.parametrize(
    "legenda", ["Fachada na Rua Privada D101", "Portão com senha 4321", "CEP 11260-999",
                "Entrada pelo número 999"],
)  # fmt: skip
async def test_legenda_que_vaza_e_recusada_e_nada_e_gravado(
    client: PanelClient, mare: Agency, app_sessions: Sessions, legenda: str
) -> None:
    client.login(await _membro(app_sessions, mare.tenant_id, MemberRole.GESTOR))
    destino = _enviar(client, "MA-101", legenda=legenda)
    assert destino.endswith("?erro=legenda_privada")
    assert await _fotos(app_sessions, mare.tenant_id) == []
    pagina = client.get(destino)
    assert "Reescreva sem rua, número, CEP ou senha." in pagina.text
    _sem_privado(pagina.text.replace(legenda, ""))


async def test_d101_fora_do_html_da_previa_e_das_legendas(
    client: PanelClient, mare: Agency, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    await _modo(ops_sessions, mare.tenant_id, "galeria")
    client.login(await _membro(app_sessions, mare.tenant_id, MemberRole.GESTOR))
    _enviar(client, "MA-101", legenda="Varanda com vista para o mar")
    html = client.get(f"/i/{mare.slug}/MA-101", headers=WHATSAPP_PREVIEW).text
    assert "Varanda com vista para o mar" in html
    for prop in ("og:title", "og:description", "og:image", "twitter:title", "twitter:description"):
        _sem_privado(_meta(html, prop))
    _sem_privado(html)


async def test_arquivo_invalido_vira_mensagem_clara(
    client: PanelClient, mare: Agency, app_sessions: Sessions
) -> None:
    client.login(await _membro(app_sessions, mare.tenant_id, MemberRole.GESTOR))
    response = client.post(
        "/painel/imoveis/MA-101/fotos",
        files={"foto": ("foto.jpg", b"<html><script>alert(1)</script>", "image/jpeg")},
    )
    assert response.headers["location"].endswith("?erro=tipo")
    assert "JPG, PNG ou WebP" in client.get(response.headers["location"]).text
    assert client.get("/painel/imoveis/MA-777/fotos").status_code == 404  # rascunho


# --- (13) migração 0035 ----------------------------------------------------------------------


def test_migracao_0035_desce_e_sobe(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_MIGRATION_URL", TEST_DATABASE_MIGRATION_URL)
    config = Config("alembic.ini")
    command.downgrade(config, "0034")
    with psycopg.connect(TEST_DATABASE_URL) as conn:
        assert conn.execute("SELECT to_regclass('property_photos')").fetchone() == (None,)
        coluna = conn.execute(
            "SELECT count(*) FROM information_schema.columns"
            " WHERE table_name = 'tenant' AND column_name = 'ficha_web'"
        )
        assert coluna.fetchone() == (0,)
    command.upgrade(config, "head")
    with psycopg.connect(TEST_DATABASE_URL) as conn:
        forcado = conn.execute(
            "SELECT relrowsecurity, relforcerowsecurity FROM pg_class"
            " WHERE relname = 'property_photos'"
        ).fetchone()
        grant = conn.execute(
            "SELECT has_column_privilege('rentaldesk_app', 'tenant', 'ficha_web', 'UPDATE')"
        ).fetchone()
        padrao = conn.execute(
            "SELECT column_default FROM information_schema.columns"
            " WHERE table_name = 'tenant' AND column_name = 'ficha_web'"
        )
        assert forcado == (True, True)
        assert grant == (False,)
        assert "off" in str(padrao.fetchone())
