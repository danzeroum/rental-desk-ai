"""Tela-Ponte pública do imóvel e redirect fechado (D129).

- `GET /i/{slug}/{ref}`: ficha pública leve, renderizada no servidor, com Open Graph próprio por
  imóvel. Sem cookie, sem formulário, sem script e sem chamada HTTP externa na renderização.
  `X-Robots-Tag: noindex, nofollow` sempre (a página é para quem tem o link ou a placa).
- `GET /i/{slug}/{ref}/go/{destino}`: só `whatsapp` e `site`. O endereço de destino vem do
  cadastro aprovado; nada da requisição entra nele (sem redirect aberto).
- Limite por IP em janela fixa de 1 minuto no Redis, com o IP só como hash. Estourou: 429 com
  `Retry-After`, igual para qualquer slug ou código (não revela se existem).
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from typing import Any, Final

from fastapi import APIRouter, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from redis.exceptions import RedisError

from app.core.logging import get_logger
from app.domain import sharing
from app.web.common import static_url, templates
from app.workers.sharing import ListingPage, count_event, load_listing_page

log = get_logger(__name__)
router = APIRouter()

RATE_KEY: Final = "rd:share_rl:{ip}:{window}"
WINDOW_SECONDS: Final = 60
NOT_FOUND_TEXT: Final = "Página não encontrada."
FALLBACK_IMAGE: Final = "divulgacao/og-imovel.png"
PUBLIC_HEADERS: Final = {
    "X-Robots-Tag": "noindex, nofollow",
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": (
        "default-src 'none'; style-src 'self'; img-src 'self' https:; base-uri 'none'; "
        "form-action 'none'; frame-ancestors 'none'"
    ),
}


def _ip_hash(request: Request) -> str:
    ip = request.client.host if request.client else "desconhecido"
    return hashlib.sha256(f"share:{ip}".encode()).hexdigest()[:16]


async def _rate_limited(request: Request) -> Response | None:
    """Janela fixa por IP (INCR + EXPIRE). Redis fora do ar não derruba a placa (fail-open)."""
    limit: int = request.app.state.settings.share_rate_per_minute
    if limit == 0:
        return None
    now = int(datetime.now(UTC).timestamp())
    window, elapsed = divmod(now, WINDOW_SECONDS)
    key = RATE_KEY.format(ip=_ip_hash(request), window=window)
    try:
        redis = request.app.state.redis
        count = int(await redis.incr(key))
        if count == 1:
            await redis.expire(key, WINDOW_SECONDS)
    except RedisError as exc:
        log.warning("divulgacao_limite_indisponivel", error_type=type(exc).__name__)
        return None
    if count <= limit:
        return None
    headers = {**PUBLIC_HEADERS, "Retry-After": str(max(1, WINDOW_SECONDS - elapsed))}
    return Response(
        "Muitos acessos em pouco tempo. Tente de novo em instantes.",
        status_code=status.HTTP_429_TOO_MANY_REQUESTS, headers=headers, media_type="text/plain",
    )  # fmt: skip


def _not_found() -> Response:
    """404 limpo e igual para slug, código, rascunho ou imobiliária fora de serviço. Não passa
    pela página de erro do painel (que grava o cookie de CSRF)."""
    return Response(
        NOT_FOUND_TEXT, status_code=status.HTTP_404_NOT_FOUND, headers=PUBLIC_HEADERS,
        media_type="text/plain",
    )  # fmt: skip


async def _page(request: Request, slug: str, ref: str) -> tuple[ListingPage, str] | None:
    code = sharing.parse_ref(ref)
    if code is None or len(slug) > 60:  # noqa: PLR2004 - tamanho da coluna `tenant.slug`
        return None
    page = await load_listing_page(request.app.state.sessions, slug, code, _now(request))
    return (page, code) if page is not None else None


def _now(request: Request) -> datetime:
    clock = getattr(request.app.state, "auth", None)
    return clock.clock() if clock is not None else datetime.now(UTC)


def _absolute(request: Request, path: str) -> str:
    base = str(request.app.state.settings.public_base_url).rstrip("/")
    return f"{base}{path}"


def _go(base_path: str, destination: str, source: sharing.Source) -> str:
    return f"{base_path}/go/{destination}?src={source.value}"


def _context(
    request: Request, page: ListingPage, code: str, source: sharing.Source
) -> dict[str, Any]:
    listing = page.listing
    base_path = f"/i/{page.store.slug}/{code}"
    image = (listing.image if listing else None) or _absolute(request, static_url(FALLBACK_IMAGE))
    return {
        "page": page, "listing": listing, "store": page.store, "code": code,
        "withdrawn": page.availability is sharing.Availability.WITHDRAWN,
        "go_whatsapp": _go(base_path, "whatsapp", source) if page.store.whatsapp else None,
        "go_site": _go(base_path, "site", source) if listing and listing.site else None,
        "og_title": sharing.og_title(listing) if listing else f"Cód. {code} — {page.store.name}",
        "og_description": (
            sharing.og_description(listing) if listing else sharing.WITHDRAWN_HEADLINE
        ),
        "og_image": image, "og_url": _absolute(request, base_path), "seal": sharing.PUBLIC_SEAL,
        "notice": sharing.SUBJECT_NOTICE, "headline": sharing.WITHDRAWN_HEADLINE,
        "source": source.value,
    }  # fmt: skip


@router.get("/i/{slug}/{ref}", response_class=HTMLResponse)
async def listing_page(request: Request, slug: str, ref: str, src: str | None = None) -> Response:
    if (limited := await _rate_limited(request)) is not None:
        return limited
    found = await _page(request, slug, ref)
    if found is None:
        return _not_found()
    page, code = found
    source = sharing.parse_source(src)
    bucket = sharing.classify_visitor(request.headers.get("user-agent"))
    event = sharing.page_event(bucket, page.availability)
    if event is not None:
        key = (code, source, bucket, event)
        await count_event(request.app.state.sessions, page.store.tenant_id, key, _now(request))
    response = templates.TemplateResponse(
        request, "public/tela_ponte.html", _context(request, page, code, source)
    )
    response.headers.update(PUBLIC_HEADERS)
    return response


@router.get("/i/{slug}/{ref}/go/{destino}")
async def go(
    request: Request, slug: str, ref: str, destino: str, src: str | None = None
) -> Response:
    destination = sharing.parse_destination(destino)
    if destination is None:
        return _not_found()
    if (limited := await _rate_limited(request)) is not None:
        return limited
    found = await _page(request, slug, ref)
    target = _target(*found, destination) if found is not None else None
    if found is None or target is None:
        return _not_found()
    page, code = found
    bucket = sharing.classify_visitor(request.headers.get("user-agent"))
    key = (code, sharing.parse_source(src), bucket, sharing.CLICK_EVENTS[destination])
    await count_event(request.app.state.sessions, page.store.tenant_id, key, _now(request))
    return RedirectResponse(target, status_code=status.HTTP_302_FOUND, headers=PUBLIC_HEADERS)


def _target(page: ListingPage, code: str, destination: sharing.Destination) -> str | None:
    """Destino só do cadastro: WhatsApp da imobiliária (ativo ou retirado) ou o link aprovado
    do anúncio (só imóvel ativo)."""
    if destination is sharing.Destination.WHATSAPP:
        return sharing.whatsapp_url(page.store.whatsapp, code) if page.store.whatsapp else None
    return page.listing.site if page.listing else None
