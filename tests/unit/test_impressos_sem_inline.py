"""Botões de impressão das folhas A4 e regras CSP (polimento fundador v1.0.1)."""

from __future__ import annotations

import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]


def _texto(relativo: str) -> str:
    return (ROOT / relativo).read_text(encoding="utf-8")


def test_placa_e_ficha_tem_botao_data_imprimir_sem_inline() -> None:
    for relativo in (
        "app/web/templates/panel/placa_a4.html",
        "app/web/templates/panel/ficha_a4.html",
    ):
        texto = _texto(relativo)
        assert "data-imprimir" in texto
        assert "window.print()" not in texto  # nada inline no HTML
        assert "onclick=" not in texto
        assert "<script>" not in texto
        assert "impressos.js" in texto  # o JS vem de arquivo estático da origem


def test_arquivo_estatico_impressos_js_chama_window_print() -> None:
    js = _texto("app/web/static/divulgacao/impressos.js")
    assert "querySelectorAll" in js
    assert "[data-imprimir]" in js
    assert "window.print()" in js


def test_css_esconde_as_acoes_no_modo_impressao() -> None:
    css = _texto("app/web/static/divulgacao/impressos.css")
    assert "@media print" in css
    assert "nao-imprimir" in css
    assert "botao-imprimir" in css
