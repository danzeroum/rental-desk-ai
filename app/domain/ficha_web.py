"""Modo da Ficha Web por imobiliária (D137): a *feature flag* do PR-C.

- `off`: a Tela-Ponte da D129 exatamente como era (sem galeria e sem selo de agenda).
- `galeria`: fotos do painel, selo de agenda por anúncio (DMN-07) e `og:image` próprio.
- `galeria_chat`: o mesmo, mais o chat embutido (D139): rotas `/i/.../chat/*` e o JS da ficha.

Só a operação muda o modo (`definir-ficha-web`, papel de operações): a aplicação não tem GRANT
de UPDATE na coluna, então nem o painel nem uma requisição forjada conseguem ligar a ficha.
"""

from __future__ import annotations

from enum import StrEnum


class ModoFicha(StrEnum):
    OFF = "off"
    GALERIA = "galeria"
    GALERIA_CHAT = "galeria_chat"


def parse(raw: str | None) -> ModoFicha:
    """Valor do banco → modo; qualquer coisa estranha vale `off` (fail-closed)."""
    try:
        return ModoFicha((raw or "").strip().lower())
    except ValueError:
        return ModoFicha.OFF


def com_galeria(modo: ModoFicha) -> bool:
    return modo is not ModoFicha.OFF
