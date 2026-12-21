"""Fronteira do pacote `app/domain/` (CLAUDE.md, D121): puro, sem I/O nem camada de fora.

Lê cada arquivo com `ast.parse` (sem importar nada) e recusa qualquer `import` ou
`from ... import` — também dentro de função ou de `if TYPE_CHECKING` — de:
`app.web`, `app.workers`, `app.adapters`, `fastapi`, `starlette` e `sqlalchemy`.
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Final

import pytest

ROOT = Path(__file__).resolve().parents[2]
DOMAIN = ROOT / "app" / "domain"

FORBIDDEN: Final = ("app.web", "app.workers", "app.adapters", "fastapi", "starlette", "sqlalchemy")

LEGACY_EXCEPTIONS: Final[frozenset[tuple[str, str]]] = frozenset()
"""(arquivo relativo a app/domain, módulo importado) tolerados por herança.

Vazia na D121: o levantamento da Etapa 0 não achou nenhum import proibido no domínio.
`app.core.config` (só a constante `TIMEZONE`) e `app.core.masking` (função pura) não são
camada de I/O e ficam permitidos. Toda exceção nova precisa de uma decisão em DECISIONS.md
e de um comentário aqui com o motivo.
"""


def _imported_modules(tree: ast.AST) -> list[str]:
    modules: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            modules.extend([node.module, *(f"{node.module}.{a.name}" for a in node.names)])
    return modules


def _is_forbidden(module: str) -> bool:
    return any(module == f or module.startswith(f"{f}.") for f in FORBIDDEN)


def violations(source: str, relative: str) -> list[str]:
    tree = ast.parse(source, filename=relative)
    return sorted(
        {
            f"{relative}: {module}"
            for module in _imported_modules(tree)
            if _is_forbidden(module) and (relative, module) not in LEGACY_EXCEPTIONS
        }
    )


def test_domain_imports_no_io_layer() -> None:
    found: list[str] = []
    files = sorted(DOMAIN.rglob("*.py"))
    assert len(files) > 40  # o pacote inteiro, não uma pasta vazia por engano
    for path in files:
        found.extend(violations(path.read_text(encoding="utf-8"), str(path.relative_to(DOMAIN))))
    assert found == [], "app/domain importou camada de I/O:\n" + "\n".join(found)


@pytest.mark.parametrize(
    "line",
    [
        "import sqlalchemy",
        "from sqlalchemy.orm import Session",
        "import fastapi.responses as r",
        "from starlette.requests import Request",
        "from app.workers import engine",
        "from app.web.common import render",
        "import app.adapters.llm",
        "from app import workers",
        "def f():\n    from app.adapters.whatsapp import WhatsAppGateway\n",
        "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from sqlalchemy import Select\n",
    ],
)
def test_forbidden_import_is_caught(line: str) -> None:
    assert violations(line, "novo.py"), line


@pytest.mark.parametrize(
    "line",
    [
        "from app.core.config import TIMEZONE",
        "from app.core.masking import mask_pii",
        "from app.domain.actor_mask import mask_actor",
        "from . import pricing",
        "import sqlalchemyx",  # só prefixo de nome, não o pacote
        "import hashlib",
    ],
)
def test_allowed_import_passes(line: str) -> None:
    assert violations(line, "novo.py") == []


# --- D138: camada neutra `app/services/` -------------------------------------------------------

SERVICES = ROOT / "app" / "services"
SERVICES_FORBIDDEN: Final = ("app.web", "app.workers", "app.adapters", "app.models", "fastapi",
                             "starlette", "sqlalchemy")  # fmt: skip
"""Consumida pelo motor (workers) e pelo chat da ficha web (PR-C2): não depende de nenhum dos
dois, nem de banco ou HTTP. Só `app.core` e `app.domain`."""


def test_services_layer_is_neutral() -> None:
    found: list[str] = []
    files = sorted(SERVICES.rglob("*.py"))
    assert files
    for path in files:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        found.extend(
            f"{path.relative_to(SERVICES)}: {module}"
            for module in _imported_modules(tree)
            if any(module == f or module.startswith(f"{f}.") for f in SERVICES_FORBIDDEN)
        )
    assert found == [], "app/services importou camada proibida:\n" + "\n".join(found)
