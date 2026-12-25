"""Gera o inventário do Atlas BPM (D134) e o HTML único offline, a partir dos arquivos reais.

    uv run python -m scripts.gerar_atlas_bpm             # grava os dois arquivos (idempotente)
    uv run python -m scripts.gerar_atlas_bpm --verificar # sai com 1 se algum estiver desatualizado

Saídas: `app/web/content/atlas_bpm.json` (servido em `/operador/bpm`) e
`docs/processos/atlas-operador/atlas-bpm-assistente-certo.html` (duplo clique, sem servidor, sem
telemetria viva). Lê só arquivos do repositório; não usa rede, banco nem relógio.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Final

from app.domain import atlas_bpm
from app.domain.atlas_bpm_roteiro import roteiro

RAIZ: Final = Path(__file__).resolve().parents[1]
JSON_SAIDA: Final = RAIZ / "app" / "web" / "content" / "atlas_bpm.json"
HTML_SAIDA: Final = (
    RAIZ / "docs" / "processos" / "atlas-operador" / "atlas-bpm-assistente-certo.html"
)
IGNORAR: Final = frozenset({
    ".git", ".venv", "node_modules", "__pycache__", ".pytest_cache", ".mypy_cache",
    ".ruff_cache", "htmlcov", ".pse-venv", "build", "dist",
})  # fmt: skip


def arquivos_do_repositorio(raiz: Path = RAIZ) -> frozenset[str]:
    out: set[str] = set()
    pilha = [raiz]
    while pilha:
        pasta = pilha.pop()
        for item in pasta.iterdir():
            if item.name in IGNORAR:
                continue
            if item.is_dir():
                pilha.append(item)
            elif item.is_file():
                out.add(item.relative_to(raiz).as_posix())
    return frozenset(out)


def ler_fontes(raiz: Path = RAIZ) -> atlas_bpm.Fontes:
    arquivos = arquivos_do_repositorio(raiz)
    textos = {
        p: (raiz / p).read_text(encoding="utf-8")
        for p in atlas_bpm.fontes_necessarias(arquivos) if p in arquivos
    }  # fmt: skip
    return atlas_bpm.Fontes(textos=textos, arquivos=arquivos)


def inventario(raiz: Path = RAIZ) -> dict[str, Any]:
    return atlas_bpm.montar(ler_fontes(raiz), roteiro())


def serializar(dados: dict[str, Any]) -> str:
    return json.dumps(dados, ensure_ascii=False, indent=1) + "\n"


def html_offline(dados: dict[str, Any]) -> str:
    from app.web.atlas import pagina_offline  # noqa: PLC0415 (só aqui precisa da camada web)

    return pagina_offline(dados, pulso=None, versao_app=None, base_url="")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__.splitlines()[0],
        allow_abbrev=False,
    )
    parser.add_argument("--verificar", action="store_true", help="só confere, não grava")
    args = parser.parse_args(argv)
    dados = inventario()
    saidas = {JSON_SAIDA: serializar(dados), HTML_SAIDA: html_offline(dados)}
    desatualizados = [
        p for p, conteudo in saidas.items()
        if not p.is_file() or p.read_text(encoding="utf-8") != conteudo
    ]  # fmt: skip
    if args.verificar:
        for p in desatualizados:
            print(f"desatualizado: {p.relative_to(RAIZ)} (rode make atlas)", file=sys.stderr)
        return 1 if desatualizados else 0
    for p in desatualizados:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(saidas[p], encoding="utf-8")
        print(f"gravado: {p.relative_to(RAIZ)}")
    if not desatualizados:
        print("Atlas BPM já está em dia.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
