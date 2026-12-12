"""Peças comuns do painel: templates, CSRF, sessão exigida e cabeçalhos de segurança."""

from __future__ import annotations

import hashlib
import hmac
from collections.abc import Mapping
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any, Final
from urllib.parse import urlsplit

from fastapi import HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from jinja2 import pass_context

from app.core.config import TIMEZONE
from app.core.security import new_token
from app.web.auth import AuthService, PanelSession, Stage

SESSION_COOKIE: Final = "rd_session"
CSRF_COOKIE: Final = "rd_csrf"
CSRF_FIELD: Final = "csrf"
CSRF_HEADER: Final = "x-csrf-token"
WEB_DIR: Final = Path(__file__).parent

templates = Jinja2Templates(directory=str(WEB_DIR / "templates"))


def local_time(moment: datetime | None, fmt: str = "%d/%m/%Y %H:%M") -> str:
    """Filtro `local` dos templates: datas do banco (UTC) no fuso de São Paulo."""
    return moment.astimezone(TIMEZONE).strftime(fmt) if moment else "—"


templates.env.filters["local"] = local_time


@lru_cache(maxsize=64)
def static_url(name: str) -> str:
    """`/static/<nome>?v=<hash do conteúdo>`: cada versão nova do arquivo tem outro endereço, então
    o navegador não usa o JS/CSS antigo guardado no cache de 24 h depois de uma atualização."""
    path = (WEB_DIR / "static" / name).resolve()
    if not path.is_relative_to((WEB_DIR / "static").resolve()) or not path.is_file():
        raise ValueError(f"arquivo estático inexistente: {name}")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()[:12]
    return f"/static/{name}?v={digest}"


templates.env.globals["static_url"] = static_url


@pass_context
def url_absoluta(context: Mapping[str, Any], path: str) -> str:
    """URL absoluta (D088) para o que sai do site, como a `og:image`: `PUBLIC_BASE_URL` da
    instância + o caminho. Sem requisição no contexto, devolve o caminho como veio."""
    request = context.get("request")
    if request is None or not path.startswith("/"):
        return path
    base = str(request.app.state.settings.public_base_url).rstrip("/")
    return f"{base}{path}"


templates.env.globals["url_absoluta"] = url_absoluta

SECURITY_HEADERS: Final = {
    "Content-Security-Policy": (
        # D101: `blob:` só para a prévia local da imagem escolhida antes de enviar.
        "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; "
        # D089: "Conectar Google Agenda" é um POST que termina na autorização do Google.
        "form-action 'self' https://accounts.google.com; frame-ancestors 'none'; "
        "base-uri 'none'"
    ),
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "same-origin",
    "Cache-Control": "no-store",
}


class LoginRequired(Exception):  # noqa: N818 - fluxo, não erro
    """Sem sessão ativa: redireciona para o login."""


def auth(request: Request) -> AuthService:
    service: AuthService = request.app.state.auth
    return service


def csrf_token(request: Request) -> str:
    """Token do cookie, ou um novo (gravado na resposta por `render`)."""
    token = request.cookies.get(CSRF_COOKIE) or getattr(request.state, "new_csrf", None)
    if token is None:
        token = new_token()
        request.state.new_csrf = token
    return token


def render(
    request: Request, name: str, context: dict[str, Any] | None = None, status_code: int = 200
) -> HTMLResponse:
    values = {
        "csrf": csrf_token(request),
        "session": getattr(request.state, "panel", None),
        "nav": getattr(request.state, "nav", None),  # menu lateral do painel (D072)
        "suspended": getattr(request.state, "suspended", False),  # só consulta (D084)
        "archived": getattr(request.state, "archived", False),  # idem, arquivada (D097)
    }
    values.update(context or {})
    response = templates.TemplateResponse(request, name, values, status_code=status_code)
    if getattr(request.state, "new_csrf", None):
        set_cookie(response, CSRF_COOKIE, request.state.new_csrf, http_only=False)
    return response


def set_cookie(response: Response, name: str, value: str, *, http_only: bool = True) -> None:
    response.set_cookie(
        name, value, httponly=http_only, secure=True, samesite="lax", path="/", max_age=8 * 3600
    )


def redirect(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=status.HTTP_303_SEE_OTHER)


async def verify_csrf(request: Request) -> dict[str, Any]:
    """Confere origem e token (duplo envio: cookie + campo ou cabeçalho). Devolve o formulário."""
    origin = request.headers.get("origin")
    if origin and urlsplit(origin).netloc != request.url.netloc:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "origem não permitida")
    form = dict(await request.form())
    sent = request.headers.get(CSRF_HEADER) or str(form.get(CSRF_FIELD, ""))
    cookie = request.cookies.get(CSRF_COOKIE, "")
    if not cookie or not hmac.compare_digest(sent, cookie):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "formulário expirado; recarregue a página")
    return form


async def panel_session(request: Request) -> PanelSession:
    """Sessão ativa (senha + TOTP conferidos); senão, login."""
    data = await auth(request).get_session(request.cookies.get(SESSION_COOKIE))
    if data is None or data.stage != Stage.ACTIVE:
        raise LoginRequired
    request.state.panel = data
    return data


def require_tenant(data: PanelSession) -> PanelSession:
    if data.tenant_uuid is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "escolha uma imobiliária")
    return data


def require_operator(data: PanelSession) -> PanelSession:
    if not data.is_operator:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "área do operador")
    return data


def safe_next(value: object, default: str) -> str:
    """Só caminhos internos do painel (evita redirecionamento aberto)."""
    text = str(value or "")
    return text if text.startswith("/painel") and "//" not in text and "\\" not in text else default
