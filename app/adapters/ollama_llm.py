"""Cliente de LLM para Ollama local (endpoint nativo /api/chat).

O Ollama aceita `format` = JSON Schema, o que faz o modelo retornar JSON
estruturado (validado localmente pelo dominio). Qualquer falha vira
LLMUnavailableError, igual ao cliente Anthropic.
"""

from __future__ import annotations

import time
from typing import Any

import httpx2

from app.adapters.llm import LLMResponse, LLMUnavailableError
from app.core.logging import get_logger

log = get_logger(__name__)


class OllamaLLMClient:
    def __init__(
        self,
        *,
        base_url: str = "http://ollama:11434",
        model: str = "qwen2.5:7b",
        timeout_seconds: float = 300.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self._client = httpx2.AsyncClient(timeout=timeout_seconds)

    async def complete_json(
        self, *, system: str, user: str, schema: dict[str, Any], max_tokens: int = 256
    ) -> LLMResponse:
        started = time.perf_counter()
        payload = {
            "model": self.model,
            "stream": False,
            "format": schema,
            # qwen2.5:7b roda em CPU nesta VPS (~3 tok/s): num_predict alto faz o
            # modelo estourar o timeout. O schema com anyOf/format=date induz o
            # grammar GBNF a gerar ate o limite; 256 tokens bastam para o JSON
            # de extracao (medido: ~123 tokens, 22s). O writer usa max_tokens=300.
            "options": {
                "num_predict": max_tokens,
                "temperature": 0.2,
                "num_ctx": 4096,
            },
            "keep_alive": "10m",
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        try:
            response = await self._client.post(f"{self.base_url}/api/chat", json=payload)
            response.raise_for_status()
            data = response.json()
        except httpx2.HTTPError as exc:
            log.warning("ollama_indisponivel", error_type=type(exc).__name__)
            raise LLMUnavailableError("falha de conexao com Ollama") from exc

        message = data.get("message") or {}
        text = message.get("content", "")
        if not text:
            raise LLMUnavailableError("Ollama respondeu sem texto")

        return LLMResponse(
            text=text,
            model=str(data.get("model", self.model)),
            input_tokens=int(data.get("prompt_eval_count", 0) or 0),
            output_tokens=int(data.get("eval_count", 0) or 0),
            latency_seconds=time.perf_counter() - started,
        )
