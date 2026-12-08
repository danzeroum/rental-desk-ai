"""Perfil institucional da imobiliária (D058): endereço, horário, telefone, CRECI e região.

Cadastrado pelo gestor (Configurações) ou pela CLI; o assistente responde perguntas frias
("onde fica?", "que horas abre?") só com o que está aqui ou na aba Regras — nunca com o LLM."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Annotated, Any, Final

from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator

MAX_FIELD: Final = 200

ProfileText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=MAX_FIELD)]


class InstitutionalProfile(BaseModel):
    """Texto livre aprovado pela imobiliária; campo vazio = não cadastrado."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    office_address: ProfileText | None = None
    business_hours: ProfileText | None = None
    contact_phone: ProfileText | None = None
    creci: ProfileText | None = None
    service_region: ProfileText | None = None

    @field_validator("*", mode="after")
    @classmethod
    def _blank_is_none(cls, value: str | None) -> str | None:
        return value or None

    def stored(self) -> dict[str, str]:
        """Só os campos preenchidos (o JSONB do tenant)."""
        return {k: v for k, v in self.model_dump().items() if v}


@dataclass(frozen=True)
class InfoTopic:
    field: str
    label: str
    cues: tuple[str, ...]
    """Palavras (sem acento) que, na pergunta ou na chave da aba Regras, indicam o assunto."""


INFO_TOPICS: Final = (
    InfoTopic("office_address", "Endereço", (
        "endereco", "onde fica", "onde voces ficam", "onde e a imobiliaria", "localizacao",
        "escritorio", "sede", "loja",
    )),
    InfoTopic("business_hours", "Horário de atendimento", (
        "horario", "funcionamento", "plantao", "abre", "fecha", "que horas",
    )),
    InfoTopic("contact_phone", "Telefone", ("telefone", "fone", "ligar", "numero fixo")),
    InfoTopic("creci", "CRECI", ("creci",)),
    InfoTopic("service_region", "Região atendida", (
        "regiao", "regioes", "cidades", "bairros", "atuam", "atendem em", "area de atuacao",
    )),
)  # fmt: skip
FIELDS: Final = tuple(t.field for t in INFO_TOPICS)


def fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def asked_topics(question: str) -> list[InfoTopic]:
    folded = fold(question)
    return [t for t in INFO_TOPICS if any(cue in folded for cue in t.cues)]


def profile_from(raw: Mapping[str, Any] | None) -> dict[str, str]:
    """JSONB salvo → só os campos conhecidos com texto (tolera chave antiga ou vazia)."""
    return {k: str(v) for k, v in (raw or {}).items() if k in FIELDS and v}


def _sentence(label: str, value: str) -> str:
    return f"{label}: {value.strip().rstrip('.')}."


def institutional_lines(
    profile: Mapping[str, str], rules: Mapping[str, str], question: str
) -> tuple[list[str], list[str]]:
    """Para cada assunto perguntado: a frase do perfil, senão a da aba Regras. Devolve as frases e
    os assuntos sem cadastro (a equipe confirma)."""
    lines: list[str] = []
    missing: list[str] = []
    for topic in asked_topics(question):
        value = profile.get(topic.field)
        if value:
            if topic.field == "creci":
                # D068: inscrição exibida em maiúsculas; observações entre parênteses ficam.
                idx = value.find("(")
                value = value[:idx].upper() + value[idx:] if idx != -1 else value.upper()
            lines.append(_sentence(topic.label, value))
            continue
        rule = next(
            ((k, v) for k, v in rules.items() if any(c in fold(k) for c in topic.cues)), None
        )
        if rule is not None:
            lines.append(_sentence(f"{rule[0][:1].upper()}{rule[0][1:]}", rule[1]))
        else:
            missing.append(topic.label.lower())
    return lines, missing


_CITY_UF: Final = re.compile(r"([^\W\d_][^\W\d_ ]*(?: [^\W\d_]+)*)\s*[-/]\s*[A-Z]{2}\b")
"""Cidade seguida da UF: "Bertioga - SP", "Guarujá/SP"."""
_CONNECTOR: Final = re.compile(r"^(?:e|ou)\s+")


def profile_cities(profile: Mapping[str, str]) -> frozenset[str]:
    """Cidades citadas no endereço e na região atendida ("…, Bertioga - SP"): na busca, "em
    Bertioga" é a cidade toda, não um bairro (D059)."""
    found = (
        m.group(1)
        for field in ("office_address", "service_region")
        for m in _CITY_UF.finditer(profile.get(field, ""))
    )
    return frozenset(_CONNECTOR.sub("", fold(city).strip()) for city in found)


# --- Fora da região atendida (D079, A08) ----------------------------------------------------

KNOWN_CITIES: Final = (
    "Ubatuba", "Caraguatatuba", "São Sebastião", "Ilhabela", "Bertioga", "Guarujá", "Santos",
    "São Vicente", "Praia Grande", "Mongaguá", "Itanhaém", "Peruíbe", "Cubatão", "Ilha Comprida",
    "Iguape", "Cananéia", "Paraty", "Angra dos Reis", "Ilha Grande", "Rio de Janeiro", "Búzios",
    "Cabo Frio", "Arraial do Cabo", "Florianópolis", "Balneário Camboriú", "Bombinhas",
    "Porto Belo", "Campos do Jordão", "Maresias", "Juquehy", "Camburi", "Boiçucanga",
)  # fmt: skip
"""Destinos que um cliente pode pedir; o que conta como atendido vem do perfil e do catálogo."""
_PLACE_PREPOSITION: Final = r"\b(?:em|no|na|de|do|da|para|pra|pro|perto de|por|ate|ou|e)\s+"


def cities_out_of_region(
    text: str, profile: Mapping[str, str], places: frozenset[str] = frozenset()
) -> list[str]:
    """Cidades pedidas fora da região atendida (`service_region`/endereço do perfil e bairros do
    catálogo). Vazia sem região cadastrada (não há com o que comparar) ou quando o cliente também
    cita um lugar atendido ("Ubatuba ou Guarujá" na imobiliária do Guarujá segue a busca)."""
    region = fold(f"{profile.get('service_region') or ''} {profile.get('office_address') or ''}")
    if not (profile.get("service_region") or "").strip():
        return []
    folded = fold(text)
    named = [
        city for city in KNOWN_CITIES
        if re.search(rf"{_PLACE_PREPOSITION}(?:o |a )?{re.escape(fold(city))}\b", folded)
    ]  # fmt: skip
    local = {fold(place) for place in places}
    outside = [c for c in named if fold(c) not in region and fold(c) not in local]
    return outside if outside and len(outside) == len(named) else []
