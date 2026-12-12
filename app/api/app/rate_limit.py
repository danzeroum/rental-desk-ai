"""Limite de ritmo da API do app móvel (pse-suite S-02, OWASP API4).

Balde de fichas por sessão (família `sid` do access token), aplicado DEPOIS da autenticação:
a chave vem do token conferido, então trocar cabeçalho ou IP não zera o balde. Cabe uma rajada
de `burst` pedidos (abrir telas dispara poucos de uma vez); depois, `per_minute` por minuto.
Estourou: `429 RATE_LIMITED` com `Retry-After`. Login, TOTP e refresh têm o bloqueio de conta
próprio e não passam por aqui.

O estado mora no Redis (atômico em Lua, vale entre processos) e o relógio é o do app, para os
testes controlarem o tempo. Redis fora do ar não derruba a API: o pedido passa e o log avisa
(o limite é contenção, não autorização).
"""

from __future__ import annotations

import math
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Final

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.config import Settings
from app.core.logging import get_logger

log = get_logger(__name__)

KEY_PREFIX: Final = "rd:app_rl:"

# KEYS[1] = balde; ARGV = agora (ms), capacidade, fichas por ms, ttl (ms).
# Devolve {permitido (0/1), ms até a próxima ficha}.
_BUCKET: Final = """
local now = tonumber(ARGV[1])
local cap = tonumber(ARGV[2])
local rate = tonumber(ARGV[3])
local ttl = tonumber(ARGV[4])
local state = redis.call('HMGET', KEYS[1], 'tokens', 'at')
local tokens = tonumber(state[1])
local at = tonumber(state[2])
if tokens == nil then
  tokens = cap
  at = now
end
if now > at then
  tokens = math.min(cap, tokens + (now - at) * rate)
  at = now
end
local allowed = 0
local wait = 0
if tokens >= 1 then
  tokens = tokens - 1
  allowed = 1
else
  wait = math.ceil((1 - tokens) / rate)
end
redis.call('HSET', KEYS[1], 'tokens', tostring(tokens), 'at', tostring(at))
redis.call('PEXPIRE', KEYS[1], ttl)
return {allowed, wait}
"""


@dataclass(frozen=True)
class Verdict:
    allowed: bool
    retry_after_seconds: int = 0


class AppRateLimit:
    def __init__(self, redis: Redis, *, burst: int, per_minute: int) -> None:
        if burst < 1 or per_minute < 1:
            raise ValueError("burst e per_minute precisam ser positivos")
        self._redis = redis
        self._burst = burst
        self._per_ms = per_minute / 60_000
        self._ttl_ms = math.ceil(burst / self._per_ms) + 1_000
        self._script = redis.register_script(_BUCKET)

    async def check(self, sid: uuid.UUID, now: datetime) -> Verdict:
        now_ms = int(now.timestamp() * 1000)
        try:
            allowed, wait_ms = await self._script(
                keys=[f"{KEY_PREFIX}{sid}"],
                args=[now_ms, self._burst, repr(self._per_ms), self._ttl_ms],
            )
        except RedisError as exc:
            log.warning("limite_app_indisponivel", error_type=type(exc).__name__)
            return Verdict(True)
        if int(allowed):
            return Verdict(True)
        return Verdict(False, max(1, math.ceil(int(wait_ms) / 1000)))


def app_rate_limit(redis: Redis, settings: Settings) -> AppRateLimit | None:
    """O limite configurado por ambiente; `APP_API_RATE_PER_MINUTE=0` desliga."""
    if settings.app_api_rate_per_minute == 0:
        return None
    return AppRateLimit(
        redis, burst=settings.app_api_rate_burst, per_minute=settings.app_api_rate_per_minute
    )
