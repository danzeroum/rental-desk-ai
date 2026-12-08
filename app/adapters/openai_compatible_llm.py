"""Cliente de LLM para provedores com API compatível com a da OpenAI (D077).

Primeiro uso: Maritaca (`https://chat.maritaca.ai/api`, modelos `S5`, `S5-br-sp` com inferência
em São Paulo, `sabiazinho-4`…). Endpoint `POST {base}/chat/completions` com `response_format`
= JSON Schema estrito; a validação do conteúdo continua no domínio (`parse_extraction`,
`validate_phrase`), como nos outros clientes.

`reasoning_effort`: modelos com raciocínio (o `S5`) gastam ~240 tokens de raciocínio por
extração com o padrão e podem cortar o JSON no limite de tokens; `none` desliga o raciocínio
(medido: 4,0 s → 1,7 s). Vazio = não envia o parâmetro (para provedores que não o aceitam).

Qualquer falha (rede, limite, 4xx/5xx, saída cortada, resposta vazia) vira `LLMUnavailableError`:
o pipeline responde com a contingência e passa ao corretor (SPEC, seção 7, item 10). A chave só
vai no cabeçalho `Authorization`; nunca em log.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any, Final

import httpx2

from app.adapters.llm import LLMResponse, LLMUnavailableError
from app.core.logging import get_logger

log = get_logger(__name__)

RETRYABLE_STATUS: Final = frozenset({429, 500, 502, 503, 504})
SCHEMA_NAME: Final = "resposta"


class OpenAICompatibleLLMClient:
    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        api_key: str = "",
        reasoning_effort: str = "none",
        temperature: float = 0.2,
        timeout_seconds: float = 20.0,
        max_retries: int = 2,
        transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:
        if not base_url or not model:
            raise ValueError("LLM_BASE_URL e LLM_MODEL são obrigatórios com openai_compatible")
        self.url = f"{base_url.rstrip('/')}/chat/completions"
        self.model, self.reasoning_effort, self.temperature = model, reasoning_effort, temperature
        self.max_retries = max_retries
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._client = httpx2.AsyncClient(
            timeout=timeout_seconds, headers=headers, transport=transport
        )

    def _payload(
        self, system: str, user: str, schema: dict[str, Any], max_tokens: int
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": self.model,
            "max_tokens": max_tokens,
            "temperature": self.temperature,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": SCHEMA_NAME, "schema": schema, "strict": True},
            },
        }
        if self.reasoning_effort:
            payload["reasoning_effort"] = self.reasoning_effort
        return payload

    async def _post(self, payload: dict[str, Any]) -> dict[str, Any]:
        """POST com nova tentativa em falha de rede, 429 e 5xx (espera curta e crescente)."""
        for attempt in range(self.max_retries + 1):
            try:
                response = await self._client.post(self.url, json=payload)
            except httpx2.HTTPError as exc:
                error: str = type(exc).__name__
                retryable = True
            else:
                if response.status_code < 400:  # noqa: PLR2004
                    data: dict[str, Any] = response.json()
                    return data
                error, retryable = (
                    f"HTTP {response.status_code}",
                    (response.status_code in RETRYABLE_STATUS),
                )
            if not retryable or attempt == self.max_retries:
                log.warning("llm_compat_indisponivel", erro=error, tentativas=attempt + 1)
                raise LLMUnavailableError(f"provedor de IA indisponível ({error})")
            await asyncio.sleep(0.5 * (attempt + 1))
        raise LLMUnavailableError("provedor de IA indisponível")  # pragma: no cover

    async def complete_json(
        self, *, system: str, user: str, schema: dict[str, Any], max_tokens: int = 1024
    ) -> LLMResponse:
        started = time.perf_counter()
        data = await self._post(self._payload(system, user, schema, max_tokens))
        try:
            choice = data["choices"][0]
            text = choice["message"].get("content") or ""
        except (KeyError, IndexError, TypeError, AttributeError) as exc:
            raise LLMUnavailableError("resposta do provedor fora do formato esperado") from exc
        if choice.get("finish_reason") == "length" or not text:
            log.warning("llm_compat_resposta_inutil", finish_reason=choice.get("finish_reason"))
            raise LLMUnavailableError("resposta do provedor cortada ou vazia")
        usage = data.get("usage") or {}
        return LLMResponse(
            text=str(text),
            model=str(data.get("model") or self.model),
            input_tokens=int(usage.get("prompt_tokens") or 0),
            output_tokens=int(usage.get("completion_tokens") or 0),
            latency_seconds=time.perf_counter() - started,
        )
