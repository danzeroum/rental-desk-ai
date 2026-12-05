"""Gera `docs/agentes/MAPA-GERADO.md`: o inventário do repositório tirado do próprio código.

Módulos (com a 1ª linha da docstring), rotas HTTP, migrações, testes e alvos do Makefile. Nada
aqui é escrito à mão: o teste `tests/unit/test_agent_docs.py` falha se o arquivo não bater com o
código, e `make mapa` o atualiza. Uso: `uv run python -m scripts.mapa_do_repositorio [--check]`.
"""

from __future__ import annotations

import ast
import re
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Final

ROOT: Final = Path(__file__).resolve().parents[1]
OUTPUT: Final = ROOT / "docs" / "agentes" / "MAPA-GERADO.md"
HEADER: Final = """# Mapa gerado do repositório

> Gerado por `scripts/mapa_do_repositorio.py` (`make mapa`). **Não edite à mão**: o teste
> `tests/unit/test_agent_docs.py` falha quando este arquivo não bate com o código.
> O guia de leitura, com o porquê de cada parte, é `docs/agentes/01-mapa.md`.
"""
SKIP_DIRS: Final = {"__pycache__", ".venv", "node_modules"}
_TARGET: Final = re.compile(r"^([a-z][a-z0-9-]*):[^=]*?(?:##\s*(.*))?$")


def _python_files(base: Path) -> Iterator[Path]:
    for path in sorted(base.rglob("*.py")):
        if not SKIP_DIRS.intersection(path.parts):
            yield path


def _summary(path: Path) -> str:
    try:
        doc = ast.get_docstring(ast.parse(path.read_text(encoding="utf-8"))) or ""
    except SyntaxError:  # pragma: no cover - o lint já pegaria
        return "(erro de sintaxe)"
    first = doc.strip().splitlines()[0].strip() if doc.strip() else ""
    return first.replace("|", "\\|") or "—"


def _rel(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def modules_section() -> list[str]:
    lines = ["## Módulos da aplicação (`app/`)", ""]
    current = None
    for path in _python_files(ROOT / "app"):
        if path.name == "__init__.py" and not path.read_text(encoding="utf-8").strip():
            continue
        folder = _rel(path.parent)
        if folder != current:
            current = folder
            lines += ["", f"### `{folder}/`", "", "| Arquivo | O que é (docstring) |", "|---|---|"]
        lines.append(f"| `{_rel(path)}` | {_summary(path)} |")
    return lines


def _router_prefix(tree: ast.Module) -> str:
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "APIRouter":
            for keyword in node.keywords:
                if keyword.arg == "prefix" and isinstance(keyword.value, ast.Constant):
                    return str(keyword.value.value)
    return ""


def routes() -> list[tuple[str, str, str]]:
    found: list[tuple[str, str, str]] = []
    files = [*(ROOT / "app" / "api").glob("*.py"), *(ROOT / "app" / "web").glob("routes_*.py")]
    for path in sorted(files):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        prefix = _router_prefix(tree)
        for node in ast.walk(tree):
            if not isinstance(node, ast.AsyncFunctionDef | ast.FunctionDef):
                continue
            for deco in node.decorator_list:
                if not (isinstance(deco, ast.Call) and isinstance(deco.func, ast.Attribute)):
                    continue
                method = deco.func.attr
                if method not in {"get", "post", "put", "patch", "delete"} or not deco.args:
                    continue
                arg = deco.args[0]
                if isinstance(arg, ast.Constant):
                    path_str = f"{prefix}{arg.value!s}" or "/"
                    found.append((path_str, method.upper(), f"{_rel(path)}:{node.name}"))
    return sorted(found)


def routes_section() -> list[str]:
    lines = ["## Rotas HTTP", "", "| Método | Caminho | Arquivo:função |", "|---|---|---|"]
    lines += [f"| {method} | `{path}` | `{where}` |" for path, method, where in routes()]
    return lines


def migrations_section() -> list[str]:
    lines = ["## Migrações (Alembic, em ordem)", "", "| Arquivo | Assunto |", "|---|---|"]
    for path in sorted((ROOT / "migrations" / "versions").glob("*.py")):
        lines.append(f"| `{_rel(path)}` | {_summary(path)} |")
    return lines


def tests_section() -> list[str]:
    lines = ["## Testes", ""]
    for suite in ("unit", "integration", "system", "golden", "load"):
        base = ROOT / "tests" / suite
        lines += ["", f"### `tests/{suite}/`", "", "| Arquivo | Cobre |", "|---|---|"]
        for path in _python_files(base):
            if path.name == "__init__.py":
                continue
            lines.append(f"| `{_rel(path)}` | {_summary(path)} |")
        for case in sorted(base.glob("cases/*.yaml")):
            lines.append(f"| `{_rel(case)}` | casos do conjunto de ouro (YAML) |")
    return lines


def make_targets() -> list[tuple[str, str]]:
    targets = []
    for line in (ROOT / "Makefile").read_text(encoding="utf-8").splitlines():
        match = _TARGET.match(line)
        if match and not line.startswith((".", "\t")):
            targets.append((match.group(1), (match.group(2) or "").strip()))
    return targets


def make_section() -> list[str]:
    lines = ["## Alvos do Makefile", "", "| Alvo | Para quê |", "|---|---|"]
    lines += [
        f"| `make {name}` | {(help_text or '—').replace('|', '\\|')} |"
        for name, help_text in make_targets()
    ]
    return lines


def render() -> str:
    parts = [
        HEADER, *modules_section(), "", *routes_section(), "", *migrations_section(), "",
        *tests_section(), "", *make_section(),
    ]  # fmt: skip
    return "\n".join(parts).rstrip() + "\n"


def main(argv: list[str]) -> int:
    text = render()
    if "--check" in argv:
        current = OUTPUT.read_text(encoding="utf-8") if OUTPUT.exists() else ""
        if current != text:
            print("MAPA-GERADO.md desatualizado: rode `make mapa`", file=sys.stderr)
            return 1
        return 0
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(text, encoding="utf-8")
    print(f"gerado: {_rel(OUTPUT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
