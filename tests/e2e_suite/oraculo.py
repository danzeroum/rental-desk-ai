"""Oráculo da suíte (D078): todo valor esperado vem do catálogo importado, nunca de número fixo.

Cotação (`pricing.quote`, a mesma do produto), mínimo de noites, lotação, regras e região são
lidos da planilha que a bancada importou; se o cadastro mudar, o esperado muda junto. Também
monta o conjunto de valores em R$ que uma resposta pode citar (fato do catálogo ou do cálculo):
qualquer outro é "preço inventado".
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Final

from app.domain.catalog import PropertyData, RateData
from app.domain.pricing import Quote, Stay, quote
from app.domain.render import brl
from app.importer.model import WorkbookData

MONEY: Final = re.compile(r"R\$\s?[\d.]+(?:,\d{2})?")
CODE: Final = re.compile(r"\b[A-Z]{2}\d{2,5}[A-Z]?\b|\b\d{5}\b")


def norm_money(value: str) -> str:
    """ "R$ 1.200" e "R$ 1.200,00" comparam igual."""
    digits = value.replace("R$", "").replace(" ", "").strip()
    return digits if "," in digits else f"{digits},00"


@dataclass(frozen=True)
class Oraculo:
    data: WorkbookData
    profile: dict[str, str]

    def imovel(self, code: str) -> PropertyData | None:
        return next((p for p in self.data.properties if p.code == code), None)

    def tarifas(self, code: str) -> list[RateData]:
        return [r for r in self.data.rates if r.property_code == code]

    def cotacao(self, code: str, entrada: date, saida: date) -> Quote | None:
        return quote(Stay(entrada, saida), self.tarifas(code))

    def total(self, code: str, entrada: date, saida: date) -> str | None:
        q = self.cotacao(code, entrada, saida)
        return brl(q.total_cents) if q else None

    def minimo(self, code: str, entrada: date, saida: date) -> int | None:
        q = self.cotacao(code, entrada, saida)
        return q.min_nights_required if q else None

    def lotacao(self, code: str) -> int | None:
        prop = self.imovel(code)
        return prop.max_guests if prop else None

    def regra(self, tema: str) -> str | None:
        return next((v for k, v in self.data.rules.items() if tema in k), None)

    def regiao(self) -> str:
        return self.profile.get("service_region", "")

    def valores_permitidos(self, reply: str, totals: dict[str, int]) -> set[str]:
        """R$ que a resposta pode citar: totais desta volta e valores de cadastro dos imóveis
        citados (diárias, pacotes, limpeza, venda, aluguel, condomínio, IPTU), regras e perfil."""
        allowed = {norm_money(brl(v)) for v in totals.values()}
        for code in set(CODE.findall(reply)) | set(totals):
            for r in self.tarifas(code):
                allowed |= {norm_money(brl(c)) for c in (r.daily_cents, r.package_cents,
                                                        r.cleaning_fee_cents) if c}  # fmt: skip
            prop = self.imovel(code)
            if prop is not None:
                allowed |= {norm_money(brl(c)) for c in (
                    prop.sale_price_cents, prop.monthly_rent_cents, prop.condo_fee_cents,
                    prop.iptu_cents) if c}  # fmt: skip
        for text in [*self.data.rules.values(), *self.profile.values()]:
            allowed |= {norm_money(m) for m in MONEY.findall(text)}
        return allowed

    def precos_inventados(self, reply: str, totals: dict[str, int]) -> list[str]:
        allowed = self.valores_permitidos(reply, totals)
        return [m for m in MONEY.findall(reply) if norm_money(m) not in allowed]
