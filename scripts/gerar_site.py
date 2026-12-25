"""Gera a vitrine estática (`marketing/site/*.html`, `sitemap.xml`) das fontes únicas (D140).

Uso: `uv run python -m scripts.gerar_site [--saida DIR] [--conferir]` (ou `make site`).

Fontes, nesta ordem de autoridade:

1. `app/domain/comercial/catalogo_comercial.yaml`, lido **como arquivo** (`yaml.safe_load`, nunca
   `import app...`): nomes e ordem dos planos (`kit_fisico_politica.planos`), condição de
   fundador (`politica_preco`), `planos_tabela` (quando preenchida, tem de bater com a vitrine) e
   `termos.termos_proibidos_saida`;
2. `marketing/content/comercial.json`: só o que o catálogo não tem (preço exibido, CNPJ, FAQ,
   exemplo ilustrativo do resumo semanal; campos sem lastro ficam `null`);
3. `marketing/content/guia.json`: as 3 micro-lições e a escada de maturidade;
4. `marketing/content/templates/*.html.j2`: a marcação das páginas.

O bloco do micro-teste (entre `SIMULACAO:INICIO` e `SIMULACAO:FIM` de `exemplo.html`) é do
`scripts/gerar_simulacao_vitrine.py`, que roda o motor real: aqui ele é só copiado do arquivo
publicado, byte a byte, para os dois geradores não brigarem.

O HTML gerado é commitado. `--conferir` gera numa pasta temporária e sai com código 1 se algo
diferir de `marketing/site/` (o mesmo portão roda em `tests/unit/test_site_gerado.py`).
Sem rede, sem relógio do sistema: a data de versão vem de `comercial.json`.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

import yaml
from jinja2 import Environment, FileSystemLoader, StrictUndefined
from markupsafe import Markup

ROOT: Final = Path(__file__).resolve().parents[1]
CATALOGO: Final = ROOT / "app" / "domain" / "comercial" / "catalogo_comercial.yaml"
CONTENT: Final = ROOT / "marketing" / "content"
TEMPLATES: Final = CONTENT / "templates"
SITE: Final = ROOT / "marketing" / "site"

ORIGEM: Final = "https://SEU-SUBDOMINIO.example.com"
"""Marcador do domínio da vitrine; `scripts/publicar_landing.sh` troca por `SITE_ORIGIN`."""
APP_ORIGEM: Final = "https://SEU-APP.example.com"
"""Marcador do domínio do produto (Termos e Política); o publicador troca por `APP_ORIGIN`."""
WHATSAPP_MARCADOR: Final = "5500000000000"

SIM_INICIO: Final = (
    "<!-- SIMULACAO:INICIO (scripts/gerar_simulacao_vitrine.py; não edite à mão) -->"
)
SIM_FIM: Final = "<!-- SIMULACAO:FIM -->"

MATURIDADES: Final = {
    "agora": "Funciona hoje",
    "controlada": "Em implantação controlada",
    "proxima": "Disponível na próxima versão",
}


@dataclass(frozen=True, slots=True)
class Pagina:
    arquivo: str
    template: str
    indexavel: bool


PAGINAS: Final = (
    Pagina("index.html", "index.html.j2", indexavel=True),
    Pagina("seguranca.html", "seguranca.html.j2", indexavel=True),
    Pagina("guia.html", "guia.html.j2", indexavel=True),
    Pagina("dados-do-site.html", "dados-do-site.html.j2", indexavel=True),
    Pagina("exemplo.html", "exemplo.html.j2", indexavel=False),
)
"""`exemplo.html` é demonstração: `noindex` fixo e fora do sitemap, mesmo com ALLOW_INDEX=true."""


class FonteInvalidaError(ValueError):
    """As fontes não batem entre si (mensagem em português, pronta para o terminal)."""


def ler_catalogo(caminho: Path = CATALOGO) -> dict[str, Any]:
    dados = yaml.safe_load(caminho.read_text(encoding="utf-8"))
    if not isinstance(dados, dict):
        raise FonteInvalidaError(f"{caminho}: esperado um mapa YAML")
    return dados


def ler_json(nome: str, pasta: Path = CONTENT) -> dict[str, Any]:
    dados = json.loads((pasta / nome).read_text(encoding="utf-8"))
    if not isinstance(dados, dict):
        raise FonteInvalidaError(f"{nome}: esperado um objeto JSON")
    return dados


def reais(cents: int) -> str:
    """`29700` → `R$ 297`; `29790` → `R$ 297,90` (milhar com ponto)."""
    if not isinstance(cents, int) or cents < 0:
        raise FonteInvalidaError(f"valor em centavos inválido: {cents!r}")
    inteiro = f"{cents // 100:,}".replace(",", ".")
    return f"R$ {inteiro}" if cents % 100 == 0 else f"R$ {inteiro},{cents % 100:02d}"


def planos(catalogo: dict[str, Any], comercial: dict[str, Any]) -> list[dict[str, Any]]:
    """Planos na ordem do catálogo, com nome do YAML e preço do `comercial.json` (1:1)."""
    do_yaml = [(p["tier"], p["nome"]) for p in catalogo["kit_fisico_politica"]["planos"]]
    vitrine = {p["tier"]: p for p in comercial["planos"]}
    if [t for t, _ in do_yaml] != [p["tier"] for p in comercial["planos"]]:
        raise FonteInvalidaError(
            "planos de comercial.json não batem com kit_fisico_politica.planos do catálogo: "
            f"{[t for t, _ in do_yaml]} x {[p['tier'] for p in comercial['planos']]}"
        )
    tabela = {p["tier"]: p for p in catalogo["politica_preco"].get("planos_tabela") or []}
    saida = []
    for tier, nome in do_yaml:
        item = vitrine[tier]
        espelho = tabela.get(tier)
        if espelho is not None and espelho.get("valor_mensal") != item["valor_mensal_cents"]:
            raise FonteInvalidaError(
                f"{tier}: planos_tabela do catálogo ({espelho.get('valor_mensal')}) difere da "
                f"vitrine ({item['valor_mensal_cents']})"
            )
        saida.append({**item, "nome": nome, "valor": reais(item["valor_mensal_cents"])})
    return saida


def bloco_simulacao(site: Path = SITE) -> str:
    """O bloco do micro-teste publicado, intacto (de `exemplo.html`; antes da D140, `index`)."""
    for nome in ("exemplo.html", "index.html"):
        arquivo = site / nome
        if not arquivo.exists():
            continue
        texto = arquivo.read_text(encoding="utf-8")
        if SIM_INICIO in texto and SIM_FIM in texto:
            inicio = texto.index(SIM_INICIO)
            return texto[inicio : texto.index(SIM_FIM, inicio) + len(SIM_FIM)]
    raise FonteInvalidaError("bloco do micro-teste não encontrado: rode make marketing-simulacao")


def json_ld(dados: dict[str, Any]) -> Markup:
    texto = json.dumps(dados, ensure_ascii=False, indent=2).replace("</", "<\\/")
    return Markup("\n".join("  " + linha for linha in texto.splitlines()))  # noqa: S704 - JSON do próprio gerador, com "</" escapado


def ld_index(comercial: dict[str, Any], descricao: str) -> Markup:
    return json_ld(
        {
            "@context": "https://schema.org",
            "@graph": [
                {
                    "@type": "SoftwareApplication",
                    "@id": f"{ORIGEM}/#app",
                    "name": "Assistente Certo",
                    "alternateName": [
                        "Assistente Certo Imóveis",
                        "Assistente Certo para Imobiliárias",
                    ],
                    "applicationCategory": "BusinessApplication",
                    "operatingSystem": "Web",
                    "inLanguage": "pt-BR",
                    "url": f"{ORIGEM}/",
                    "description": descricao,
                    "image": f"{ORIGEM}/assets/og-card-v4.jpg",
                },
                {
                    "@type": "FAQPage",
                    "@id": f"{ORIGEM}/#perguntas",
                    "inLanguage": "pt-BR",
                    "mainEntity": [
                        {
                            "@type": "Question",
                            "name": item["pergunta"],
                            "acceptedAnswer": {"@type": "Answer", "text": item["resposta"]},
                        }
                        for item in comercial["faq"]
                    ],
                },
            ],
        }
    )


def ld_pagina(arquivo: str, titulo: str, descricao: str) -> Markup:
    return json_ld(
        {
            "@context": "https://schema.org",
            "@type": "WebPage",
            "name": titulo,
            "description": descricao,
            "inLanguage": "pt-BR",
            "url": f"{ORIGEM}/{arquivo}",
            "isPartOf": {"@type": "WebSite", "name": "Assistente Certo", "url": f"{ORIGEM}/"},
        }
    )


def _data_br(iso: str) -> str:
    ano, mes, dia = iso.split("-")
    return f"{dia}/{mes}/{ano}"


def contexto(site: Path = SITE) -> dict[str, Any]:
    catalogo = ler_catalogo()
    comercial = ler_json("comercial.json")
    guia = ler_json("guia.json")
    preco = catalogo["politica_preco"]
    return {
        "origem": ORIGEM,
        "app": APP_ORIGEM,
        "whatsapp": f"https://wa.me/{WHATSAPP_MARCADOR}",
        "comercial": comercial,
        "empresa": comercial["empresa"],
        "versao": _data_br(comercial["versao_site"]),
        "planos": planos(catalogo, comercial),
        "fundador": {
            "ativa": bool(preco.get("condicao_fundador_ativa")),
            "texto": preco.get("condicao_fundador_texto", ""),
        },
        "guia": guia,
        "maturidades": MATURIDADES,
        "simulacao": Markup(bloco_simulacao(site)),  # noqa: S704 - HTML do gerador do motor, já escapado lá
        "ld_index": ld_index,
        "ld_pagina": ld_pagina,
    }


def ambiente() -> Environment:
    return Environment(
        loader=FileSystemLoader(TEMPLATES),
        autoescape=True,
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
        keep_trailing_newline=True,
    )


def sitemap() -> str:
    linhas = ['<?xml version="1.0" encoding="UTF-8"?>']
    linhas.append('<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">')
    for pagina in PAGINAS:
        if not pagina.indexavel:
            continue
        caminho = "" if pagina.arquivo == "index.html" else pagina.arquivo
        linhas += ["  <url>", f"    <loc>{ORIGEM}/{caminho}</loc>", "  </url>"]
    linhas.append("</urlset>")
    return "\n".join(linhas) + "\n"


def gerar(site: Path = SITE) -> dict[str, str]:
    """Nome do arquivo → conteúdo, sem gravar nada."""
    env = ambiente()
    base = contexto(site)
    saida = {
        p.arquivo: env.get_template(p.template).render(
            **base,
            pagina=p.arquivo,
            indexavel=p.indexavel,
            caminho="" if p.arquivo == "index.html" else p.arquivo,
            inicio="" if p.arquivo == "index.html" else "index.html",
        )
        for p in PAGINAS
    }
    saida["sitemap.xml"] = sitemap()
    return saida


def gravar(arquivos: dict[str, str], destino: Path) -> None:
    destino.mkdir(parents=True, exist_ok=True)
    for nome, texto in arquivos.items():
        (destino / nome).write_text(texto, encoding="utf-8")


def diferencas(site: Path = SITE) -> list[str]:
    with tempfile.TemporaryDirectory() as tmp:
        gravar(gerar(site), Path(tmp))
        return [
            nome
            for nome in sorted(p.name for p in Path(tmp).iterdir())
            if not (site / nome).exists()
            or (site / nome).read_bytes() != (Path(tmp) / nome).read_bytes()
        ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__.splitlines()[0],
        allow_abbrev=False,
    )
    parser.add_argument("--saida", type=Path, default=SITE, help="pasta de destino")
    parser.add_argument("--conferir", action="store_true", help="só confere, não grava")
    args = parser.parse_args(argv)
    try:
        if args.conferir:
            faltando = diferencas()
            if faltando:
                print(f"vitrine desatualizada: {', '.join(faltando)} (rode make site)")
                return 1
            print("vitrine em dia com as fontes")
            return 0
        arquivos = gerar()
        gravar(arquivos, args.saida)
    except FonteInvalidaError as erro:
        print(f"ERRO: {erro}", file=sys.stderr)
        return 2
    for nome in arquivos:
        print(f"{args.saida / nome}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
