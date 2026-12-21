"""Guarda de entrada pt-BR (D138): modos off/shadow/enforce, telemetria e trilha de auditoria.

Ponto único de entrada para qualquer canal (`whatsapp`, `telegram`, `web`): o motor chama
`aplicar_guardrails_entrada` uma vez por turno, logo depois de tirar o carimbo de encaminhada, e o
chat da ficha web (PR-C2) consome a mesma interface com `channel="web"`, sem passar pelo
`pipeline._load`.

- `off`: desvio total, nada é calculado nem registrado.
- `shadow`: o texto não muda; compara os vereditos da DMN-08 (`injecao`) e da máscara de PII com e
  sem normalização e registra a divergência e os motivos.
- `enforce` (só para as imobiliárias da lista): o motor lê o texto canônico e a injeção vira o
  evento `injecao_descartada` (vocabulário fechado). Nunca bloqueia: o fluxo segue igual.

Qualquer exceção volta ao texto bruto e registra `guard_fail` (só o tipo do erro). Nenhum log
grava texto bruto, texto canônico ou trecho da conversa.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Final, Protocol, TypeGuard, get_args
from uuid import UUID

import structlog

from app.core.config import Settings, get_settings
from app.domain.dmn08_seguranca import RULE_VERSION, injecao
from app.domain.normalizacao_ptbr import (
    DEFAULT_MAX_CHARS,
    BusinessProfileName,
    ChannelType,
    NormalizationInput,
    NormalizationMode,
    NormalizationOutput,
    ShadowDivergenceReason,
    contar_pii,
    normalize_inbound,
)

log = structlog.get_logger(__name__)

EVENTO_AUDITORIA: Final = "injecao_descartada"
EVENTO_TELEMETRIA: Final = "normalizacao_entrada"
EVENTO_FALHA: Final = "guard_fail"
_CANAIS: Final = frozenset(get_args(ChannelType))
_PERFIS: Final = frozenset(get_args(BusinessProfileName))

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
        """Kill switch: `PTBR_NORMALIZATION_MODE=off` desliga tudo, inclusive a lista do piloto."""
        if self.mode == "off":
            return "off"
        return "enforce" if tenant_id in self.enforce_tenants else self.mode


@dataclass(frozen=True, slots=True)
class ResultadoEntrada:
    """Texto para o motor, sinal de injeção e o evento a auditar (quem tem sessão grava)."""

    texto: str | None
    modo: NormalizationMode
    injecao: bool = False
    payload_auditoria: Mapping[str, Any] = field(default_factory=dict)

    @property
    def auditar(self) -> bool:
        return bool(self.payload_auditoria)


class GuardaEntrada(Protocol):
    """Assinatura de `aplicar_guardrails_entrada`, injetada no motor (inversão de dependência)."""

    def __call__(
        self,
        raw_text: str | None,
        tenant_id: UUID,
        channel: str | None,
        trace_id: str | None,
        *,
        business_profile: str = ...,
        session_age_turns: int = ...,
    ) -> ResultadoEntrada: ...


@dataclass(frozen=True, slots=True)
class _Turno:
    texto: str
    modo: NormalizationMode
    canal: ChannelType
    perfil: BusinessProfileName
    tenant_id: UUID
    trace_id: str | None
    turnos: int


def aplicar_guardrails_entrada(
    raw_text: str | None,
    tenant_id: UUID,
    channel: str | None,
    trace_id: str | None,
    *,
    business_profile: str = "padrao",
    session_age_turns: int = 0,
    config: GuardrailsConfig | None = None,
    normalizar: Normalizador = normalize_inbound,
) -> ResultadoEntrada:
    """Aplica o modo da imobiliária ao texto recebido. Nunca levanta e nunca bloqueia."""
    config = config or GuardrailsConfig.from_settings(get_settings())
    modo = config.mode_for(tenant_id)
    if modo == "off" or not raw_text or not _canal_conhecido(channel):
        return ResultadoEntrada(texto=raw_text, modo="off")
    turno = _Turno(
        texto=raw_text, modo=modo, canal=channel, tenant_id=tenant_id, trace_id=trace_id,
        perfil=business_profile if _perfil_conhecido(business_profile) else "padrao",
        turnos=max(session_age_turns, 0),
    )  # fmt: skip
    try:
        saida = normalizar(
            NormalizationInput(
                raw_text=raw_text, channel=turno.canal, tenant_id=tenant_id,
                business_profile=turno.perfil, session_age_turns=turno.turnos, mode=modo,
                max_chars=config.max_chars,
            )
        )  # fmt: skip
        return _resultado(turno, saida)
    except Exception as exc:  # guarda nunca derruba o turno (fail-open auditado)
        return _falha(turno, exc)


def guarda_configurada(config: GuardrailsConfig) -> GuardaEntrada:
    """A guarda com a configuração lida uma vez no boot, para injetar no motor."""

    def guarda(
        raw_text: str | None,
        tenant_id: UUID,
        channel: str | None,
        trace_id: str | None,
        *,
        business_profile: str = "padrao",
        session_age_turns: int = 0,
    ) -> ResultadoEntrada:
        return aplicar_guardrails_entrada(
            raw_text, tenant_id, channel, trace_id, business_profile=business_profile,
            session_age_turns=session_age_turns, config=config,
        )  # fmt: skip

    return guarda


def _canal_conhecido(channel: str | None) -> TypeGuard[ChannelType]:
    return channel in _CANAIS


def _perfil_conhecido(perfil: str) -> TypeGuard[BusinessProfileName]:
    return perfil in _PERFIS


def motivos_divergencia(
    texto: str, saida: NormalizationOutput
) -> tuple[ShadowDivergenceReason, ...]:
    """Vereditos com e sem normalização: injeção (DMN-08) e contagem de PII (`mask_pii`)."""
    motivos: list[ShadowDivergenceReason] = []
    if saida.injection_detected != injecao(texto):
        motivos.extend(saida.signal_layers)
    if saida.pii_hints_count != contar_pii(texto):
        motivos.append("pii_delta")
    return tuple(dict.fromkeys(motivos))


def _resultado(turno: _Turno, saida: NormalizationOutput) -> ResultadoEntrada:
    motivos = motivos_divergencia(turno.texto, saida)
    log.info(
        EVENTO_TELEMETRIA,
        tenant_id=str(turno.tenant_id),
        trace_id=turno.trace_id,
        channel=turno.canal,
        business_profile=turno.perfil,
        mode=turno.modo,
        mutations_detected=list(saida.mutations_detected),
        pii_hints_count=saida.pii_hints_count,
        risk_hint=saida.risk_hint,
        btv_weight=saida.btv_weight,
        shadow_diverged=bool(motivos),
        shadow_divergence_reasons=list(motivos),
        duration_us=saida.duration_us,
        truncated=saida.truncated,
    )
    if turno.modo != "enforce":
        return ResultadoEntrada(texto=turno.texto, modo=turno.modo)
    detectou = saida.injection_detected or injecao(turno.texto)
    payload = _payload(turno.canal, list(saida.mutations_detected)) if detectou else {}
    return ResultadoEntrada(
        texto=saida.canonical_text, modo=turno.modo, injecao=detectou, payload_auditoria=payload
    )


def _falha(turno: _Turno, exc: Exception) -> ResultadoEntrada:
    # Só o tipo do erro: a mensagem da exceção pode carregar trecho da conversa.
    log.warning(
        EVENTO_FALHA,
        error_type=type(exc).__name__,
        tenant_id=str(turno.tenant_id),
        trace_id=turno.trace_id,
        channel=turno.canal,
        mode=turno.modo,
    )
    if turno.modo != "enforce" or not _injecao_segura(turno.texto):
        return ResultadoEntrada(texto=turno.texto, modo=turno.modo)
    return ResultadoEntrada(
        texto=turno.texto, modo=turno.modo, injecao=True,
        payload_auditoria=_payload(turno.canal, []),
    )  # fmt: skip


def _injecao_segura(texto: str) -> bool:
    try:
        return injecao(texto)
    except Exception:  # sem veredito, sem trilha; o texto bruto segue
        return False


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


__all__ = [
    "EVENTO_AUDITORIA",
    "EVENTO_FALHA",
    "EVENTO_TELEMETRIA",
    "GuardaEntrada",
    "GuardrailsConfig",
    "ResultadoEntrada",
    "aplicar_guardrails_entrada",
    "guarda_configurada",
    "motivos_divergencia",
]
