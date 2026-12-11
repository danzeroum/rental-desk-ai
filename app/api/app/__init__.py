"""API do app móvel da equipe: `/api/v1/app/*` (D098, contrato em `mobile/docs/contrato-api.md`)."""

from __future__ import annotations

from fastapi import APIRouter, FastAPI

from app.api.app import agenda, auth, catalogo, gestao, passagens, stream
from app.api.app.errors import PREFIX, install_errors

router = APIRouter(prefix=PREFIX, tags=["app"])
for module in (auth, passagens, agenda, catalogo, gestao, stream):
    router.include_router(module.router)


def install_app_api(app: FastAPI) -> None:
    """Rotas e envelope de erro; chamar depois de `install_panel` (embrulha os tratadores)."""
    app.include_router(router)
    install_errors(app)
