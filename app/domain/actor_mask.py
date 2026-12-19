"""Máscara única de quem fez uma ação (D121): só três rótulos, nunca nome nem e-mail.

Usada literalmente no Dossiê LGPD (D120), no verificador da corrente de auditoria
(`python -m app.cli verify-audit-chain`) e no Cockpit do operador (`/operador/saude`).

- `gestor`: pessoa da equipe da imobiliária (gestor **ou corretor**: o rótulo diz "do lado
  da imobiliária", não o cargo; o cargo exato fica no painel, para quem tem acesso).
- `operador`: equipe do fornecedor do sistema.
- `sistema`: tarefa automática, ator desconhecido ou qualquer valor fora da lista.
"""

from __future__ import annotations

from typing import Final, Literal

ActorLabel = Literal["gestor", "operador", "sistema"]

GESTOR: Final[ActorLabel] = "gestor"
OPERADOR: Final[ActorLabel] = "operador"
SISTEMA: Final[ActorLabel] = "sistema"
LABELS: Final[tuple[ActorLabel, ...]] = (GESTOR, OPERADOR, SISTEMA)

_ROLES: Final[dict[str, ActorLabel]] = {
    "gestor": GESTOR,
    "corretor": GESTOR,
    "operador": OPERADOR,
    "sistema": SISTEMA,
}


def mask_actor(role: object) -> ActorLabel:
    """Rótulo do ator a partir do papel guardado; qualquer outra coisa vira `sistema`."""
    if not isinstance(role, str):
        return SISTEMA
    return _ROLES.get(role.strip().lower(), SISTEMA)
