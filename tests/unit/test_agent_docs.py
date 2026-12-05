"""O guia dos agentes (`AGENTS.md`, `docs/agentes/`) não pode mentir: todo caminho, função e alvo
do Makefile citado existe, e o mapa gerado bate com o código. Falhou? Atualize o guia (ou rode
`make mapa`) junto com a mudança que o desatualizou."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from scripts import mapa_do_repositorio as mapa

ROOT = Path(__file__).resolve().parents[2]
GUIDES = [ROOT / "AGENTS.md", *sorted((ROOT / "docs" / "agentes").glob("0*.md"))]
_TICKED = re.compile(r"`([^`\n]+)`")
_PATH = re.compile(
    r"^((?:app|tests|scripts|docs|deploy|migrations)/[\w./-]*\w|\.env\.example|Makefile)"
    r"(?:(?::|::)(\w+))?"
)
_MAKE = re.compile(r"\bmake ([a-z][a-z0-9-]*)")


_PLACEHOLDER = re.compile(r"<[^>]+>|NNNN")


def _references() -> list[tuple[str, str, str | None]]:
    """Caminhos citados entre crases. Padrões (`routes_*.py`, `<área>`, `NNNN`) viram glob."""
    found: list[tuple[str, str, str | None]] = []
    for guide in GUIDES:
        for raw in _TICKED.findall(guide.read_text(encoding="utf-8")):
            token = raw.strip()
            if not _PATH.match(token):
                continue
            if "*" in token or _PLACEHOLDER.search(token):
                found.append((guide.name, _PLACEHOLDER.sub("*", token.split()[0]), None))
                continue
            match = _PATH.match(token)
            assert match is not None
            found.append((guide.name, match.group(1), match.group(2)))
    return found


def test_generated_map_is_current() -> None:
    current = mapa.OUTPUT.read_text(encoding="utf-8")
    assert current == mapa.render(), "docs/agentes/MAPA-GERADO.md desatualizado: rode `make mapa`"


def test_guides_exist_and_are_linked_from_agents_md() -> None:
    agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    assert len(GUIDES) == 6  # AGENTS.md + 01..05
    for guide in GUIDES[1:]:
        assert f"docs/agentes/{guide.name}" in agents


@pytest.mark.parametrize(("guide", "path", "symbol"), _references())
def test_every_cited_path_and_function_exists(guide: str, path: str, symbol: str | None) -> None:
    if "*" in path:
        assert sorted(ROOT.glob(path)), f"{guide} cita o padrão {path}, sem nenhum arquivo"
        return
    target = ROOT / path
    assert target.exists(), f"{guide} cita {path}, que não existe"
    if symbol and target.is_file() and target.suffix == ".py":
        source = target.read_text(encoding="utf-8")
        pattern = rf"^\s*(?:async\s+def|def|class)\s+{re.escape(symbol)}\b|^{re.escape(symbol)}\b"
        assert re.search(pattern, source, re.MULTILINE), f"{guide} cita {path}:{symbol}"


def test_every_cited_make_target_exists() -> None:
    targets = {name for name, _ in mapa.make_targets()}
    for guide in GUIDES:
        for name in _MAKE.findall(guide.read_text(encoding="utf-8")):
            assert name in targets, f"{guide.name} cita `make {name}`, que não existe"


def test_decision_numbers_are_unique() -> None:
    numbers = re.findall(r"^## D(\d{3})", (ROOT / "docs" / "DECISIONS.md").read_text(), re.M)
    assert len(numbers) == len(set(numbers))
