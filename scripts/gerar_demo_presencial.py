"""Artefatos A4 sintéticos do kit de demo presencial (D129): placa e ficha da Maré Alta.

Uso: `.venv/bin/python -m scripts.gerar_demo_presencial` (ou `make marketing-demo-presencial`).

Monta a Placa A4 e a Ficha Oficial A4 do imóvel MA-101 com o **código do produto**: catálogo
fictício da "Imobiliária Maré Alta" (`scripts/marketing_demo_seed.py`), vista pública e DMN-05
(`app/domain/sharing.py`, `app/domain/divulgacao.py`), QR em SVG local (`segno`) e os mesmos
templates do painel. O Chromium do Playwright imprime em PDF sem rede (qualquer requisição que não
seja `file://` falha). Sem banco, sem IA, sem dado real: CRECI, domínio e slug são marcadores.

Saída: `marketing/demo/placa-mare-alta-exemplo.pdf` e `marketing/demo/ficha-mare-alta-exemplo.pdf`.
"""

from __future__ import annotations

import dataclasses
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path
from typing import Final

ROOT: Final = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.core.security import qr_svg  # noqa: E402
from app.domain import divulgacao, sharing  # noqa: E402
from app.domain.catalog import PropertyData, PropertyType  # noqa: E402
from app.domain.modality import Modality  # noqa: E402
from app.domain.render import br_date  # noqa: E402
from app.importer.sample import build_catalog  # noqa: E402
from app.web.common import WEB_DIR, templates  # noqa: E402
from scripts.marketing_demo_seed import (  # noqa: E402
    HOUSES,
    PHOTOS_BASE,
    PROFILE,
    RULES,
    SEASON_YEAR,
)

OUT: Final = ROOT / "marketing" / "demo"
REF: Final = "MA-101"
ISSUED: Final = date(2026, 12, 20)
"""Data fixa: o PDF não muda a cada geração."""
AGENCY: Final = divulgacao.Agency(
    name="Imobiliária Maré Alta", slug="mare-alta", creci="00000-J",
    origin="https://SEU-SUBDOMINIO.example.com",
)  # fmt: skip
_CSS_HREF: Final = re.compile(r'href="/static/divulgacao/impressos\.css\?v=[0-9a-f]+"')


def listing() -> tuple[sharing.PublicListing, PropertyData]:
    data = build_catalog(
        HOUSES, SEASON_YEAR, photos_base=PHOTOS_BASE, rules=RULES,
        notes="Catálogo fictício de demonstração.", blocks=[],
    )  # fmt: skip
    seed = next(p for p in data.properties if p.code == REF)
    # sem foto (o link da mídia é marcador) e com o tipo, que a planilha da mídia não traz
    prop = dataclasses.replace(seed, property_type=PropertyType.CASA, photos_url=None)
    future = [r.daily_cents for r in data.rates if r.property_code == REF and r.end_date > ISSUED]
    view = sharing.public_listing(
        prop, (Modality.TEMPORADA,), season_from_cents=min(future, default=None),
        region=PROFILE["service_region"],
    )  # fmt: skip
    return view, prop


def pages(work: Path) -> dict[str, Path]:
    view, prop = listing()
    placa = divulgacao.placa(view, AGENCY)
    ficha = divulgacao.ficha(view, AGENCY)
    for material in (placa, ficha):
        if divulgacao.leaks_private_any(material, prop):
            raise SystemExit("ERRO: o material repetiria o endereço privado (D101)")
    shutil.copy(WEB_DIR / "static" / "divulgacao" / "impressos.css", work / "impressos.css")
    rendered = {
        "placa-mare-alta-exemplo": templates.get_template("panel/placa_a4.html").render(
            p=placa, qr=qr_svg(placa.qr_target)
        ),
        "ficha-mare-alta-exemplo": templates.get_template("panel/ficha_a4.html").render(
            f=ficha, qr=qr_svg(ficha.qr_target), gerada=br_date(ISSUED)
        ),
    }
    files = {}
    for name, html in rendered.items():
        path = work / f"{name}.html"
        path.write_text(_CSS_HREF.sub('href="impressos.css"', html), encoding="utf-8")
        files[name] = path
    return files


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="demo-presencial-") as tmp:
        files = pages(Path(tmp))
        args = [f"{path}={OUT / (name + '.pdf')}" for name, path in files.items()]
        node = shutil.which("node")
        if node is None:
            raise SystemExit("ERRO: node não encontrado (precisa do Playwright)")
        subprocess.run([node, str(ROOT / "scripts" / "imprimir_a4.mjs"), *args], check=True)  # noqa: S603
    for name in files:
        print(f"gravado marketing/demo/{name}.pdf")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
