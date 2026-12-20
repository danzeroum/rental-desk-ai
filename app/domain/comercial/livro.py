"""Registro anônimo do atendimento comercial no livro de decisões (D123 + D130). Puro.

Uma linha por evento: a categoria (`intent` = evento em minúsculas), a regra DMN acionada, a
flag de horário BRT e os motivos da trava de saída — tudo de listas fechadas. Nunca entra:
texto da conversa, nome, telefone, empresa, cidade, porte ou o trecho da contraproposta (esses
ficam só na ficha, com RLS e retenção).
"""

from __future__ import annotations

from typing import Any, Final

from app.domain.comercial import textos
from app.domain.comercial.motor import Evento
from app.domain.comercial.regras_dmn import MotivoTrava, Regra
from app.domain.decision_ledger import DecisionRecord, ValidatorOutcome

HANDOFF_COMERCIAL: Final = "comercial"
CHAVES: Final = frozenset(
    {"evento_comercial", "regra_dmn", "fora_horario", "trava_saida", "takeover"}
)
"""As únicas chaves de `elevated_details` de uma linha comercial."""


def registro_comercial(
    *,
    correlation_id: str,
    evento: Evento,
    regra: Regra,
    fora_horario: bool,
    passagem: bool = False,
    takeover: bool = False,
    trava: tuple[MotivoTrava, ...] = (),
    is_test_drive: bool = False,
) -> DecisionRecord:
    """Toda linha comercial é "elevada": é a forma de o livro guardar a flag de horário e a
    regra sem coluna nova (o `CHECK` só aceita detalhes em linha elevada)."""
    detalhes: dict[str, Any] = {
        "evento_comercial": Evento(evento).value,
        "regra_dmn": Regra(regra).value,
        "fora_horario": bool(fora_horario),
        "trava_saida": sorted(MotivoTrava(m).value for m in trava),
        "takeover": bool(takeover),
    }
    return DecisionRecord(
        correlation_id=correlation_id,
        is_test_drive=is_test_drive,
        catalog_hash=None,
        intent=Evento(evento).value.lower(),
        rule_applied=Regra(regra).value,
        validator_outcome=ValidatorOutcome.FALLBACK if trava else ValidatorOutcome.SKIPPED,
        handoff_reason=HANDOFF_COMERCIAL if passagem or takeover else None,
        llm_model=None,
        prompt_version=textos.VERSAO,
        tokens_in=0,
        tokens_out=0,
        property_codes=(),
        elevated_event=True,
        elevated_details=detalhes,
    )
