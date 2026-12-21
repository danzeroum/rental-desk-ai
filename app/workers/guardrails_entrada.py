"""Normalização pt-BR no turno recebido (D138): modos off/shadow/enforce, telemetria e auditoria.

A função de domínio (`app.domain.normalizacao_ptbr`) é pura; aqui ficam a escolha do modo por
imobiliária, o log estruturado (sem nenhum texto da conversa) e o payload de vocabulário
fechado do evento `injecao_descartada`. Injeção nunca bloqueia: é sinal + trilha, o fluxo segue.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Final, TypeGuard, get_args
from uuid import UUID

import structlog

from app.core.config import Settings
from app.domain.dmn08_seguranca import RULE_VERSION, injecao
from app.domain.normalizacao_ptbr import (
    DEFAULT_MAX_CHARS,
    Channel,
    NormalizationInput,
    NormalizationMode,
    NormalizationOutput,
    contar_pii,
    normalize_inbound,
)

log = structlog.get_logger(__name__)

EVENTO_AUDITORIA: Final = "injecao_descartada"
_CANAIS: Final = frozenset(get_args(Channel))

Normalizador = Callable[[NormalizationInput], NormalizationOutput]


@dataclass(frozen=True, slots=True)
class GuardrailsConfig:
    """Modo global + imobiliárias do piloto em `enforce` (sem migração: só ambiente)."""

    mode: NormalizationMode = "off"
    max_chars: int = DEFAULT_MAX_CHARS
    enforce_tenants: frozenset[UUID] = field(default_factory=frozenset)

    @classmethod
    def from_settings(cls, settings: Settings) -> GuardrailsConfig:
        return cls(
            mode=settings.ptbr_normalization_mode,
            max_chars=settings.ptbr_normalization_max_chars,
            enforce_tenants=settings.ptbr_normalization_enforce_tenant_set,
        )

    def mode_for(self, tenant_id: UUID) -> NormalizationMode:
        return "enforce" if tenant_id in self.enforce_tenants else self.mode


@dataclass(frozen=True, slots=True)
class ResultadoEntrada:
    """O que o pipeline usa: texto para o motor, sinal de injeção e o evento a auditar."""

    texto: str | None
    modo: NormalizationMode
    injecao: bool = False
    payload_auditoria: Mapping[str, Any] = field(default_factory=dict)

    @property
    def auditar(self) -> bool:
        return bool(self.payload_auditoria)


def avaliar_entrada(
    texto: str | None,
    *,
    tenant_id: UUID,
    channel: str | None,
    session_age_turns: int,
    config: GuardrailsConfig,
    normalizar: Normalizador = normalize_inbound,
) -> ResultadoEntrada:
    """Aplica o modo da imobiliária. Nunca levanta: falha do normalizador volta ao texto bruto."""
    modo = config.mode_for(tenant_id)
    if modo == "off" or not texto or not _canal_conhecido(channel):
        return ResultadoEntrada(texto=texto, modo="off")
    contexto = _Contexto(texto, modo, channel, tenant_id, max(session_age_turns, 0))
    try:
        saida = normalizar(
            NormalizationInput(
                raw_text=texto,
                channel=channel,
                tenant_id=tenant_id,
                session_age_turns=contexto.turnos,
                mode=modo,
                max_chars=config.max_chars,
            )
        )
    except Exception as exc:  # guardrail nunca derruba o turno
        return _falha(contexto, exc)
    return _resultado(contexto, saida)


def _canal_conhecido(channel: str | None) -> TypeGuard[Channel]:
    return channel in _CANAIS


@dataclass(frozen=True, slots=True)
class _Contexto:
    texto: str
    modo: NormalizationMode
    canal: str
    tenant_id: UUID
    turnos: int


def _resultado(ctx: _Contexto, saida: NormalizationOutput) -> ResultadoEntrada:
    alerta = saida.risk_hint == "review" and not saida.truncated
    alerta_bruto = injecao(ctx.texto)
    divergiu = alerta != alerta_bruto or contar_pii(ctx.texto) != saida.pii_hints_count
    log.info(
        "normalizacao_entrada",
        tenant_id=str(ctx.tenant_id),
        mode=ctx.modo,
        channel=ctx.canal,
        mutations_detected=list(saida.mutations_detected),
        pii_hints_count=saida.pii_hints_count,
        risk_hint=saida.risk_hint,
        injecao=alerta or alerta_bruto,
        shadow_diverged=divergiu,
        duration_us=saida.duration_us,
        truncated=saida.truncated,
        session_age_turns=ctx.turnos,
    )
    if ctx.modo != "enforce":
        return ResultadoEntrada(texto=ctx.texto, modo=ctx.modo)
    detectou = alerta or alerta_bruto
    payload = _payload(ctx.canal, list(saida.mutations_detected)) if detectou else {}
    return ResultadoEntrada(
        texto=saida.canonical_text, modo=ctx.modo, injecao=detectou, payload_auditoria=payload
    )


def _falha(ctx: _Contexto, exc: Exception) -> ResultadoEntrada:
    # Só o tipo do erro: a mensagem da exceção pode carregar trecho da conversa.
    log.warning(
        "normalizacao_falhou",
        tenant_id=str(ctx.tenant_id),
        mode=ctx.modo,
        channel=ctx.canal,
        error_type=type(exc).__name__,
    )
    if ctx.modo != "enforce" or not injecao(ctx.texto):
        return ResultadoEntrada(texto=ctx.texto, modo=ctx.modo)
    return ResultadoEntrada(
        texto=ctx.texto, modo=ctx.modo, injecao=True, payload_auditoria=_payload(ctx.canal, [])
    )


def _payload(channel: str, mutacoes: list[str]) -> dict[str, Any]:
    """Vocabulário fechado: nenhuma palavra da mensagem entra na trilha."""
    return {
        "regra": RULE_VERSION,
        "origem": "normalizacao_ptbr",
        "modo": "enforce",
        "canal": channel,
        "mutacoes": mutacoes,
        "fluxo": "segue",
    }


__all__ = ["EVENTO_AUDITORIA", "GuardrailsConfig", "ResultadoEntrada", "avaliar_entrada"]
