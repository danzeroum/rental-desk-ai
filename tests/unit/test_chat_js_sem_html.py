"""D107: o JavaScript da conversa (webchat do site e test-drive) só cria nós DOM.

Texto vindo do servidor nunca passa por HTML cru: a formatação (negrito, itálico, links https)
vira `createElement`/`createTextNode`/`textContent`. A conferência de comportamento com XSS de
verdade (javascript:, data:, http://, aspas e <script>) está em `scripts/verificar_celular.mjs`.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parents[2] / "app" / "web" / "static"
FORBIDDEN = re.compile(
    r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|\beval\(|new Function"
)


@pytest.mark.parametrize("name", ["webchat.js", "demo.js"])
def test_chat_scripts_never_write_raw_html(name: str) -> None:
    source = (STATIC / name).read_text(encoding="utf-8")
    code = re.sub(r"/\*.*?\*/|^\s*//.*$", "", source, flags=re.DOTALL | re.MULTILINE)
    assert FORBIDDEN.findall(code) == []


def test_webchat_links_only_https_with_safe_rel() -> None:
    source = (STATIC / "webchat.js").read_text(encoding="utf-8")
    assert 'u.protocol === "https:"' in source
    assert 'target: "_blank", rel: "noopener noreferrer"' in source
