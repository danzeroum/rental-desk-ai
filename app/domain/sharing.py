"""Divulgação do imóvel: Tela-Ponte `/i/{slug}/{ref}` e redirect fechado (D129). Puro, sem I/O.

- **DMN-04** (`decide_listing`): imóvel aprovado e no ar → Tela-Ponte; já publicado e retirado
  (tenant atendendo) → fallback gentil; referência que nunca foi ao ar, imobiliária suspensa ou
  arquivada (D097) ou qualquer dúvida → 404 sem dizer por quê.
- **Telemetria anônima:** a origem (`?src=`) passa por lista fechada; o tipo de visitante é
  classificado em memória pelo User-Agent, que nunca é guardado. Só categorias vão ao banco.
- **D101:** a vista pública usa só bairro, região e atributos aprovados. Rua, número, CEP e
  observações livres do cadastro nunca entram (nem no título, se ele os repetir).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Final
from urllib.parse import quote, urlsplit

from app.domain.catalog import TYPE_LABELS, PropertyData
from app.domain.modality import Modality
from app.domain.render import brl, plural


class Source(StrEnum):
    """Origem do acesso (`?src=`), lista fechada; o resto vira `direto`."""

    PLACA = "placa"
    SOCIAL = "social"
    PDF = "pdf"
    BIO = "bio"
    PORTAL = "portal"
    DIRETO = "direto"


class VisitorBucket(StrEnum):
    HUMANO = "visitante_humano"
    PREVIEW = "preview_social"
    """Robô de prévia de link (WhatsApp, Facebook, X, Telegram, LinkedIn, Slack...)."""
    OUTRO = "outro"
    """Outros robôs, rastreadores e clientes sem navegador."""


class EventType(StrEnum):
    VIEW = "view"
    PREVIEW_SOCIAL = "preview_social"
    CLICK_WHATSAPP = "click_whatsapp"
    CLICK_SITE = "click_site"
    FALLBACK_VIEW = "fallback_view"
    GALLERY_SWIPED = "gallery_swiped"
    """D139: os três eventos da Ficha Web (galeria e chat), agregados como os demais."""
    FAQ_CHIP_CLICKED = "faq_chip_clicked"
    HANDOFF_CTA_CLICKED = "handoff_cta_clicked"


class Destination(StrEnum):
    """Destinos do redirect fechado `/go/{destino}`: qualquer outro valor é 404."""

    WHATSAPP = "whatsapp"
    SITE = "site"


class Availability(StrEnum):
    ACTIVE = "ativo"
    WITHDRAWN = "retirado"
    NOT_FOUND = "inexistente"


SOURCE_LABELS: Final = {
    Source.PLACA: "Placa", Source.SOCIAL: "Redes sociais", Source.PDF: "Ficha PDF",
    Source.BIO: "Bio", Source.PORTAL: "Portal", Source.DIRETO: "Direto",
}  # fmt: skip
CLICK_EVENTS: Final = {
    Destination.WHATSAPP: EventType.CLICK_WHATSAPP,
    Destination.SITE: EventType.CLICK_SITE,
}

PUBLIC_SEAL: Final = "Valor conferido na ficha aprovada · Atendimento 24h"
"""Selo público (D129). O pedido trazia "Valor e disponibilidade conferidos · Plantão 24h": a
disponibilidade depende do corretor (CAPACIDADES C04/C07) e o 24 h é do atendimento automático
(C01), não de um plantão humano."""
SUBJECT_NOTICE: Final = "Valores e disponibilidade sujeitos à confirmação do corretor."
SEASON_FALLBACK: Final = "Temporada: o valor depende das datas; o corretor confirma."
WITHDRAWN_HEADLINE: Final = "Este imóvel não consta mais neste plantão — veja opções semelhantes"
WHATSAPP_GREETING: Final = "Olá! Vi o imóvel cód. {ref} e quero saber mais."
DEAL_LABELS: Final = {
    Modality.VENDA: "VENDE-SE", Modality.LOCACAO_ANUAL: "ALUGA-SE", Modality.TEMPORADA: "TEMPORADA",
}  # fmt: skip
DEAL_ORDER: Final = (Modality.VENDA, Modality.LOCACAO_ANUAL, Modality.TEMPORADA)
MAX_SIMILAR: Final = 3
PRICE_BAND: Final = 0.3
"""Faixa das sugestões do fallback: até 30% acima ou abaixo do valor principal."""

_REF: Final = re.compile(r"^[A-Z0-9][A-Z0-9_-]{0,19}$")
"""O mesmo formato de código que a planilha aceita (`property.code`)."""
_PREVIEW_AGENTS: Final = (
    "whatsapp", "facebookexternalhit", "facebot", "facebookcatalog", "twitterbot", "telegrambot",
    "linkedinbot", "slackbot", "slack-imgproxy", "discordbot", "skypeuripreview", "pinterestbot",
    "redditbot", "embedly", "vkshare", "snapchat", "iframely",
)  # fmt: skip
_OTHER_AGENTS: Final = (
    "bot", "crawl", "spider", "slurp", "curl/", "wget/", "python-", "httpx", "aiohttp", "okhttp",
    "go-http-client", "java/", "libwww", "headless", "scrapy", "lighthouse", "preview", "fetch",
    "monitor", "uptime", "postman", "insomnia", "node-fetch", "axios", "ruby", "perl",
)  # fmt: skip
_BROWSER_MARKERS: Final = ("mozilla/", "opera/")
_IMAGE_EXTENSIONS: Final = (".jpg", ".jpeg", ".png", ".webp")
_URL_FORBIDDEN: Final = re.compile(r"[\s\"'<>\\`{}|^]")


# --- Entrada: origem, referência, visitante --------------------------------------------------


def parse_source(raw: str | None) -> Source:
    """`?src=` → origem da lista fechada; vazio, desconhecido ou malformado → `direto`."""
    text = (raw or "").strip().lower()
    try:
        return Source(text)
    except ValueError:
        return Source.DIRETO


def parse_ref(raw: str) -> str | None:
    """Código do imóvel na URL (maiúsculas ou minúsculas) → código canônico; senão `None`."""
    text = raw.strip().upper()
    return text if _REF.match(text) else None


def parse_destination(raw: str) -> Destination | None:
    try:
        return Destination(raw)
    except ValueError:
        return None


def classify_visitor(user_agent: str | None) -> VisitorBucket:
    """Classifica em memória, sem guardar o User-Agent. Prévia de rede social primeiro (o
    WhatsApp usa "WhatsApp/2..."), depois qualquer robô ou cliente sem navegador; o que sobra
    com cara de navegador é visitante humano. Vazio é `outro`."""
    agent = (user_agent or "").strip().lower()[:512]
    if not agent:
        return VisitorBucket.OUTRO
    if any(token in agent for token in _PREVIEW_AGENTS):
        return VisitorBucket.PREVIEW
    if any(token in agent for token in _OTHER_AGENTS):
        return VisitorBucket.OUTRO
    if agent.startswith(_BROWSER_MARKERS):
        return VisitorBucket.HUMANO
    return VisitorBucket.OUTRO


def page_event(bucket: VisitorBucket, availability: Availability) -> EventType | None:
    """Evento contado ao abrir a página: `view`/`fallback_view` só para visitante humano,
    `preview_social` para robô de prévia, nada para outros robôs (não inflam a contagem)."""
    if bucket is VisitorBucket.PREVIEW:
        return EventType.PREVIEW_SOCIAL
    if bucket is not VisitorBucket.HUMANO:
        return None
    return EventType.FALLBACK_VIEW if availability is Availability.WITHDRAWN else EventType.VIEW


# --- DMN-04 -----------------------------------------------------------------------------------


def decide_listing(
    *, tenant_in_service: bool, in_active_catalog: bool, ever_published: bool
) -> Availability:
    """DMN-04, primeira regra que casa:

    | imobiliária atendendo | no catálogo aprovado em uso | já esteve num aprovado | resultado |
    |---|---|---|---|
    | não | - | - | inexistente (404) |
    | sim | sim | - | ativo (Tela-Ponte) |
    | sim | não | sim | retirado (fallback gentil) |
    | sim | não | não | inexistente (404) |
    """
    if not tenant_in_service:
        return Availability.NOT_FOUND
    if in_active_catalog:
        return Availability.ACTIVE
    return Availability.WITHDRAWN if ever_published else Availability.NOT_FOUND


# --- Destinos do redirect fechado -------------------------------------------------------------


def site_url(raw: str | None) -> str | None:
    """Link do anúncio/fotos do cadastro aprovado, só se for `http(s)://host/...` limpo: sem
    usuário/senha na URL, sem espaço, aspas ou sinais de HTML. Senão o Botão 2 não aparece."""
    text = (raw or "").strip()
    if not text or len(text) > 500 or _URL_FORBIDDEN.search(text):  # noqa: PLR2004
        return None
    parts = urlsplit(text)
    if parts.scheme not in {"https", "http"} or not parts.hostname or "@" in parts.netloc:
        return None
    return text


def image_url(raw: str | None) -> str | None:
    """Foto principal para `og:image` e a moldura: só `https://` terminando em imagem. Nenhum
    acesso externo para conferir (zero HTTP síncrono na renderização)."""
    url = site_url(raw)
    if url is None or not url.startswith("https://"):
        return None
    return url if urlsplit(url).path.lower().endswith(_IMAGE_EXTENSIONS) else None


def whatsapp_digits(phone: str | None) -> str | None:
    """Número do WhatsApp da imobiliária (E.164 ou formatado) → só dígitos; `None` se curto."""
    digits = re.sub(r"\D", "", phone or "")
    return digits if 10 <= len(digits) <= 15 else None  # noqa: PLR2004


def whatsapp_url(digits: str, ref: str) -> str:
    """`wa.me` com a mensagem pronta citando o código (o assistente acha o imóvel por ele)."""
    return f"https://wa.me/{digits}?text={quote(WHATSAPP_GREETING.format(ref=ref))}"


# --- Vista pública do imóvel (Tela-Ponte, OG, placa, posts) -----------------------------------


@dataclass(frozen=True)
class PublicListing:
    ref: str
    title: str
    type_label: str
    deals: tuple[str, ...]
    """VENDE-SE / ALUGA-SE / TEMPORADA, na ordem fixa."""
    price_lines: tuple[str, ...]
    fees: str | None
    typology: str
    location: str | None
    amenities: tuple[str, ...]
    image: str | None
    site: str | None

    @property
    def headline_price(self) -> str | None:
        return self.price_lines[0] if self.price_lines else None


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return " ".join("".join(c for c in decomposed if not unicodedata.combining(c)).split())


def _private_terms(prop: PropertyData) -> list[str]:
    """Pedaços do endereço privado (D101) que não podem aparecer em texto público."""
    terms = []
    if prop.address and prop.address.strip():
        terms.append(_fold(prop.address))
        street = re.split(r"[,\d]", prop.address, maxsplit=1)[0].strip()
        if len(street) >= 6:  # noqa: PLR2004 - "Rua A" sozinho não identifica nada
            terms.append(_fold(street))
    if prop.postal_code:
        digits = re.sub(r"\D", "", prop.postal_code)
        terms.extend([prop.postal_code, digits, f"{digits[:5]}-{digits[5:]}"])
    terms.extend(_mixed_code_tokens(prop.address))
    return [t for t in terms if t]


_PRIVATE_SHAPE_RE: Final = re.compile(
    r"(?i)\b(passeio|alameda|estrada|rodovia|travessa|servid[ãa]o|pra[çc]a|largo|"
    r"boulevard|caminho|quadra|qd\.?|lote|lt\.?|loteamento|m[óo]dulo)\b"
)
_CODE_TOKEN_MIN_LEN: Final = 4


def _mixed_code_tokens(text: str | None) -> list[str]:
    """Tokens alfanuméricos mistos (códigos internos tipo IVV14L ou AP00059), em minúsculas."""
    return [
        tok.lower()
        for tok in re.findall(r"[A-Za-z0-9]+", text or "")
        if len(tok) >= _CODE_TOKEN_MIN_LEN
        and any(c.isdigit() for c in tok)
        and any(c.isalpha() for c in tok)
    ]


def _has_private_shape(text: str | None) -> bool:
    """Formato com cheiro de logradouro/parcelamento ou código interno (IVV14L, AP00059…)."""
    if not text:
        return False
    if _PRIVATE_SHAPE_RE.search(text):
        return True
    return bool(_mixed_code_tokens(text))


def leaks_private(text: str, prop: PropertyData) -> bool:
    """O texto repete rua/número ou CEP do cadastro? (trava D101 da vitrine e dos posts)."""
    folded, digits = _fold(text), re.sub(r"\D", "", text)
    for term in _private_terms(prop):
        if term.isdigit() and term in digits:
            return True
        if not term.isdigit() and _fold(term) in folded:
            return True
    return False


def _type_label(prop: PropertyData) -> str:
    return TYPE_LABELS[prop.property_type] if prop.property_type else "Imóvel"


def public_title(prop: PropertyData) -> str:
    """O título aprovado; se ele repetir o endereço privado, "Casa · Bairro" no lugar (D101)."""
    if not leaks_private(prop.title, prop) and not _has_private_shape(prop.title):
        return prop.title
    parts = [_type_label(prop)]
    hood = prop.neighborhood or ""
    if hood and not leaks_private(hood, prop) and not _has_private_shape(hood):
        parts.append(hood)
    return " · ".join(parts)


def _deals(prop: PropertyData, enabled: Sequence[Modality]) -> tuple[Modality, ...]:
    return tuple(m for m in DEAL_ORDER if prop.offers(m) and m in enabled)


def _price_lines(
    prop: PropertyData, deals: Sequence[Modality], season_from_cents: int | None
) -> tuple[str, ...]:
    lines = []
    for modality in deals:
        if modality is Modality.VENDA and prop.sale_price_cents is not None:
            lines.append(f"Venda: {brl(prop.sale_price_cents)}")
        elif modality is Modality.LOCACAO_ANUAL and prop.monthly_rent_cents is not None:
            lines.append(f"Aluguel: {brl(prop.monthly_rent_cents)} por mês")
        elif modality is Modality.TEMPORADA:
            lines.append(
                f"Temporada: diárias a partir de {brl(season_from_cents)}"
                if season_from_cents is not None
                else SEASON_FALLBACK
            )
    return tuple(lines)


def _fees(prop: PropertyData, deals: Sequence[Modality]) -> str | None:
    if not any(m is not Modality.TEMPORADA for m in deals):
        return None
    parts = []
    if prop.condo_fee_cents is not None:
        parts.append(f"Condomínio {brl(prop.condo_fee_cents)}/mês")
    if prop.iptu_cents is not None:
        parts.append(f"IPTU {brl(prop.iptu_cents)}/mês")
    return " · ".join(parts) or None


def typology(prop: PropertyData) -> str:
    """Tipologia compacta: dorms · suítes · vagas · pessoas (o cadastro não tem área)."""
    parts = []
    if prop.bedrooms:
        parts.append(plural(prop.bedrooms, "dorm.", "dorms."))
    if prop.suites:
        parts.append(plural(prop.suites, "suíte", "suítes"))
    if prop.bathrooms:
        parts.append(plural(prop.bathrooms, "banheiro", "banheiros"))
    if prop.parking_spots:
        parts.append(plural(prop.parking_spots, "vaga", "vagas"))
    if prop.offers(Modality.TEMPORADA) and prop.max_guests:
        parts.append(f"até {plural(prop.max_guests, 'pessoa', 'pessoas')}")
    return " · ".join(parts)


def amenities(prop: PropertyData) -> tuple[str, ...]:
    """Só o que o cadastro afirma (atributo `None` é desconhecido, nunca "não")."""
    flags = (
        (prop.has_pool, "Piscina"), (prop.accepts_pets, "Aceita pet"),
        (prop.ac_in_bedrooms, "Ar-condicionado nos quartos"), (prop.has_wifi, "Wi-Fi"),
        (prop.has_barbecue, "Churrasqueira"), (prop.furnished, "Mobiliado"),
    )  # fmt: skip
    found = [label for flag, label in flags if flag]
    if prop.beach_distance_m is not None:
        found.append(f"A {prop.beach_distance_m} m da praia")
    return tuple(found)


def location(prop: PropertyData, region: str | None) -> str | None:
    """Bairro e região atendida; nunca rua, número, CEP ou código interno (D101)."""
    parts: list[str] = []
    for raw in (prop.neighborhood, region):
        txt = (raw or "").strip()
        if not txt or txt in parts:
            continue
        if leaks_private(txt, prop) or _has_private_shape(txt):
            continue
        parts.append(txt)
    return " · ".join(parts) or None


def public_listing(
    prop: PropertyData,
    enabled: Sequence[Modality],
    *,
    season_from_cents: int | None = None,
    region: str | None = None,
) -> PublicListing:
    """A ficha pública do imóvel, montada só do cadastro aprovado."""
    deals = _deals(prop, enabled) or _deals(prop, DEAL_ORDER)
    return PublicListing(
        ref=prop.code, title=public_title(prop), type_label=_type_label(prop),
        deals=tuple(DEAL_LABELS[m] for m in deals),
        price_lines=_price_lines(prop, deals, season_from_cents), fees=_fees(prop, deals),
        typology=typology(prop), location=location(prop, region), amenities=amenities(prop),
        image=image_url(prop.photos_url), site=site_url(prop.photos_url),
    )  # fmt: skip


def og_title(listing: PublicListing) -> str:
    """`[Tipo] · [Bairro] — Cód. [REF]`."""
    head = " · ".join(p for p in (listing.type_label, _neighborhood(listing)) if p)
    return f"{head} — Cód. {listing.ref}"


def og_description(listing: PublicListing) -> str:
    """`[valor aprovado] · selo público`; sem endereço (D101)."""
    return " · ".join(p for p in (listing.headline_price, PUBLIC_SEAL) if p)


def _neighborhood(listing: PublicListing) -> str | None:
    return listing.location.split(" · ")[0] if listing.location else None


# --- Fallback DMN-04: sugestões semelhantes ---------------------------------------------------


def _main_price(prop: PropertyData) -> int | None:
    return prop.sale_price_cents or prop.monthly_rent_cents


def similar(
    withdrawn: PropertyData | None, candidates: Iterable[PropertyData]
) -> list[PropertyData]:
    """Até 3 imóveis aprovados do mesmo bairro ou da mesma faixa de valor (±30%) e mesma
    modalidade do imóvel retirado; mesmo bairro primeiro, depois o código."""
    if withdrawn is None:
        return []
    base_hood = _fold(withdrawn.neighborhood or "")
    base_price = _main_price(withdrawn)
    picked = []
    for prop in candidates:
        if prop.code == withdrawn.code or not set(prop.modalities) & set(withdrawn.modalities):
            continue
        same_hood = bool(base_hood) and _fold(prop.neighborhood or "") == base_hood
        price = _main_price(prop)
        in_band = (
            base_price is not None
            and price is not None
            and abs(price - base_price) <= base_price * PRICE_BAND
        )
        if same_hood or in_band:
            picked.append((not same_hood, prop.code, prop))
    return [prop for *_, prop in sorted(picked, key=lambda item: item[:2])][:MAX_SIMILAR]
