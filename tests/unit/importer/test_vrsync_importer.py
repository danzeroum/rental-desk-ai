"""Importador de feed XML VRSync / CanalPro (D118): portões 1 a 5.

1. Segurança: XML sem DTD/entidades; link com as travas anti-SSRF, IP fixado, tipo e tamanho.
2. Paridade: feed → `.xlsx` oficial → leitura oficial devolve exatamente o que foi convertido.
3. Anti-alucinação por classe: comodidade, política, infraestrutura coletiva, temporada.
4. Dinheiro e codificação: `Decimal`, separadores, IPTU anual, windows-1252, BOM.
5. Robustez e limites: limite de imóveis sem corte silencioso, reconciliação, CLI.
"""

from __future__ import annotations

import asyncio
import json
import zipfile
from collections.abc import AsyncIterator, Callable
from dataclasses import astuple
from datetime import date
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from typing import Any

import httpx2
import pytest

from app.adapters.feed_fetch import (
    FeedFetchError,
    HttpFeedFetcher,
    is_public_ip,
    looks_like_xml,
    resolve_public_target,
)
from app.adapters.link_checker import FakeLinkChecker, Resolver
from app.core.config import (
    IMPORTER_MAX_FEED_BYTES_CEILING,
    IMPORTER_MAX_FEED_BYTES_DEFAULT,
    IMPORTER_MAX_FEED_BYTES_FLOOR,
    ImporterSettings,
)
from app.domain.catalog import PropertyData, PropertyType
from app.domain.modality import Modality
from app.importer.__main__ import main as importer_cli
from app.importer.analyze import analyze_workbook
from app.importer.vrsync import (
    COLLECTIVE_INFRASTRUCTURE,
    MAX_TITLE,
    Reason,
    VRSyncError,
    amenities,
    convert_feed,
    decode_feed,
    monthly_from_yearly,
    parse_amount,
    parse_feed,
    property_type,
)
from app.importer.vrsync_service import check_feed, prepare_feed_import

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "vrsync"
TODAY = date(2026, 12, 17)
PUBLIC_IP = "93.184.216.34"
AMENITY_FIELDS = (
    "has_pool", "accepts_pets", "allows_parties", "ac_in_bedrooms", "has_wifi", "has_barbecue",
    "furnished",
)  # fmt: skip


def feed(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def _listing(code: str, extra: str = "", *, transaction: str = "For Sale") -> str:
    return (
        f"<Listing><ListingID>{code}</ListingID><Title>Imóvel {code}</Title>"
        f"<TransactionType>{transaction}</TransactionType>"
        f"<DetailViewUrl>https://example.com/{code}</DetailViewUrl>"
        f'<Details><ListPrice currency="BRL">100000</ListPrice>{extra}</Details></Listing>'
    )


def _feed(*listings: str) -> bytes:
    body = "".join(listings)
    return f"<ListingDataFeed><Listings>{body}</Listings></ListingDataFeed>".encode()


def _by_code(content: bytes) -> dict[str, PropertyData]:
    return {p.code: p for p in convert_feed(content).data.properties}


# --- Portão 1 · Segurança -------------------------------------------------------------------


@pytest.mark.parametrize("name", ["feed_xxe.xml", "feed_billion_laughs.xml"])
def test_dtd_and_entities_are_refused(name: str) -> None:
    with pytest.raises(VRSyncError, match="DTD ou entidades"):
        convert_feed(feed(name))


def test_external_dtd_is_refused_without_fetching() -> None:
    content = (
        b'<?xml version="1.0"?><!DOCTYPE ListingDataFeed SYSTEM "http://169.254.169.254/x.dtd">'
        b"<ListingDataFeed><Listings/></ListingDataFeed>"
    )
    with pytest.raises(VRSyncError, match="DTD ou entidades"):
        parse_feed(content)


def test_xxe_payload_never_reaches_the_workbook() -> None:
    with pytest.raises(VRSyncError):
        check_feed(feed("feed_xxe.xml"), today=TODAY)


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1", "10.0.0.5", "172.16.0.1", "192.168.1.1", "169.254.169.254", "0.0.0.0",  # noqa: S104
        "100.64.0.1", "224.0.0.1", "255.255.255.255", "::1", "fe80::1", "fc00::1", "::",
        "::ffff:127.0.0.1", "::ffff:10.0.0.1", "64:ff9b::7f00:1", "64:ff9b::a9fe:a9fe",
        "ff02::1",
    ],
)  # fmt: skip
def test_non_public_addresses_are_refused(address: str) -> None:
    assert not is_public_ip(address)


@pytest.mark.parametrize("address", [PUBLIC_IP, "2606:4700:4700::1111", "::ffff:93.184.216.34"])
def test_public_addresses_are_accepted(address: str) -> None:
    assert is_public_ip(address)


def _resolver(*answers: list[str]) -> Callable[[str, int], object]:
    """Resolver falso: cada chamada devolve a próxima resposta (a última se repete)."""
    queue = list(answers)
    calls: list[str] = []

    async def resolve(host: str, port: int) -> list[str]:
        calls.append(host)
        return queue.pop(0) if len(queue) > 1 else queue[0]

    resolve.calls = calls  # type: ignore[attr-defined]
    return resolve


@pytest.mark.parametrize(
    ("url", "message"),
    [
        ("ftp://example.com/feed.xml", "https://"),
        ("file:///etc/passwd", "https://"),
        ("gopher://example.com/", "https://"),
        ("https://user:secret@example.com/feed.xml", "usuário e senha"),
        ("https://example.com:8443/feed.xml", "porta"),
        ("http://example.com:22/feed.xml", "porta"),
        ("https:///feed.xml", "inválido"),
    ],
)
async def test_unsafe_links_are_refused_before_resolving(url: str, message: str) -> None:
    resolve = _resolver([PUBLIC_IP])
    with pytest.raises(FeedFetchError, match=message):
        await resolve_public_target(url, resolve)  # type: ignore[arg-type]


async def test_every_resolved_address_must_be_public() -> None:
    mixed = _resolver([PUBLIC_IP, "10.0.0.7"])
    with pytest.raises(FeedFetchError, match="internet pública"):
        await resolve_public_target("https://example.com/feed.xml", mixed)  # type: ignore[arg-type]


async def test_dns_failure_is_a_clear_error() -> None:
    async def broken(host: str, port: int) -> list[str]:
        raise OSError("nxdomain")

    with pytest.raises(FeedFetchError, match="endereço do link"):
        await resolve_public_target("https://example.com/feed.xml", broken)


Handler = Callable[[httpx2.Request], httpx2.Response]


def _fetcher(handler: Handler, resolve: object, **kwargs: Any) -> HttpFeedFetcher:
    resolver: Resolver = resolve  # type: ignore[assignment]
    return HttpFeedFetcher(transport=httpx2.MockTransport(handler), resolver=resolver, **kwargs)


def _xml_response(body: bytes = b"<ListingDataFeed/>", **headers: str) -> httpx2.Response:
    return httpx2.Response(
        200, content=body, headers={"content-type": "application/xml", **headers}
    )


async def test_connection_goes_to_the_checked_ip_with_host_and_sni() -> None:
    """IP fixado contra DNS rebinding: a conexão vai ao IP conferido, o nome segue no Host
    e no SNI (o certificado continua conferido pelo nome)."""
    seen: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return _xml_response()

    rebinding = _resolver([PUBLIC_IP], ["127.0.0.1"])
    body = await _fetcher(handler, rebinding).fetch("https://feeds.example.com/a/b.xml?t=1")
    assert body == b"<ListingDataFeed/>"
    (request,) = seen
    assert request.url.host == PUBLIC_IP and request.url.path == "/a/b.xml"
    assert request.url.query == b"t=1"
    assert request.headers["host"] == "feeds.example.com"
    assert request.extensions["sni_hostname"] == "feeds.example.com"
    assert rebinding.calls == ["feeds.example.com"]  # type: ignore[attr-defined]


async def test_ipv6_target_is_bracketed() -> None:
    seen: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return _xml_response()

    await _fetcher(handler, _resolver(["2606:4700:4700::1111"])).fetch("http://example.com/f")
    assert seen[0].url.host == "2606:4700:4700::1111"
    assert "sni_hostname" not in seen[0].extensions


async def test_each_redirect_is_checked_again() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(302, headers={"location": "http://metadata.internal/latest"})

    resolve = _resolver([PUBLIC_IP], ["169.254.169.254"])
    with pytest.raises(FeedFetchError, match="internet pública"):
        await _fetcher(handler, resolve).fetch("https://example.com/feed.xml")


async def test_redirect_to_other_scheme_is_refused() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(301, headers={"location": "file:///etc/passwd"})

    with pytest.raises(FeedFetchError, match="https://"):
        await _fetcher(handler, _resolver([PUBLIC_IP])).fetch("https://example.com/feed.xml")


async def test_up_to_three_redirects_then_refuse() -> None:
    hops: list[str] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        hops.append(request.url.path)
        step = len(hops)
        if step <= 3:
            return httpx2.Response(302, headers={"location": f"/salto{step}"})
        return _xml_response()

    fetcher = _fetcher(handler, _resolver([PUBLIC_IP]))
    assert await fetcher.fetch("https://example.com/feed.xml") == b"<ListingDataFeed/>"
    assert hops == ["/feed.xml", "/salto1", "/salto2", "/salto3"]

    def loop(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(302, headers={"location": "/de-novo"})

    with pytest.raises(FeedFetchError, match="redirecionamentos demais"):
        await _fetcher(loop, _resolver([PUBLIC_IP])).fetch("https://example.com/feed.xml")


@pytest.mark.parametrize(
    ("content_type", "body"),
    [
        ("text/html; charset=utf-8", b"<ListingDataFeed/>"),
        ("application/json", b"<ListingDataFeed/>"),
        ("image/jpeg", b"<ListingDataFeed/>"),
        ("text/plain", b"<!DOCTYPE html><html><body>login</body></html>"),
        ("application/octet-stream", b"PK\x03\x04 planilha zipada"),
        ("", b"   <html><head>"),
    ],
)
async def test_non_xml_responses_are_refused(content_type: str, body: bytes) -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, content=body, headers={"content-type": content_type})

    with pytest.raises(FeedFetchError, match="não devolveu um XML"):
        await _fetcher(handler, _resolver([PUBLIC_IP])).fetch("https://example.com/feed.xml")


@pytest.mark.parametrize(
    "prefix",
    [b"<?xml version='1.0'?><a/>", b"\xef\xbb\xbf<?xml version='1.0'?>", b"\n  <ListingDataFeed>",
     "<?xml version='1.0'?>".encode("utf-16")],
)  # fmt: skip
def test_xml_prefixes_are_recognized(prefix: bytes) -> None:
    assert looks_like_xml(prefix)


async def test_http_errors_are_reported_without_the_link() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(403, content=b"forbidden")

    with pytest.raises(FeedFetchError) as caught:
        await _fetcher(handler, _resolver([PUBLIC_IP])).fetch("https://example.com/f?token=abc")
    assert "403" in str(caught.value) and "token" not in str(caught.value)


async def test_declared_length_over_the_limit_is_refused_before_reading() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return _xml_response(b"<a/>", **{"content-length": str(2 * 1024 * 1024)})

    fetcher = _fetcher(handler, _resolver([PUBLIC_IP]), max_bytes=1024 * 1024)
    with pytest.raises(FeedFetchError, match="passa de 1 MB"):
        await fetcher.fetch("https://example.com/feed.xml")


async def test_endless_stream_is_cut_while_downloading() -> None:
    sent: list[int] = []
    chunk = b"<x>" + b"a" * (64 * 1024 - 7) + b"</x>"

    async def endless() -> AsyncIterator[bytes]:
        yield b"<?xml version='1.0'?><ListingDataFeed>"
        while True:
            sent.append(len(chunk))
            yield chunk

    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, content=endless(), headers={"content-type": "text/xml"})

    fetcher = _fetcher(handler, _resolver([PUBLIC_IP]), max_bytes=1024 * 1024)
    with pytest.raises(FeedFetchError, match="passa de 1 MB"):
        await fetcher.fetch("https://example.com/feed.xml")
    assert sum(sent) <= 1024 * 1024 + len(chunk)


async def test_total_time_limit() -> None:
    async def slow() -> AsyncIterator[bytes]:
        yield b"<ListingDataFeed>"
        await asyncio.sleep(5)
        yield b"</ListingDataFeed>"

    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, content=slow(), headers={"content-type": "text/xml"})

    fetcher = _fetcher(handler, _resolver([PUBLIC_IP]), total_seconds=0.2)
    with pytest.raises(FeedFetchError, match="não respondeu a tempo"):
        await fetcher.fetch("https://example.com/feed.xml")


async def test_network_failure_is_a_clear_error() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("recusado", request=request)

    with pytest.raises(FeedFetchError, match="não foi possível acessar"):
        await _fetcher(handler, _resolver([PUBLIC_IP])).fetch("https://example.com/feed.xml")


def test_fetcher_ignores_proxy_and_has_phase_timeouts() -> None:
    client = HttpFeedFetcher()._client()
    assert client.timeout.connect == 5.0 and client.timeout.read == 20.0
    assert client.follow_redirects is False and client.trust_env is False


# --- Portão 2 · Paridade ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "name",
    ["feed_com_namespace.xml", "feed_sem_namespace.xml", "feed_casos_de_fora.xml",
     "feed_comodidades.xml", "feed_windows1252.xml"],
)  # fmt: skip
def test_official_reader_returns_exactly_what_was_converted(name: str) -> None:
    result = check_feed(feed(name), today=TODAY)
    assert result.ok and result.validation.errors == []
    read_back = analyze_workbook(result.xlsx, today=TODAY)
    assert [astuple(p) for p in read_back.data.properties] == [
        astuple(p) for p in result.conversion.data.properties
    ]
    assert read_back.data.catalog_hash() == result.report.catalog_hash


def test_namespace_does_not_change_the_result() -> None:
    with_ns = feed("feed_com_namespace.xml")
    without_ns = with_ns.replace(b' xmlns="http://www.vivareal.com/schemas/1.0/VRSync"', b"")
    assert without_ns != with_ns
    assert convert_feed(with_ns).data == convert_feed(without_ns).data


def test_namespaced_feed_maps_every_field() -> None:
    props = _by_code(feed("feed_com_namespace.xml"))
    vd, la, vl = props["VD001"], props["LA002"], props["VL003"]
    assert vd.title == "Apartamento 3 dormitórios frente ao mar"
    assert (vd.neighborhood, vd.property_type, vd.modalities) == (
        "Riviera de São Lourenço",
        PropertyType.APARTAMENTO,
        (Modality.VENDA,),
    )
    assert (vd.sale_price_cents, vd.condo_fee_cents, vd.iptu_cents) == (
        150_000_000,
        125_050,
        30_000,
    )
    assert (vd.bedrooms, vd.suites, vd.bathrooms, vd.parking_spots) == (3, 1, 2, 2)
    assert vd.photos_url == "https://example.com/imovel/vd001"
    assert la.photos_url == "https://example.com/fotos/la002-1.jpg"
    assert (la.monthly_rent_cents, la.iptu_cents, la.sale_price_cents) == (450_000, 15_000, None)
    assert vl.modalities == (Modality.LOCACAO_ANUAL, Modality.VENDA)
    assert (vl.sale_price_cents, vl.monthly_rent_cents, vl.iptu_cents) == (
        98_000_000,
        350_000,
        10_000,
    )


def test_title_fallback_is_type_and_neighborhood() -> None:
    props = _by_code(feed("feed_sem_namespace.xml"))
    assert props["SN-11"].title == "Comercial - Centro"
    assert props["SN-10"].property_type is PropertyType.TERRENO


def test_report_reconciles_and_counts_by_modality() -> None:
    report = check_feed(feed("feed_com_namespace.xml"), today=TODAY).report
    assert (report.total_listings_lidos, report.total_validos, report.total_excluidos) == (3, 3, 0)
    assert report.por_modalidade == {"venda": 1, "locacao_anual": 1, "venda_e_locacao_anual": 1}
    assert len(report.source_sha256) == 64 and len(report.xlsx_sha256 or "") == 64


# --- Portão 3 · Anti-alucinação por classe ----------------------------------------------------


def test_collective_infrastructure_never_marks_the_unit() -> None:
    cm01 = _by_code(feed("feed_comodidades.xml"))["CM01"]
    assert all(getattr(cm01, f) is None for f in AMENITY_FIELDS)


def test_explicit_unit_attributes_and_policies_are_marked() -> None:
    cm02 = _by_code(feed("feed_comodidades.xml"))["CM02"]
    assert all(getattr(cm02, f) is True for f in AMENITY_FIELDS)


@pytest.mark.parametrize("phrase", sorted(COLLECTIVE_INFRASTRUCTURE))
def test_each_blocked_phrase_marks_nothing(phrase: str) -> None:
    assert amenities([phrase, phrase.title(), phrase.upper()]) == {}


@pytest.mark.parametrize(
    "phrase",
    ["Pet Friendly Area", "Festas", "Pet", "Piscina coletiva", "Salão de Festa",
     "Churrasqueira Coletiva", "Air Conditioning", "Ar-condicionado", "Pool Table"],
)  # fmt: skip
def test_partial_or_generic_phrases_mark_nothing(phrase: str) -> None:
    assert amenities([phrase]) == {}


def test_amenities_never_say_no() -> None:
    props = convert_feed(feed("feed_com_namespace.xml")).data.properties
    assert all(getattr(p, f) is not False for p in props for f in AMENITY_FIELDS)


def test_season_capacity_and_beach_are_never_invented() -> None:
    conversion = convert_feed(feed("feed_casos_de_fora.xml"))
    assert all(
        p.max_guests is None and p.beach_distance_m is None and p.public_notes is None
        and Modality.TEMPORADA not in p.modalities
        for p in conversion.data.properties
    )  # fmt: skip
    assert conversion.data.rates == [] and conversion.data.blocks == []
    excluded = conversion.report.exclusoes
    assert sorted(excluded[Reason.TEMPORADA]) == ["DI05", "TP06"]


def test_daily_rent_never_becomes_monthly_rent() -> None:
    sd07 = _by_code(feed("feed_casos_de_fora.xml"))["SD07"]
    assert sd07.modalities == (Modality.VENDA,) and sd07.monthly_rent_cents is None


def test_description_contact_and_address_never_reach_the_workbook() -> None:
    xlsx = check_feed(feed("feed_com_namespace.xml"), today=TODAY).xlsx
    with zipfile.ZipFile(BytesIO(xlsx)) as book:
        text = "".join(book.read(n).decode("utf-8", "ignore") for n in book.namelist())
    for leaked in ("corretor@example.com", "Corretor de Exemplo", "Ligue para o corretor",
                   "Rua Fictícia", "contato@example.com", "Bertioga"):  # fmt: skip
        assert leaked not in text


@pytest.mark.parametrize(
    ("text", "expected"),
    [("Residential / Apartment", PropertyType.APARTAMENTO),
     ("Residential / Home", PropertyType.CASA),
     ("Residential / Land Lot", PropertyType.TERRENO),
     ("Commercial / Office", PropertyType.COMERCIAL),
     ("Residential / Farm Ranch", None), ("", None), (None, None)],
)  # fmt: skip
def test_property_type_only_from_known_words(text: str | None, expected: object) -> None:
    assert property_type(text) is expected


def test_unknown_type_without_title_is_excluded_not_invented() -> None:
    report = convert_feed(feed("feed_casos_de_fora.xml")).report
    assert "NT12" in report.exclusoes[Reason.CAMPOS]


# --- Portão 4 · Dinheiro e codificação ---------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1.500.000,00", "1500000.00"), ("1,500,000.00", "1500000.00"),
        ("R$ 4.500,00", "4500.00"), ("4500,5", "4500.50"), ("3500.00", "3500.00"),
        ("3500.5", "3500.50"), ("1.200", "1200.00"), ("1.500.000", "1500000.00"),
        ("980000", "980000.00"), ("R$\u00a01.234,56", "1234.56"), ("0,01", "0.01"),
        ("0", None), ("0,00", None), ("-2500", None), ("sob consulta", None), ("", None),
        (None, None), ("1,2,3", None), ("1.20.0", None), ("12.345,678", None),
        ("1.234,5.6", None), ("1e5", None), ("R$", None), ("1,234.567", None),
    ],
)  # fmt: skip
def test_money_parsing(text: str | None, expected: str | None) -> None:
    assert parse_amount(text) == (Decimal(expected) if expected else None)


@pytest.mark.parametrize(
    ("yearly", "monthly"),
    [("3600", "300.00"), ("1000", "83.33"), ("1000.06", "83.34"), ("0.06", "0.01"),
     ("100.02", "8.34"), ("1234.50", "102.88")],
)  # fmt: skip
def test_yearly_iptu_is_divided_by_twelve_half_up(yearly: str, monthly: str) -> None:
    assert monthly_from_yearly(Decimal(yearly)) == Decimal(monthly)


FEE = "PropertyAdministrationFee"


def test_iptu_and_condo_periods() -> None:
    props = _by_code(
        _feed(
            _listing("A1", '<Iptu currency="BRL" period="Yearly">1.000,06</Iptu>'),
            _listing("A2", '<Iptu currency="BRL">85,50</Iptu>'),
            _listing("A3", '<YearlyTax currency="BRL" period="Monthly">90</YearlyTax>'),
            _listing("A4", '<Iptu currency="BRL" period="Weekly">10</Iptu>'),
            _listing("A5", f'<{FEE} currency="USD">900</{FEE}>'),
            _listing("A6", f'<{FEE} period="Yearly">12000</{FEE}>'),
        )
    )  # fmt: skip
    assert [props[c].iptu_cents for c in ("A1", "A2", "A3", "A4")] == [8334, 8550, 9000, None]
    assert props["A5"].condo_fee_cents is None and props["A6"].condo_fee_cents == 100_000


def test_foreign_currency_is_absent_not_converted() -> None:
    assert "US11" in convert_feed(feed("feed_casos_de_fora.xml")).report.exclusoes[Reason.SEM_PRECO]


@pytest.mark.parametrize(
    "name",
    ["feed_windows1252.xml", "feed_iso88591_declarado.xml", "feed_utf8_bom.xml",
     "feed_utf8_declarado_cp1252.xml"],
)  # fmt: skip
def test_encodings_keep_accents_quotes_and_dash(name: str) -> None:
    (prop,) = convert_feed(feed(name)).data.properties
    assert prop.title == "Casa \u201cpé na areia\u201d \u2013 São Lourenço"
    assert prop.neighborhood == "São Lourenço \u2013 Módulo 08"
    assert prop.sale_price_cents == 150_050


def test_decode_order() -> None:
    assert decode_feed("<a>ã</a>".encode()) == "<a>ã</a>"
    assert decode_feed("<a>ã\u2013</a>".encode("windows-1252")) == "<a>ã\u2013</a>"
    assert decode_feed(b'<?xml version="1.0" encoding="x-desconhecido"?><a/>').endswith("<a/>")
    with pytest.raises(VRSyncError, match="UTF-8"):
        decode_feed(b"\xef\xbb\xbf<a>\xff</a>")


# --- Portão 5 · Robustez e limites --------------------------------------------------------------


def test_every_exclusion_reason_and_reconciliation() -> None:
    report = convert_feed(feed("feed_casos_de_fora.xml")).report
    assert report.total_listings_lidos == 14 and report.total_validos == 3
    assert report.reconciles and report.total_excluidos == 11
    assert report.exclusoes == {
        Reason.CAMPOS: ["#10", "NT12", "TT13"],
        Reason.CODIGO_DUPLICADO: ["OK01"],
        Reason.CODIGO_INVALIDO: ["AP 10/B"],
        Reason.SEM_LINK_FOTOS: ["SL08"],
        Reason.SEM_PRECO: ["SP02", "SP03", "US11"],
        Reason.TEMPORADA: ["DI05", "TP06"],
    }
    assert report.por_modalidade == {"venda": 2, "locacao_anual": 1, "venda_e_locacao_anual": 0}


def test_duplicate_keeps_the_first_valid_occurrence() -> None:
    content = _feed(
        _listing("D1").replace("100000", "0"),  # primeira inválida (sem preço)
        _listing("d1").replace("100000", "200000"),
        _listing("D1").replace("100000", "300000"),
    )
    conversion = convert_feed(content)
    (prop,) = conversion.data.properties
    assert prop.sale_price_cents == 20_000_000
    assert conversion.report.exclusoes == {
        Reason.SEM_PRECO: ["D1"],
        Reason.CODIGO_DUPLICADO: ["D1"],
    }


def test_over_the_limit_fails_instead_of_cutting() -> None:
    content = _feed(*(_listing(f"L{n:03d}") for n in range(101)))
    with pytest.raises(VRSyncError, match="101 imóveis válidos e o limite é 100"):
        convert_feed(content, max_properties=100)
    assert len(convert_feed(content, max_properties=101).data.properties) == 101


def test_excluded_listings_do_not_count_against_the_limit() -> None:
    content = _feed(
        *(_listing(f"L{n:03d}") for n in range(100)), _listing("SEM", "").replace("100000", "0")
    )
    assert len(convert_feed(content, max_properties=100).data.properties) == 100


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (b"", "vazio"), (b"   \n", "vazio"), (b"<ListingDataFeed><Listings>", "malformado"),
        (b"<html><body/></html>", "não é um feed VRSync"),
        (b"<ListingDataFeed/>", "<Listings>"),
        (b"<ListingDataFeed><Listings/></ListingDataFeed>", "nenhum imóvel"),
    ],
)  # fmt: skip
def test_broken_feeds_fail_with_a_clear_message(content: bytes, message: str) -> None:
    with pytest.raises(VRSyncError, match=message):
        convert_feed(content)


def test_size_limit_is_checked_before_parsing() -> None:
    with pytest.raises(VRSyncError, match="passa de 1 MB"):
        convert_feed(b" " * (1024 * 1024 + 1), max_bytes=1024 * 1024)


def test_long_title_and_neighborhood_become_warnings() -> None:
    long_title = "Casa ampla " * 20
    content = _feed(
        _listing("T1").replace("Imóvel T1", long_title)
        + ""
    ).replace(b"</Details>", b"</Details><Location><Neighborhood>" + b"B" * 121
              + b"</Neighborhood></Location>")  # fmt: skip
    result = check_feed(content, today=TODAY)
    (prop,) = result.conversion.data.properties
    assert len(prop.title) <= MAX_TITLE and prop.title.endswith("…")
    assert prop.neighborhood is None
    assert result.ok and len(result.report.avisos) == 2


def test_absurd_counts_are_left_empty() -> None:
    props = _by_code(_feed(_listing("C1", "<Bedrooms>99999</Bedrooms><Bathrooms>2.5</Bathrooms>")))
    assert props["C1"].bedrooms is None and props["C1"].bathrooms is None


def test_exclusions_show_up_as_draft_warnings() -> None:
    result = check_feed(feed("feed_casos_de_fora.xml"), today=TODAY)
    messages = [w.message for w in result.validation.warnings]
    assert any("Imóveis no feed: 14" in m for m in messages)
    assert any("temporada ou diária" in m and "DI05" in m for m in messages)


async def test_prepare_feed_import_uses_the_official_link_checker() -> None:
    checker = FakeLinkChecker()
    result = await prepare_feed_import(
        feed("feed_sem_namespace.xml"), today=TODAY, link_checker=checker
    )
    assert result.ok and result.report.total_validos == 2


def test_feed_size_setting_bounds(monkeypatch: pytest.MonkeyPatch) -> None:
    assert ImporterSettings().importer_max_feed_bytes == IMPORTER_MAX_FEED_BYTES_DEFAULT
    for bad in (IMPORTER_MAX_FEED_BYTES_FLOOR - 1, IMPORTER_MAX_FEED_BYTES_CEILING + 1):
        monkeypatch.setenv("IMPORTER_MAX_FEED_BYTES", str(bad))
        with pytest.raises(ValueError):
            ImporterSettings()


# --- Linha de comando ----------------------------------------------------------------------------


def test_cli_convert_writes_workbook_and_report(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out, report = tmp_path / "imoveis.xlsx", tmp_path / "relatorio.json"
    source = FIXTURES / "feed_casos_de_fora.xml"
    args = ["vrsync-convert", str(source), "--out", str(out), "--report", str(report)]
    assert importer_cli(args) == 0
    printed = capsys.readouterr().out
    assert "Imóveis no feed: 14 · entram: 3 · de fora: 11 (confere)" in printed
    assert "Validador oficial: 0 erros" in printed
    data = json.loads(report.read_text(encoding="utf-8"))
    assert data["reconcilia"] is True and data["total_validos"] == 3
    assert data["exclusoes"]["sem_preco"] == {"total": 3, "amostra": ["SP02", "SP03", "US11"]}
    written = analyze_workbook(out.read_bytes(), today=TODAY)
    assert written.data.catalog_hash() == data["catalog_hash"]


def test_cli_check_writes_nothing(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert importer_cli(["check-vrsync", str(FIXTURES / "feed_com_namespace.xml")]) == 0
    assert "SHA-256 do XML" in capsys.readouterr().out
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("name", ["feed_xxe.xml", "feed_billion_laughs.xml", "nao-existe.xml"])
def test_cli_fails_with_nonzero_exit(
    name: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "x.xlsx"
    assert importer_cli(["vrsync-convert", str(FIXTURES / name), "--out", str(out)]) == 1
    assert "ERRO" in capsys.readouterr().err and not out.exists()


def test_cli_checks_file_size_before_reading(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("IMPORTER_MAX_FEED_BYTES", str(IMPORTER_MAX_FEED_BYTES_FLOOR))
    big = tmp_path / "grande.xml"
    big.write_bytes(b" " * (IMPORTER_MAX_FEED_BYTES_FLOOR + 1))
    assert importer_cli(["check-vrsync", str(big)]) == 1
    assert "passa de 1 MB" in capsys.readouterr().err


def test_cli_over_the_property_limit_exits_nonzero(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("IMPORTER_MAX_PROPERTIES", "100")
    source = tmp_path / "feed.xml"
    source.write_bytes(_feed(*(_listing(f"L{n:03d}") for n in range(101))))
    out = tmp_path / "x.xlsx"
    assert importer_cli(["vrsync-convert", str(source), "--out", str(out)]) == 1
    assert "IMPORTER_MAX_PROPERTIES" in capsys.readouterr().err and not out.exists()


def test_cli_invalid_feed_size_setting_exits_two(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("IMPORTER_MAX_FEED_BYTES", "10")
    assert importer_cli(["check-vrsync", str(FIXTURES / "feed_com_namespace.xml")]) == 2
    assert "IMPORTER_MAX_FEED_BYTES" in capsys.readouterr().err
