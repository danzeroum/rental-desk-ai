"""D077: cliente openai_compatible (Maritaca) com transporte simulado: nada sai para a rede."""

from __future__ import annotations

import json
from typing import Any

import httpx2
import pytest

from app.adapters.factory import build_llm
from app.adapters.llm import LLMUnavailableError
from app.adapters.openai_compatible_llm import OpenAICompatibleLLMClient
from app.core.config import LLMProvider
from tests.conftest import make_settings

SCHEMA = {"type": "object", "properties": {"intent": {"type": "string"}}, "required": ["intent"]}


def _ok(content: str | None = '{"intent": "search"}', finish: str = "stop") -> dict[str, Any]:
    return {
        "model": "S5",
        "choices": [{"message": {"content": content}, "finish_reason": finish}],
        "usage": {"prompt_tokens": 40, "completion_tokens": 12},
    }


def _client(handler: Any, **kw: Any) -> OpenAICompatibleLLMClient:
    return OpenAICompatibleLLMClient(
        base_url="https://chat.maritaca.ai/api/", model="S5", api_key="k-teste",
        transport=httpx2.MockTransport(handler), **kw,
    )  # fmt: skip


async def test_sends_schema_reasoning_and_key_and_reads_usage() -> None:
    seen: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(200, json=_ok())

    response = await _client(handler).complete_json(system="s", user="u", schema=SCHEMA)
    assert response.text == '{"intent": "search"}' and response.model == "S5"
    assert (response.input_tokens, response.output_tokens) == (40, 12)
    request = seen[0]
    assert str(request.url) == "https://chat.maritaca.ai/api/chat/completions"
    assert request.headers["authorization"] == "Bearer k-teste"
    body = json.loads(request.content)
    assert body["reasoning_effort"] == "none" and body["model"] == "S5"
    assert body["response_format"]["json_schema"]["schema"] == SCHEMA
    assert body["response_format"]["json_schema"]["strict"] is True
    assert [m["role"] for m in body["messages"]] == ["system", "user"]


async def test_empty_reasoning_effort_is_not_sent() -> None:
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        bodies.append(json.loads(request.content))
        return httpx2.Response(200, json=_ok())

    await _client(handler, reasoning_effort="").complete_json(system="s", user="u", schema=SCHEMA)
    assert "reasoning_effort" not in bodies[0]


@pytest.mark.parametrize("data", [_ok(finish="length"), _ok(content=None), {"choices": []}])
async def test_cut_empty_or_malformed_answer_is_unavailable(data: dict[str, Any]) -> None:
    client = _client(lambda request: httpx2.Response(200, json=data))
    with pytest.raises(LLMUnavailableError):
        await client.complete_json(system="s", user="u", schema=SCHEMA)


async def test_retries_429_and_5xx_then_succeeds() -> None:
    statuses = iter([429, 503])

    def handler(request: httpx2.Request) -> httpx2.Response:
        code = next(statuses, 200)
        return httpx2.Response(code, json=_ok() if code == 200 else {"error": "x"})

    response = await _client(handler).complete_json(system="s", user="u", schema=SCHEMA)
    assert response.text.startswith("{")


async def test_client_error_is_not_retried() -> None:
    calls: list[int] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        calls.append(1)
        return httpx2.Response(400, json={"error": {"message": "schema"}})

    with pytest.raises(LLMUnavailableError, match="HTTP 400"):
        await _client(handler).complete_json(system="s", user="u", schema=SCHEMA)
    assert len(calls) == 1


async def test_network_failure_exhausts_retries() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("sem rede", request=request)

    with pytest.raises(LLMUnavailableError, match="ConnectError"):
        await _client(handler, max_retries=1).complete_json(system="s", user="u", schema=SCHEMA)


def test_factory_and_production_checks() -> None:
    settings = make_settings(
        llm_provider=LLMProvider.OPENAI_COMPATIBLE, llm_model="S5-br-sp",
        llm_base_url="https://chat.maritaca.ai/api",
    )  # fmt: skip
    client = build_llm(settings)
    assert isinstance(client, OpenAICompatibleLLMClient) and client.model == "S5-br-sp"
    with pytest.raises(ValueError, match="LLM_BASE_URL"):
        OpenAICompatibleLLMClient(base_url="", model="S5")
