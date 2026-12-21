"""Páginas de produto (RF31) e revisão de segurança automática das rotas (M11)."""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.routing import APIRoute

from app.core.config import Settings
from app.web.routes_public import HELP_ORDER
from tests.integration.panel_client import PanelClient, panel_client

pytestmark = pytest.mark.integration
PUBLIC = {
    "/", "/login", "/login/totp", "/totp/cadastro", "/sair", "/senha/esqueci", "/ajuda", "/termos",
    "/politica-de-privacidade", "/status", "/fluxo", "/health", "/health/live",
}  # fmt: skip
PUBLIC_PREFIXES = (
    "/i/", "/a/", "/o/", "/convite/", "/senha/nova/", "/privacidade/", "/ajuda/", "/webhooks/",
    "/static", "/api/webhooks/", "/m/",
)  # fmt: skip
"""`/o/` é a ficha pública da indicação (D136); `/api/webhooks/` é o webhook assinado da ponte com
o turismo (HMAC + janela de 5 min, sem sessão por desenho); `/m/` são as fotos públicas da Ficha
Web (D137), servidas só para imóvel aprovado com a galeria ligada."""
WEBCHAT_API = "/api/webchat/"
"""API pública do chat do site (D082): sem login nem CSRF de painel por desenho; protegida por
origem autorizada por canal, sessão no cabeçalho e limites por IP (conferido abaixo)."""
BEACON = "/ev/"
"""Beacon do QR do quarto (D135): `POST /a/{slug}/{token}/ev/{evento}` anônimo, sem cookie nem
sessão, corpo nunca lido e evento em lista fechada; não há o que forjar com CSRF."""
FICHA_CHAT = "/chat/"
"""Chat da Ficha Web (D139): `POST /i/{slug}/{ref}/chat/*`, mesma origem e sem cookie. A sessão
é um `session_ref` HMAC no cabeçalho `X-Ficha-Sessao` (cabeçalho próprio exige preflight, que não
é respondido), então não há credencial ambiente para um CSRF usar; conferido abaixo."""
APP_API = "/api/v1/app/"
"""API do app móvel (D098): Bearer (JWT), sem cookie, logo sem CSRF; conferida abaixo."""
APP_PUBLIC = {
    f"{APP_API}auth/{step}" for step in ("login", "totp", "escolher", "refresh", "logout")
}


@pytest.fixture
def panel(settings: Settings) -> Iterator[PanelClient]:
    with panel_client(settings) as client:
        yield client


def _walk(routes: list[Any], prefix: str = "", owner: str = "") -> Iterator[tuple[str, APIRoute]]:
    """Rotas com o caminho completo. FastAPI recente guarda o roteador incluído aninhado: a
    rota direta de um roteador já traz o prefixo dele (`owner`); as incluídas nele, não."""
    for route in routes:
        if isinstance(route, APIRoute):
            yield prefix + route.path, route
        elif (inner := getattr(route, "original_router", None)) is not None:
            outer = getattr(route, "prefix", "") or ""
            yield from _walk(inner.routes, prefix + owner + outer, getattr(inner, "prefix", ""))


def _routes(
    panel: PanelClient, methods: frozenset[str] = frozenset({"GET", "POST"})
) -> list[tuple[str, str]]:
    found = []
    for full, route in _walk(panel.app.routes):
        path = re.sub(r"\{[^}]+\}", "00000000-0000-0000-0000-000000000000", full)
        found += [(method, path) for method in route.methods or () if method in methods]
    return found


def test_help_center_and_product_pages(panel: PanelClient) -> None:
    index = panel.get("/ajuda")
    assert index.status_code == 200 and all(f'href="/ajuda/{s}"' in index.text for s in HELP_ORDER)
    for slug in HELP_ORDER:
        page = panel.get(f"/ajuda/{slug}")
        assert page.status_code == 200 and "<h1>" in page.text, slug
    assert "Content-Security-Policy" in panel.get("/ajuda/planilha").headers
    assert "<table>" in panel.get("/ajuda/planilha").text
    assert panel.get("/ajuda/../../etc/passwd").status_code == 404
    assert panel.get("/ajuda/inexistente").status_code == 404
    assert "revisado pelo advogado" in panel.get("/termos").text
    assert "operador" in panel.get("/politica-de-privacidade").text


def test_status_page_without_internal_details(panel: PanelClient) -> None:
    page = panel.get("/status")
    assert page.status_code in {200, 503}  # worker e scheduler não rodam neste teste
    assert "Banco de dados" in page.text and "funcionando" in page.text
    assert "postgres" not in page.text.lower() and "redis" not in page.text.lower()


def test_every_private_route_requires_login(panel: PanelClient) -> None:
    checked = 0
    for method, path in _routes(panel):
        if path in PUBLIC or path.startswith((*PUBLIC_PREFIXES, WEBCHAT_API, APP_API)):
            continue
        response = panel.http.request(
            method, path, follow_redirects=False, data={"csrf": panel.csrf()}
        )
        assert response.status_code in {303, 403}, (method, path, response.status_code)
        if response.status_code == 303:
            assert response.headers["location"] == "/login", (method, path)
        checked += 1
    print(f"rotas privadas conferidas: {checked}")  # noqa: T201
    assert checked >= 40  # garante que a lista não ficou vazia por engano


def test_every_post_requires_csrf(panel: PanelClient) -> None:
    for method, path in _routes(panel):
        if method != "POST" or path.startswith(
            ("/webhooks/", "/api/webhooks/", WEBCHAT_API, APP_API)
        ):
            continue
        if path.startswith("/a/") and BEACON in path:
            continue
        if path.startswith("/i/") and FICHA_CHAT in path:
            continue
        response = panel.http.post(path, data={"x": "1"}, follow_redirects=False)
        assert response.status_code in {303, 403}, (path, response.status_code)
        if response.status_code == 303:
            assert response.headers["location"] == "/login", path  # sem sessão, nem chega ao CSRF


def test_every_app_api_route_requires_bearer(panel: PanelClient) -> None:
    """API do app (D098): sem token, toda rota que não é das etapas do login responde 401 no
    envelope, e cookie de sessão do painel não serve de credencial."""
    every = frozenset({"GET", "POST", "PUT", "DELETE"})
    routes = [(m, p) for m, p in _routes(panel, every) if p.startswith(APP_API)]
    private = [(m, p) for m, p in routes if p not in APP_PUBLIC]
    assert len(private) >= 30  # garante que a lista não ficou vazia por engano
    assert {p for _, p in routes} >= APP_PUBLIC
    for method, path in private:
        response = panel.http.request(method, path, follow_redirects=False)
        assert response.status_code == 401, (method, path, response.status_code)
        assert response.json()["error"]["code"] == "UNAUTHENTICATED", (method, path)


def test_ficha_chat_refuses_without_mode_and_never_opens_cors(panel: PanelClient) -> None:
    """A exceção do chat da Ficha Web não abre nada: slug/imóvel desconhecido (ou modo fora de
    `galeria_chat`) é 404 em toda rota, e nenhuma responde CORS (nem ao preflight)."""
    routes = [(m, p) for m, p in _routes(panel) if p.startswith("/i/") and FICHA_CHAT in p]
    assert {p.rsplit("/", 1)[-1] for _, p in routes} >= {"sessao", "mensagens", "chip", "evento"}
    origin = {"origin": "https://atacante.example.com"}
    for method, path in routes:
        response = panel.http.request(method, path, headers=origin, follow_redirects=False)
        assert response.status_code == 404, (method, path, response.status_code)
        assert "access-control-allow-origin" not in response.headers
        preflight = panel.http.options(
            path, headers={**origin, "access-control-request-method": "POST"}
        )
        assert "access-control-allow-origin" not in preflight.headers


def test_webchat_api_refuses_requests_without_an_authorized_origin(panel: PanelClient) -> None:
    """A exceção acima não abre nada: sem `Origin` de um site autorizado, toda rota da API do
    chat do site recusa (404 para chave desconhecida, 403 para origem fora da lista)."""
    webchat_routes = [(m, p) for m, p in _routes(panel) if p.startswith(WEBCHAT_API)]
    assert {p.rsplit("/", 1)[-1] for _, p in webchat_routes} >= {"sessao", "mensagens"}
    for method, path in webchat_routes:
        response = panel.http.request(method, path, follow_redirects=False)
        assert response.status_code in {403, 404}, (method, path, response.status_code)
        assert "access-control-allow-origin" not in response.headers
        real_key = path.replace("00000000-0000-0000-0000-000000000000", "wc_" + "a" * 32)
        assert panel.http.request(method, real_key).status_code in {403, 404}
