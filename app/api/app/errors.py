"""Envelope de erro do app móvel (D098): `{"error": {"code", "message"}}`.

Só os códigos do contrato (`mobile/docs/contrato-api.md`). Os tratadores do painel continuam
valendo fora de `/api/v1/app`: aqui só embrulhamos os de validação e de HTTP para este prefixo.
"""

from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable
from typing import Any, Final

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.exception_handlers import http_exception_handler, request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.domain.app_rules import Denied
from app.workers.conversation_desk import DeskError

PREFIX: Final = "/api/v1/app"

CODES: Final[dict[str, tuple[int, str]]] = {
    "INVALID_CREDENTIALS": (401, "E-mail ou senha incorretos."),
    "ACCOUNT_LOCKED": (423, "Conta bloqueada por excesso de tentativas. Tente em 15 minutos."),
    "OPERATOR_NOT_ALLOWED": (403, "Conta de operador não entra no app. Use o painel web."),
    "NO_TENANT": (403, "Sua conta não está ligada a nenhuma imobiliária."),
    "INVALID_TOTP": (401, "Código inválido ou já usado. Confira o horário do celular."),
    "MFA_EXPIRED": (401, "Passaram 5 minutos. Entre com a senha de novo."),
    "REFRESH_INVALID": (401, "Sessão vencida. Entre de novo."),
    "REFRESH_REUSED": (401, "Sessão encerrada por segurança. Entre de novo."),
    "SESSION_REVOKED": (401, "Sua sessão foi encerrada. Entre de novo."),
    "UNAUTHENTICATED": (401, "Entre de novo para continuar."),
    "FORBIDDEN": (403, "Você não tem acesso a isso."),
    "NOT_FOUND": (404, "Não encontrado nesta imobiliária."),
    "TENANT_OUT_OF_SERVICE": (403, "Imobiliária fora de serviço: o app está só para consulta."),
    "TENANT_NOT_ACTIVE": (409, "A imobiliária ainda não atende clientes."),
    "HANDOFF_ALREADY_ASSUMED": (409, "Outra pessoa assumiu esta passagem antes."),
    "HANDOFF_NOT_ASSUMED": (409, "Assuma a passagem antes."),
    "WHATSAPP_WINDOW_EXPIRED": (422, "Passaram 24 h: só modelo aprovado pela Meta."),
    "VALIDATION_ERROR": (422, "Confira os dados enviados."),
    "MEDIA_TOO_LARGE": (413, "A imagem passa de 5 MB. Envie uma foto menor."),
    "MEDIA_UNSUPPORTED_TYPE": (415, "Envie uma imagem JPG, PNG ou WebP."),
    "MEDIA_PURGED": (410, "Imagem removida pela política de retenção."),
    "CONFLICT": (409, "Não foi possível: a situação mudou. Atualize a tela."),
    "RATE_LIMITED": (429, "Muitos pedidos seguidos. Aguarde alguns segundos e tente de novo."),
}
"""Código → (HTTP, mensagem padrão). Nada fora desta tabela sai pela API do app."""


class ApiError(Exception):
    def __init__(
        self, code: str, message: str | None = None, *, retry_after: int | None = None
    ) -> None:
        if code not in CODES:  # pragma: no cover - erro de programação
            raise ValueError(f"código fora do contrato: {code}")
        super().__init__(code)
        self.code = code
        self.status, default = CODES[code]
        self.message = message or default
        self.retry_after = retry_after

    @classmethod
    def from_denied(cls, denied: Denied) -> ApiError:
        return cls(denied.code, denied.message)


def envelope(
    code: str, message: str, status_code: int, headers: dict[str, str] | None = None
) -> JSONResponse:
    body = {"error": {"code": code, "message": message}}
    return JSONResponse(body, status_code=status_code, headers=headers)


def _is_app(request: Request) -> bool:
    return request.url.path == PREFIX or request.url.path.startswith(f"{PREFIX}/")


Handler = Callable[[Request, Any], Response | Awaitable[Response]]

_STATUS_CODES: Final = {
    status.HTTP_401_UNAUTHORIZED: "UNAUTHENTICATED",
    status.HTTP_403_FORBIDDEN: "FORBIDDEN",
    status.HTTP_404_NOT_FOUND: "NOT_FOUND",
    status.HTTP_405_METHOD_NOT_ALLOWED: "NOT_FOUND",
    status.HTTP_409_CONFLICT: "CONFLICT",
}


async def _call(handler: Handler, request: Request, exc: Exception) -> Response:
    result = handler(request, exc)
    return await result if inspect.isawaitable(result) else result


def _previous(before: dict[Any, Handler], exc: Exception, default: Handler) -> Handler:
    """O tratador que valia antes (pela hierarquia da exceção, como o Starlette resolve)."""
    for kind in type(exc).__mro__:
        if kind in before:
            return before[kind]
    return default


def install_errors(app: FastAPI) -> None:
    """Envelope só em `/api/v1/app/*`; o resto continua com os tratadores de antes (painel).

    Chamar depois do painel. Guarda os tratadores registrados até aqui e, fora do app, delega
    ao que a hierarquia da exceção escolheria; sem nenhum, ao padrão do FastAPI.
    """
    before: dict[Any, Handler] = dict(app.exception_handlers)

    async def api_error(request: Request, exc: Exception) -> Response:
        if not isinstance(exc, ApiError):  # pragma: no cover - registrado só para ApiError
            raise exc
        headers = {"Retry-After": str(exc.retry_after)} if exc.retry_after else None
        return envelope(exc.code, exc.message, exc.status, headers)

    async def validation(request: Request, exc: Exception) -> Response:
        if _is_app(request):
            code = "VALIDATION_ERROR"
            return envelope(code, CODES[code][1], CODES[code][0])
        handler = _previous(before, exc, request_validation_exception_handler)
        return await _call(handler, request, exc)

    async def http_error(request: Request, exc: Exception) -> Response:
        if _is_app(request) and isinstance(exc, StarletteHTTPException):
            if exc.status_code >= status.HTTP_500_INTERNAL_SERVER_ERROR:  # pragma: no cover
                raise exc
            code = _STATUS_CODES.get(exc.status_code, "VALIDATION_ERROR")
            return envelope(code, CODES[code][1], CODES[code][0])
        return await _call(_previous(before, exc, http_exception_handler), request, exc)

    async def desk_error(request: Request, exc: Exception) -> Response:
        """Recusa da mesa de conversa (D100): envelope no app; no painel, a página de erro de
        sempre (as rotas do painel com HTMX tratam a recusa antes, na própria tela)."""
        if not isinstance(exc, DeskError):  # pragma: no cover - registrado só para DeskError
            raise exc
        denied = exc.denied
        if _is_app(request):
            return envelope(denied.code, denied.message, denied.status)
        http = HTTPException(denied.status, denied.message)
        return await _call(_previous(before, http, http_exception_handler), request, http)

    app.add_exception_handler(ApiError, api_error)
    app.add_exception_handler(DeskError, desk_error)
    app.add_exception_handler(RequestValidationError, validation)
    for kind in (StarletteHTTPException, HTTPException):
        app.add_exception_handler(kind, http_error)
