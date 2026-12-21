"""Disjuntor do teto mensal de custo do LLM (D135), por turno e sem estado global mutável.

O processador do turno decide (fora daqui, com o gasto do mês em `cost_events` e o
`cost_cap_monthly_brl` da imobiliária) se o turno está pausado e marca isso num `ContextVar`. Este
invólucro, montado dentro do `ConversationEngine`, levanta `LLMCostCapError` em vez de chamar o
provedor. Como `LLMCostCapError` é um `LLMUnavailableError`, o motor cai no caminho que já existe:
frase fixa determinística + passagem imediata para uma pessoa. O motivo, porém, fica explícito
(`llm_cost_cap`), para o Cockpit e o Atlas nunca confundirem pausa por teto com provedor fora do ar.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Final

from app.adapters.llm import LLMClient, LLMResponse, LLMUnavailableError

_PAUSADO: Final[ContextVar[bool]] = ContextVar("llm_pausado_por_teto", default=False)


class LLMCostCapError(LLMUnavailableError):
    """Teto mensal de custo atingido: o LLM não é chamado neste turno."""


@contextmanager
def turno(pausado: bool) -> Iterator[None]:
    """Marca o turno corrente (e só ele) como pausado ou não."""
    token = _PAUSADO.set(pausado)
    try:
        yield
    finally:
        _PAUSADO.reset(token)


def pausado() -> bool:
    return _PAUSADO.get()


class OrcamentoLLM:
    """Invólucro do `LLMClient`: idempotente (não embrulha duas vezes)."""

    def __init__(self, inner: LLMClient) -> None:
        self.inner: LLMClient = inner.inner if isinstance(inner, OrcamentoLLM) else inner

    async def complete_json(
        self, *, system: str, user: str, schema: dict[str, Any], max_tokens: int = 1024
    ) -> LLMResponse:
        if _PAUSADO.get():
            raise LLMCostCapError("teto mensal de custo atingido")
        return await self.inner.complete_json(
            system=system, user=user, schema=schema, max_tokens=max_tokens
        )
