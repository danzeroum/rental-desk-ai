"""Resumo executivo de um link de test-drive (D119). Puro: fatos estruturados entram, um
dicionário JSON sai. A mesma função calcula a tela ao vivo e o retrato congelado antes do
expurgo, então os dois são iguais por construção.

Só contagens, códigos de imóvel e títulos do catálogo aprovado (campos públicos). Nada de
telefone, nome, e-mail, IP, texto de conversa nem endereço/CEP do imóvel (D101). Os fatos vêm
só das conversas dos telefones fictícios dos visitantes do link: nunca de atendimento real.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Final

from app.domain.decision import Action, HandoffReason
from app.domain.hours import BusinessHours
from app.domain.modality import LABELS, ORDER, Modality

VERSION: Final = 1
TOP_PROPERTIES: Final = 10
SHORT_TITLE: Final = 60

ORIGIN_LIVE: Final = "ao_vivo"
ORIGIN_FROZEN: Final = "congelado_pos_encerramento"
ORIGIN_LEGACY: Final = "indisponivel_legado"

ORIGIN_LABELS: Final = {
    ORIGIN_LIVE: "Ao vivo: as conversas do link ainda existem e os números mudam com elas.",
    ORIGIN_FROZEN: "Congelado no encerramento: as conversas foram apagadas e os números ficaram.",
    ORIGIN_LEGACY: "Indisponível: o link foi encerrado antes do resumo existir (dados apagados).",
}
MODALITY_LABELS: Final = {m.value: LABELS[m] for m in ORDER}
REFUSAL_LABELS: Final = {
    "fora_de_escopo": "Assunto fora de imóveis",
    "fora_da_regiao": "Cidade fora da região atendida",
    "modalidade_nao_atendida": "Modalidade que a imobiliária não faz",
    "frases_barradas_pelo_validador": "Frases da IA barradas pelo validador",
}

SAFE_REFUSALS: Final = {
    Action.OUT_OF_SCOPE: "fora_de_escopo",
    Action.OUT_OF_REGION: "fora_da_regiao",
    Action.UNSUPPORTED_MODALITY: "modalidade_nao_atendida",
}
"""Ação decidida pelo código que recusa sem inventar resposta e sem chamar corretor."""

HANDOFF_LABELS: Final = {
    HandoffReason.NEGOTIATE: "Negociação",
    HandoffReason.COMPLAINT: "Reclamação",
    HandoffReason.PAYMENT: "Pagamento",
    HandoffReason.CANCEL: "Cancelamento",
    HandoffReason.HUMAN: "Pediu atendente",
    HandoffReason.CHOOSE: "Escolheu um imóvel",
    HandoffReason.VISIT: "Visita",
    HandoffReason.PROPOSAL: "Proposta",
    HandoffReason.GUARANTEE: "Garantia",
    HandoffReason.COMMERCIAL: "Comercial",
    HandoffReason.OUT_OF_SCOPE: "Fora do escopo",
    HandoffReason.OTHER_LANGUAGE: "Outro idioma",
    HandoffReason.CLARIFICATION: "Não entendeu após tentativas",
    HandoffReason.LLM_UNAVAILABLE: "IA indisponível",
}


@dataclass(frozen=True)
class Turn:
    """Uma resposta enviada (`response_sent`), só com os campos estruturados que contam."""

    action: str | None
    requested_modality: str | None
    search_modality: str | None
    searched: bool
    validator_rejected: bool

    @classmethod
    def from_audit(cls, payload: Mapping[str, Any]) -> Turn:
        decision = payload.get("decision") or {}
        search = payload.get("search")
        validator = payload.get("validator") or {}
        return cls(
            action=decision.get("action"),
            requested_modality=decision.get("requested_modality"),
            search_modality=(search or {}).get("modality"),
            searched=isinstance(search, dict),
            validator_rejected=bool(validator.get("rejections")),
        )

    @property
    def modality(self) -> str | None:
        """Pedido explícito, senão a modalidade da busca; busca sem modalidade é temporada."""
        if self.requested_modality:
            return self.requested_modality
        if self.search_modality:
            return self.search_modality
        return Modality.TEMPORADA.value if self.searched else None


@dataclass(frozen=True)
class Facts:
    tenant_name: str
    link_id: str
    mode: str
    created_at: datetime
    expires_at: datetime
    visitors: int
    visits: int
    messages_used: int
    max_messages: int
    inbound: int
    answered: int
    first_inbound: Sequence[datetime]
    hours: BusinessHours
    turns: Sequence[Turn]
    shown_codes: Sequence[str]
    titles: Mapping[str, str]
    handoff_reasons: Sequence[str]
    modalities: Sequence[str] = field(default_factory=tuple)
    """As modalidades que a imobiliária atende, para mostrar zero onde não houve pedido."""


def summarize(facts: Facts) -> dict[str, Any]:
    """Fatos → resumo. Determinístico: mesma entrada, mesmo JSON (ordem incluída)."""
    off_hours = sum(not facts.hours.is_open(moment) for moment in facts.first_inbound)
    return {
        "versao": VERSION,
        "imobiliaria": facts.tenant_name,
        "link": {
            "id": facts.link_id,
            "modo": facts.mode,
            "criado_em": facts.created_at.isoformat(),
            "vence_em": facts.expires_at.isoformat(),
        },
        "sessoes": {"visitantes": facts.visitors, "aberturas": facts.visits},
        "mensagens": {
            "recebidas": facts.inbound,
            "respondidas": facts.answered,
            "cota_usada": facts.messages_used,
            "cota_total": facts.max_messages,
            "uso_percentual": _percent(facts.messages_used, facts.max_messages),
        },
        "conversas": {
            "total": len(facts.first_inbound),
            "fora_do_horario": off_hours,
            "no_horario": len(facts.first_inbound) - off_hours,
        },
        "modalidades": _modalities(facts.turns, facts.modalities),
        "imoveis_mais_mostrados": _top(facts.shown_codes, facts.titles),
        "passagens": _handoffs(facts.handoff_reasons),
        "recusas_seguras": _refusals(facts.turns),
    }


def short_title(title: str) -> str:
    text = " ".join(title.split())
    return text if len(text) <= SHORT_TITLE else text[: SHORT_TITLE - 1].rstrip() + "…"


def _percent(used: int, limit: int) -> int:
    return round(100 * used / limit) if limit > 0 else 0


def _modalities(turns: Iterable[Turn], offered: Iterable[str]) -> dict[str, int]:
    counts = Counter(t.modality for t in turns if t.modality)
    keys = [m.value for m in ORDER if m.value in set(offered) or counts[m.value]]
    return {key: counts[key] for key in keys}


def _top(codes: Iterable[str], titles: Mapping[str, str]) -> list[dict[str, Any]]:
    counts = Counter(codes)
    ranked = sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:TOP_PROPERTIES]
    return [
        {"codigo": code, "titulo_curto": short_title(titles.get(code, "")), "vezes": times}
        for code, times in ranked
    ]


def _handoffs(reasons: Iterable[str]) -> dict[str, Any]:
    counts = Counter(reasons)
    ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    return {
        "total": sum(counts.values()),
        "por_motivo": [
            {"motivo": reason, "rotulo": _handoff_label(reason), "quantidade": times}
            for reason, times in ordered
        ],
    }


def _handoff_label(reason: str) -> str:
    try:
        return HANDOFF_LABELS[HandoffReason(reason)]
    except ValueError:
        return "Outro motivo"


def _refusals(turns: Sequence[Turn]) -> dict[str, int]:
    names = {action.value: name for action, name in SAFE_REFUSALS.items()}
    counts = Counter(names[t.action] for t in turns if t.action in names)
    by_kind = {name: counts[name] for name in SAFE_REFUSALS.values()}
    return {
        "total": sum(by_kind.values()),
        **by_kind,
        "frases_barradas_pelo_validador": sum(t.validator_rejected for t in turns),
    }
