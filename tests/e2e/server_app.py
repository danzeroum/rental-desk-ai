"""ASGI de teste: app real com o fetcher de feed redirecionado para fixtures locais.

O patch incide na CLASSE HttpFeedFetcher e vale somente dentro deste processo uvicorn
de teste: URLs apontadas para o loopback recebem o XML fixture; URLs externas são
recusadas (zero tráfego real). Todo o restante da aplicação roda como em produção.
"""

from __future__ import annotations

import os
from pathlib import Path

from app.adapters.feed_fetch import (
    ConditionalGet,
    FeedFetchError,
    FetchNotModified,
    FetchOk,
    HttpFeedFetcher,
)
from app.main import create_app
from tests.conftest import make_settings

FIXTURE_DIR = Path(os.environ.get("E2E_FEED_FIXTURE_DIR", ""))


def _fixture_bytes() -> bytes:
    names = sorted(FIXTURE_DIR.glob("*.xml"))
    if not FIXTURE_DIR.is_dir() or not names:
        raise RuntimeError(f"fixture de feed indisponível em {FIXTURE_DIR} (E2E_FEED_FIXTURE_DIR)")
    return names[0].read_bytes()


async def _local_feed_conditional(
    self: HttpFeedFetcher, url: str, *, conditional: ConditionalGet | None = None
) -> FetchOk | FetchNotModified:
    """Devolve o fixture local para feeds apontados no loopback.

    Honra o ConditionalGet recebido: quando o motor devolve o ETag salvo, responde 304,
    como faria um servidor com cache HTTP correto.
    """
    del self
    if "127.0.0.1" not in url and "localhost" not in url:
        raise FeedFetchError("URL externa recusada no ambiente E2E")
    etag = 'w/"e2e-1"'
    if conditional is not None and getattr(conditional, "etag", None) == etag:
        return FetchNotModified()
    return FetchOk(
        content=_fixture_bytes(),
        etag=etag,
        last_modified="Thu, 24 Dec 2026 00:00:00 GMT",
    )


app = create_app(make_settings())
