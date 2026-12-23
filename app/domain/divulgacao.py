"""Central "Divulgar este imóvel" (DMN-05, D129): textos prontos e dados da placa e da ficha A4.

Puro e determinístico: recebe a vista pública do imóvel **aprovado** (`sharing.PublicListing`,
já sem rua, número, CEP nem observação livre) e devolve os textos por template Jinja. Nada aqui
passa pela IA. Fail-closed:

- sem imóvel aprovado (rascunho, retirado, inexistente) → `NotApprovedError`, nada é gerado;
- texto final que repetir o endereço privado ou o CEP do cadastro (D101) → `PrivateLeakError`.

Links sempre do formato `{origem}/i/{slug}/{ref}?src={origem do acesso}` (`sharing.Source`).
"""

from __future__ import annotations

from dataclasses import astuple, dataclass
from typing import Final

from jinja2 import Environment, StrictUndefined, select_autoescape

from app.domain.catalog import PropertyData
from app.domain.privacidade import leaks_private
from app.domain.sharing import PUBLIC_SEAL, SUBJECT_NOTICE, PublicListing, Source

TEMPLATE_VERSION: Final = "divulgacao-v1"
D101_NOTICE: Final = "Endereço exato informado somente no atendimento direto."
PLACA_HEADER: Final = "PLANTÃO 24H NO WHATSAPP"
PLACA_FOOTER: Final = (
    "Escaneie o QR Code para ver fotos, valores atualizados e enviar proposta agora pelo WhatsApp."
)
FICHA_FOOTER: Final = (
    "Escaneie para consultar disponibilidade em tempo real ou enviar proposta pelo WhatsApp."
)
FICHA_NOTICE: Final = "Valores e disponibilidade sujeitos à ficha aprovada."
LEAK_MESSAGE: Final = (
    "O texto deste imóvel repetiria a rua, o número ou o CEP do cadastro (privados, D101). "
    "Ajuste o título ou o bairro na planilha e aprove de novo."
)

_env = Environment(
    # Texto puro para colar em rede social (como app.domain.render): o painel escapa ao exibir.
    autoescape=select_autoescape(enabled_extensions=("html", "xml"), default_for_string=False),
    undefined=StrictUndefined,
    trim_blocks=True,
    lstrip_blocks=True,
)

_POST_COMPLETO = _env.from_string(
    """{{ l.type_label }}{% if l.location %} · {{ l.location }}{% endif %} · Cód. {{ l.ref }}
{% if l.deals %}
{{ l.deals | join(' · ') }}
{% endif %}
{% if l.typology %}
{{ l.typology }}
{% endif %}
{% for line in l.price_lines %}
{{ line }}
{% endfor %}
{% if l.fees and 'Não informado' not in l.fees %}
{{ l.fees }}
{% endif %}
{% if l.amenities %}
{{ l.amenities | join(' · ') }}
{% endif %}
{{ seal }}
{% if l.price_lines %}
{{ notice }}
{% endif %}

Fotos, valores e proposta pelo WhatsApp: {{ link }}
{{ d101 }}
{{ signature }}"""
)
_STATUS_CURTO = _env.from_string(
    "{{ l.type_label }}{% if hood %} · {{ hood }}{% endif %} (Cód. {{ l.ref }})"
    "{% if price %} · {{ price }} (sujeito à confirmação do corretor){% endif %}"
)
_STATUS_LINK = _env.from_string(
    "Veja fotos e fale com o atendimento 24h: {{ link }}"
    "{% if creci %} · CRECI {{ creci }}{% endif %}"
)
_PORTAL = _env.from_string(
    "Atendimento 24h pelo WhatsApp desta imobiliária — informe o cód. {{ ref }} para receber "
    "valor atualizado, condições e falar com o plantão."
)


class NotApprovedError(LookupError):
    """Imóvel fora do catálogo aprovado em uso: não há kit de divulgação."""


class PrivateLeakError(ValueError):
    """O texto gerado repetiria rua, número ou CEP do cadastro (D101)."""


@dataclass(frozen=True)
class Agency:
    name: str
    slug: str
    creci: str | None
    origin: str
    """`PUBLIC_BASE_URL` da instância, sem barra no fim."""


@dataclass(frozen=True)
class Kit:
    ref: str
    link_placa: str
    link_social: str
    link_pdf: str
    link_bio: str
    link_portal: str
    post_completo: str
    status_curto: str
    chamada_portal: str
    signature: str


def link(agency: Agency, ref: str, source: Source) -> str:
    return f"{agency.origin.rstrip('/')}/i/{agency.slug}/{ref}?src={source.value}"


def signature(agency: Agency) -> str:
    """`CRECI [nº] · [Imobiliária]`; sem CRECI cadastrado, só o nome (nada de "CRECI —")."""
    return f"CRECI {agency.creci} · {agency.name}" if agency.creci else agency.name


def _short_price(listing: PublicListing) -> str | None:
    """Preço principal enxuto para o status: sem o rótulo "Venda:" / "Temporada:"."""
    price = listing.headline_price
    if price is None or "R$" not in price:
        return None
    return price.split(": ", 1)[-1]


def _guard(texts: list[str], prop: PropertyData) -> None:
    if any(leaks_private(text, prop) for text in texts):
        raise PrivateLeakError(prop.code)


def build_kit(listing: PublicListing | None, prop: PropertyData | None, agency: Agency) -> Kit:
    """Todos os textos de divulgação de um imóvel aprovado (DMN-05)."""
    if listing is None or prop is None or listing.ref != prop.code:
        raise NotApprovedError(prop.code if prop else "?")
    social = link(agency, listing.ref, Source.SOCIAL)
    sign = signature(agency)
    hood = listing.location.split(" · ")[0] if listing.location else None
    kit = Kit(
        ref=listing.ref,
        link_placa=link(agency, listing.ref, Source.PLACA), link_social=social,
        link_pdf=link(agency, listing.ref, Source.PDF),
        link_bio=link(agency, listing.ref, Source.BIO),
        link_portal=link(agency, listing.ref, Source.PORTAL),
        post_completo=_POST_COMPLETO.render(
            l=listing, seal=PUBLIC_SEAL, notice=SUBJECT_NOTICE, link=social, d101=D101_NOTICE,
            signature=sign,
        ).strip(),
        status_curto="\n".join([
            _STATUS_CURTO.render(l=listing, hood=hood, price=_short_price(listing)),
            _STATUS_LINK.render(link=social, creci=agency.creci),
        ]),
        chamada_portal=_PORTAL.render(ref=listing.ref),
        signature=sign,
    )  # fmt: skip
    _guard([kit.post_completo, kit.status_curto, kit.chamada_portal], prop)
    return kit


@dataclass(frozen=True)
class Placa:
    """Placa A4 de alto contraste, sem foto: o QR aponta para `?src=placa`."""

    agency: str
    creci: str | None
    header: str
    deal: str
    ref: str
    type_label: str
    typology: str
    neighborhood: str | None
    qr_target: str
    footer: str


def placa(listing: PublicListing, agency: Agency) -> Placa:
    deal = " · ".join(listing.deals) or "IMÓVEL"
    hood = listing.location.split(" · ")[0] if listing.location else None
    return Placa(
        agency=agency.name, creci=agency.creci, header=PLACA_HEADER, deal=deal, ref=listing.ref,
        type_label=listing.type_label, typology=listing.typology, neighborhood=hood,
        qr_target=link(agency, listing.ref, Source.PLACA), footer=PLACA_FOOTER,
    )  # fmt: skip


@dataclass(frozen=True)
class Ficha:
    """Ficha Oficial A4: atributos aprovados em tabela, QR `?src=pdf` no rodapé."""

    agency: str
    creci: str | None
    ref: str
    title: str
    notice: str
    rows: tuple[tuple[str, str], ...]
    amenities: tuple[str, ...]
    image: str | None
    qr_target: str
    footer: str
    legal: str


def ficha(listing: PublicListing, agency: Agency) -> Ficha:
    rows = [("Código", listing.ref), ("Tipo", listing.type_label)]
    if listing.deals:
        rows.append(("Negócio", " · ".join(listing.deals)))
    rows.extend(("Valor", line) for line in listing.price_lines)
    # N+1: encargos incompletos (com "Não informado") não entram em material de divulgação.
    if listing.fees and "Não informado" not in listing.fees:
        rows.append(("Taxas", listing.fees))
    if listing.typology:
        rows.append(("Tipologia", listing.typology))
    if listing.location:
        rows.append(("Localização", listing.location))
    return Ficha(
        agency=agency.name, creci=agency.creci, ref=listing.ref, title=listing.title,
        notice=FICHA_NOTICE, rows=tuple(rows), amenities=listing.amenities, image=listing.image,
        qr_target=link(agency, listing.ref, Source.PDF), footer=FICHA_FOOTER,
        legal=f"{SUBJECT_NOTICE} {D101_NOTICE}",
    )  # fmt: skip


def _flatten(value: object) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, tuple):
        return [text for item in value for text in _flatten(item)]
    return []


def leaks_private_any(material: Placa | Ficha, prop: PropertyData) -> bool:
    """Trava final D101 da placa e da ficha: algum campo repete rua, número ou CEP?"""
    texts = [text for field in astuple(material) for text in _flatten(field)]
    return any(leaks_private(text, prop) for text in texts)
