"""CLI de teste com o mesmo interceptador de feeds locais do ASGI de teste.

A aplicação real recusa endereços de loopback no guard anti-SSRF (por design); neste
processo dedicado de teste o fetcher é substituído para servir os fixtures VRSync do
disco — zero tráfego real, mantendo o código de domínio, o motor e o despacho reais da CLI.
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

from app.adapters.feed_fetch import (
    ConditionalGet,
    FeedFetchError,
    FetchNotModified,
    FetchOk,
    HttpFeedFetcher,
)


def _listar_xml(diretorio: Path) -> list[Path]:
    return sorted(diretorio.glob("*.xml")) if diretorio.is_dir() else []


def _install() -> None:
    fixture_dir = Path(os.environ.get("E2E_FEED_FIXTURE_DIR", ""))

    async def _local(
        self: HttpFeedFetcher, url: str, *, conditional: ConditionalGet | None = None
    ) -> FetchOk | FetchNotModified:
        del self
        if "127.0.0.1" not in url and "localhost" not in url:
            raise FeedFetchError("URL externa recusada no ambiente E2E")
        nomes = await asyncio.to_thread(_listar_xml, fixture_dir)
        if not nomes:
            raise FeedFetchError("fixture de feed indisponível")
        conteudo = await asyncio.to_thread(nomes[0].read_bytes)
        etag = 'w/"cli-1"'
        if conditional is not None and getattr(conditional, "etag", None) == etag:
            return FetchNotModified()
        return FetchOk(
            content=conteudo,
            etag=etag,
            last_modified="Thu, 24 Dec 2026 00:00:00 GMT",
        )

    if fixture_dir.is_dir():
        HttpFeedFetcher.fetch_conditional = _local  # type: ignore[method-assign]


if __name__ == "__main__":
    _install()
    from app.cli import main

    sys.exit(main(sys.argv[1:]))
