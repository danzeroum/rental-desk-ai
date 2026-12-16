"""ReplayLLM: devolve a extração gravada de uma rodada com a IA real (Fase 5).

Quando o FakeLLM não reproduz uma falha que só a IA real mostrou, o teste de regressão usa a
extração que a Maritaca devolveu (copiada do relatório em `docs/golden/`). O texto de abertura
e fechamento continua vindo do FakeLLM: a conferência é do que o código faz com a extração.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from app.adapters.fake_llm import FakeLLM
from app.adapters.llm import LLMResponse
from app.domain.prompts import EXTRACTION_SCHEMA


class ReplayLLM:
    def __init__(self, extractions: Sequence[dict[str, Any]]) -> None:
        self._queue = list(extractions)
        self._writer = FakeLLM()

    async def complete_json(
        self, *, system: str, user: str, schema: dict[str, Any], max_tokens: int = 1024
    ) -> LLMResponse:
        if schema is not EXTRACTION_SCHEMA:
            return await self._writer.complete_json(
                system=system, user=user, schema=schema, max_tokens=max_tokens
            )
        if not self._queue:
            raise AssertionError("ReplayLLM sem extração gravada para esta volta")
        text = json.dumps(self._queue.pop(0), ensure_ascii=False)
        return LLMResponse(text=text, model="replay", input_tokens=0, output_tokens=0)
