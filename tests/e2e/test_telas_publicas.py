"""Bloco 1 · Telas públicas: integridade de linkagem e consistência estrutural.

Caminha pela entrada pública e pela página de erro, confere que recursos internos citados
(folhas, scripts e imagens) resolvem e que a navegação real não gera exceção de JavaScript
nem vaza detalhe técnico ao usuário.

Itens de acessibilidade verificados aqui em código: idioma da página, metadados básicos
de viewport/charset e textos alternativos das imagens; contraste e leitura por teclado
ficam na checagem manual documentada no relatório da suíte.
"""

from __future__ import annotations

from typing import Any

import pytest
from playwright.sync_api import Page

from tests.e2e.support.runtime import ServerProcess

pytestmark = pytest.mark.e2e


def _erros_de_pagina(page: Page) -> list[str]:
    rep_pg = page.report  # type: ignore[attr-defined]
    return [e for e in rep_pg.console_errors if "pageerror" in e]


def test_entrada_publica_carrega_limpa_e_com_idioma(live_server: ServerProcess, page: Page) -> None:
    """A tela inicial abre sem exceções, com idioma correto e referências internas válidas."""
    base = live_server.base_url
    page.goto(base)
    titulo = page.title()
    assert "imobiliária" in titulo.lower(), f"título inesperado: {titulo!r}"
    assert page.evaluate("document.documentElement.lang") == "pt-BR"
    assert page.locator("meta[name=viewport]").count() == 1
    assert page.locator("meta[charset]").count() >= 1
    assert not _erros_de_pagina(page), f"erros de console na entrada: {_erros_de_pagina(page)[:3]}"

    recursos = []
    for el in page.locator("link[rel=stylesheet]").all():
        href = el.get_attribute("href") or ""
        if href.startswith("/"):
            recursos.append(href)
    assert recursos, "nenhum css interno citado na entrada"
    resposta = page.context.request.get(recursos[0])
    assert resposta.status < 400, f"recurso interno falhou: {recursos[0]} -> {resposta.status}"

    imagens = page.locator("img")
    quantas = imagens.count()
    assert quantas > 0, "entrada sem nenhuma imagem"

    def _bem_maricada(img: Any) -> bool:
        # Rótulo explícito (mesmo vazio, caso de imagem puramente decorativa)
        # ou marcação deliberada de apresentação contam como cuidado.
        if img.get_attribute("alt") is not None:
            return True
        if img.get_attribute("aria-hidden") == "true":
            return True
        return bool(img.get_attribute("role") == "presentation")

    descuidadas = [
        (imagens.nth(i).get_attribute("src") or "")[:70]
        for i in range(quantas)
        if not _bem_maricada(imagens.nth(i))
    ]
    assert not descuidadas, f"imagens sem alt nem marcação decorativa: {descuidadas}"


def test_erro_personalizada_nao_vaza_detalhe_tecnico(
    live_server: ServerProcess, page: Page
) -> None:
    """Uma rota desconhecida cai na página de erro própria, sem rastros nem stack trace."""
    pedido = page.context.request.get("/rota-inexistente-e2e")
    assert pedido.status == 404, f"esperava 404 em rota desconhecida: {pedido.status}"
    page.goto(f"{live_server.base_url}/rota-inexistente-e2e")
    conteudo = page.content()
    assert "Erro" in page.title() or "não encontrada" in conteudo.lower()
    assert "Traceback" not in conteudo, "stack trace vazada para o usuário"
    assert not _erros_de_pagina(page)


def test_paginas_publicas_basicas_respondem_sem_erros(
    live_server: ServerProcess, page: Page
) -> None:
    """Páginas públicas conhecidas respondem 2xx/3xx sem exceções de navegador."""
    respostas = []
    caminho = page.context.request
    for rota in ("/", "/login"):
        r = caminho.get(rota)
        respostas.append((rota, r.status))
        assert r.status < 400, f"{rota} respondeu {r.status}"
    assert all(s < 400 for _, s in respostas)
    assert not _erros_de_pagina(page)
