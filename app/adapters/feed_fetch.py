"""Leitura do feed XML VRSync por URL (D118), com as travas de um link que vem do gestor.

- Só `http`/`https`, porta padrão, sem usuário e senha no link.
- O nome é resolvido e **todos** os endereços precisam ser públicos (loopback, rede privada,
  link-local, multicast, reservado, não especificado, IPv4 dentro de IPv6 e NAT64 recusados).
- A conexão vai para o IP conferido (fixado), com o nome original no `Host` e no SNI do TLS:
  o certificado continua conferido pelo nome. Assim um DNS que muda de resposta entre a
  conferência e a conexão (DNS rebinding) não leva a outro destino. Sem proxy do ambiente
  (`trust_env=False`), para o IP fixado ser de fato o destino.
- Redirecionamento manual, no máximo 3, cada salto conferido de novo.
- Tempo: conexão 5 s, leitura 20 s, total 30 s.
- Tipo de conteúdo: HTML, imagem, PDF, JSON e afins recusados; XML, `octet-stream`, texto e
  sem tipo só se o começo do corpo for XML.
- Tamanho: corta durante o download, assim que passar do limite (nunca baixa tudo antes).
"""

from __future__ import annotations

import asyncio
import ipaddress
from dataclasses import dataclass, field
from typing import Final, Protocol
from urllib.parse import urljoin, urlsplit, urlunsplit

import httpx2

from app.adapters.link_checker import USER_AGENT, Resolver, _system_resolver
from app.core.config import IMPORTER_MAX_FEED_BYTES_DEFAULT

MAX_REDIRECTS: Final = 3
CONNECT_SECONDS: Final = 5.0
READ_SECONDS: Final = 20.0
TOTAL_SECONDS: Final = 30.0
SNIFF_BYTES: Final = 512
_HTTP_NOT_MODIFIED: Final = 304
_NAT64: Final = ipaddress.ip_network("64:ff9b::/96")
_XML_TYPES: Final = frozenset(
    {"application/xml", "text/xml", "application/octet-stream", "text/plain", ""}
)
_BOMS: Final = (b"\xef\xbb\xbf", b"\xff\xfe", b"\xfe\xff")


class FeedFetchError(Exception):
    """Mensagem curta para o painel e a linha de comando (sem o link, que pode ter token)."""


class FeedFetcher(Protocol):
    async def fetch(self, url: str) -> bytes: ...
    async def fetch_conditional(
        self, url: str, *, conditional: ConditionalGet | None = None
    ) -> FetchOk | FetchNotModified: ...


def is_public_ip(address: str) -> bool:
    """Endereço roteável na internet. IPv4 dentro de IPv6 (`::ffff:a.b.c.d`) e NAT64
    (`64:ff9b::/96`) são conferidos pelo IPv4 embutido."""
    ip = ipaddress.ip_address(address.split("%", 1)[0])
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            ip = ip.ipv4_mapped
        elif ip in _NAT64:
            ip = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    return ip.is_global and not ip.is_multicast


@dataclass(frozen=True)
class Target:
    """Destino conferido: a URL com o IP fixado e o nome original para `Host` e SNI."""

    url: str
    hostname: str
    https: bool

    @property
    def extensions(self) -> dict[str, str]:
        return {"sni_hostname": self.hostname} if self.https else {}


@dataclass(frozen=True)
class ConditionalGet:
    """Ponteiros condicionais que renovam um cache HTTP correto (Fase N+2).

    Enviados como `If-None-Match`/`If-Modified-Since`; quando o servidor responde 304,
    o ciclo é registrado como `not_modified` **sem** novo download.
    """

    etag: str | None = None
    last_modified: str | None = None


def _headers_for(conditional: ConditionalGet | None) -> dict[str, str]:
    """Cabeçalhos condicionais para GET com cache HTTP correto."""
    h: dict[str, str] = {}
    if conditional is not None:
        if conditional.etag:
            h["If-None-Match"] = conditional.etag
        if conditional.last_modified:
            h["If-Modified-Since"] = conditional.last_modified
    return h


@dataclass(frozen=True)
class FetchOk:
    """Download concluído com os ponteiros condicionais para o próximo ciclo."""

    content: bytes
    etag: str | None = None
    last_modified: str | None = None


@dataclass(frozen=True)
class FetchNotModified:
    """HTTP 304: nada foi transferido além dos cabeçalhos."""


async def resolve_public_target(url: str, resolve: Resolver = _system_resolver) -> Target:
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"}:
        raise FeedFetchError("o link precisa começar com https:// (ou http://)")
    if parts.username is not None or parts.password is not None:
        raise FeedFetchError("link com usuário e senha não é aceito")
    hostname = parts.hostname
    if not hostname:
        raise FeedFetchError("link inválido")
    default_port = 443 if parts.scheme == "https" else 80
    try:
        port = parts.port
    except ValueError:
        raise FeedFetchError("link inválido") from None
    if port not in (None, default_port):
        raise FeedFetchError("porta não permitida no link")
    try:
        addresses = await resolve(hostname, default_port)
    except OSError:
        raise FeedFetchError("não foi possível encontrar o endereço do link") from None
    if not addresses or not all(is_public_ip(a) for a in addresses):
        raise FeedFetchError("endereço recusado: o link não aponta para a internet pública")
    ip = addresses[0].split("%", 1)[0]
    host = f"[{ip}]" if ":" in ip else ip
    pinned = urlunsplit((parts.scheme, host, parts.path or "/", parts.query, ""))
    return Target(pinned, hostname, parts.scheme == "https")


def looks_like_xml(prefix: bytes) -> bool:
    """Começo do corpo é XML: declaração `<?xml` ou um elemento (nunca HTML)."""
    data = prefix
    for bom in _BOMS:
        if data.startswith(bom):
            if bom != _BOMS[0]:
                data = data.decode("utf-16", errors="ignore").encode()
            else:
                data = data[len(bom) :]
            break
    head = data.lstrip().lower()
    if head.startswith((b"<!doctype html", b"<html")):
        return False
    return head.startswith(b"<?xml") or (len(head) > 1 and head[:1] == b"<" and head[1:2].isalpha())


def _check_content_type(response: httpx2.Response) -> None:
    media = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if media in _XML_TYPES or media.endswith("+xml"):
        return
    raise FeedFetchError(f"o link não devolveu um XML (tipo {media[:40]})")


def _check_length(response: httpx2.Response, max_bytes: int) -> None:
    declared = response.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > max_bytes:
        raise FeedFetchError(_too_big(max_bytes))


def _too_big(max_bytes: int) -> str:
    return f"o feed passa de {max_bytes // (1024 * 1024)} MB"


class HttpFeedFetcher:
    def __init__(
        self,
        *,
        transport: httpx2.AsyncBaseTransport | None = None,
        resolver: Resolver = _system_resolver,
        max_bytes: int = IMPORTER_MAX_FEED_BYTES_DEFAULT,
        total_seconds: float = TOTAL_SECONDS,
        connect_seconds: float = CONNECT_SECONDS,
        read_seconds: float = READ_SECONDS,
    ) -> None:
        self._transport, self._resolve = transport, resolver
        self.max_bytes, self.total_seconds = max_bytes, total_seconds
        self.connect_seconds, self.read_seconds = connect_seconds, read_seconds

    async def fetch(self, url: str) -> bytes:
        """Caminho legado: devolve o corpo direto (o importador de planilha usa assim)."""
        result = await self.fetch_conditional(url)
        if isinstance(result, FetchNotModified):
            raise FeedFetchError("o link disse 304 sem ter sido consultado antes")
        return result.content

    async def fetch_conditional(
        self, url: str, *, conditional: ConditionalGet | None = None
    ) -> FetchOk | FetchNotModified:
        """GET condicional da Fase N+2: aceita 304 e devolve os ponteiros do próximo ciclo."""
        try:
            async with asyncio.timeout(self.total_seconds):
                return await self._follow(url, conditional)
        except TimeoutError as exc:
            raise FeedFetchError("o link não respondeu a tempo") from exc
        except httpx2.TimeoutException as exc:
            raise FeedFetchError("o link não respondeu a tempo") from exc
        except (httpx2.HTTPError, OSError) as exc:
            raise FeedFetchError("não foi possível acessar o link") from exc

    def _client(self) -> httpx2.AsyncClient:
        timeout = httpx2.Timeout(self.read_seconds, connect=self.connect_seconds)
        return httpx2.AsyncClient(
            transport=self._transport, timeout=timeout, follow_redirects=False,
            trust_env=False, headers={"User-Agent": USER_AGENT},
        )  # fmt: skip

    async def _follow(
        self, url: str, conditional: ConditionalGet | None
    ) -> FetchOk | FetchNotModified:
        current = url
        extra_headers = _headers_for(conditional)
        async with self._client() as client:
            for _ in range(MAX_REDIRECTS + 1):
                target = await resolve_public_target(current, self._resolve)
                headers = {"Host": target.hostname, **extra_headers}
                request = client.build_request(
                    "GET", target.url, headers=headers, extensions=target.extensions,
                )  # fmt: skip
                response = await client.send(request, stream=True)
                try:
                    if response.is_redirect:
                        location = response.headers.get("location")
                        if not location:
                            raise FeedFetchError("o link redirecionou sem destino")
                        current = urljoin(current, location)
                        continue
                    if response.status_code == _HTTP_NOT_MODIFIED:
                        return FetchNotModified()
                    if response.is_error:
                        raise FeedFetchError(f"o link respondeu com erro {response.status_code}")
                    _check_content_type(response)
                    _check_length(response, self.max_bytes)
                    content = await self._read(response)
                    return FetchOk(
                        content=content,
                        etag=response.headers.get("etag"),
                        last_modified=response.headers.get("last-modified"),
                    )
                finally:
                    await response.aclose()
        raise FeedFetchError(f"redirecionamentos demais (mais de {MAX_REDIRECTS})")

    async def _read(self, response: httpx2.Response) -> bytes:
        chunks: list[bytes] = []
        size, sniffed = 0, False
        async for chunk in response.aiter_bytes():
            size += len(chunk)
            if size > self.max_bytes:
                raise FeedFetchError(_too_big(self.max_bytes))
            chunks.append(chunk)
            if not sniffed and size >= SNIFF_BYTES:
                sniffed = self._sniff(chunks)
        if not sniffed:
            self._sniff(chunks)
        return b"".join(chunks)

    @staticmethod
    def _sniff(chunks: list[bytes]) -> bool:
        if not looks_like_xml(b"".join(chunks)[:SNIFF_BYTES]):
            raise FeedFetchError("o link não devolveu um XML")
        return True


@dataclass
class FakeFeedFetcher:
    """Para testes e para o ambiente de teste: nada sai para a internet."""

    pages: dict[str, bytes | Exception] = field(default_factory=dict)
    calls: list[str] = field(default_factory=list)

    async def fetch_conditional(
        self, url: str, *, conditional: ConditionalGet | None = None
    ) -> FetchOk | FetchNotModified:
        content = await self.fetch(url)
        return FetchOk(content=content)

    async def fetch(self, url: str) -> bytes:
        self.calls.append(url)
        page = self.pages.get(url, FeedFetchError("o link respondeu com erro 404"))
        if isinstance(page, Exception):
            raise page
        return page
