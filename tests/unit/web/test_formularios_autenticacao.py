"""Garantia dos templates de autenticação: envio pelo teclado e tipos explicitos.

Cada tela de acesso precisa de botao com type="submit" dentro do <form>, para que o Enter
submeta o formulario, e nenhum botao secundario pode virar submit por acidente.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
TEMPLATES = REPO / "app" / "web" / "templates"
AUTH_FILES = [
    "login.html",
    "totp.html",
    "totp_setup.html",
    "password_forgot.html",
    "password_new.html",
]

_FORM_RE = re.compile(r"<form\b[^>]*>(.*?)</form>", re.DOTALL | re.IGNORECASE)
_BUTTON_RE = re.compile(r"<button\b([^>]*)>", re.DOTALL | re.IGNORECASE)


def _tipo_do_botao(attr: str) -> str | None:
    for tok in attr.split():
        if tok.startswith("type="):
            return tok.partition("=")[2].lower().strip().strip("\u0022")
    return None


def test_botoes_largo_sao_submit() -> None:
    for nome in AUTH_FILES:
        texto = (TEMPLATES / nome).read_text(encoding="utf-8")
        largos = [a for a in _BUTTON_RE.findall(texto) if "largo" in a]
        assert largos, nome + ": nenhum botao .largo encontrado"
        for attr in largos:
            assert _tipo_do_botao(attr) == "submit", nome + ": botao largo sem type=submit"


def test_nenhum_botao_de_form_sem_tipo() -> None:
    for nome in AUTH_FILES:
        texto = (TEMPLATES / nome).read_text(encoding="utf-8")
        for corpo in _FORM_RE.findall(texto):
            for attr in _BUTTON_RE.findall(corpo):
                tipo = _tipo_do_botao(attr)
                assert tipo in {"submit", "button"}, nome + ": botao em form sem type explicito"


def test_cada_form_tem_controle_de_envio() -> None:
    for nome in AUTH_FILES:
        texto = (TEMPLATES / nome).read_text(encoding="utf-8")
        for corpo in _FORM_RE.findall(texto):
            tipos = [_tipo_do_botao(a) for a in _BUTTON_RE.findall(corpo)]
            assert "submit" in tipos, nome + ": formulario sem botao de envio"
