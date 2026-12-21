"""Chips do chat da Ficha Web (D139): perguntas prontas respondidas sem LLM. Puro, sem I/O.

Cada chip nasce de **um campo estruturado** do cadastro aprovado (número ou sim/não); campo vazio
não vira chip. Nenhum chip lê texto livre (título, observações, endereço, CEP), então nada da
D101 pode sair por aqui, e nenhum chip fala de preço, data ou disponibilidade: isso depende de
frescor e de confirmação do corretor e fica com o atendimento.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from app.domain.catalog import PropertyData

RULE_VERSION: Final = "ficha-chips-v1"


class Topico(StrEnum):
    CAPACIDADE = "capacidade"
    QUARTOS = "quartos"
    VAGAS = "vagas"
    PET = "pet"
    PISCINA = "piscina"
    WIFI = "wifi"
    AR = "ar"
    CHURRASQUEIRA = "churrasqueira"
    FESTA = "festa"
    PRAIA = "praia"
    MOBILIADO = "mobiliado"


@dataclass(frozen=True)
class Chip:
    topico: Topico
    rotulo: str


ROTULOS: Final = {
    Topico.CAPACIDADE: "Quantas pessoas?",
    Topico.QUARTOS: "Quantos quartos?",
    Topico.VAGAS: "Tem vaga?",
    Topico.PET: "Aceita pet?",
    Topico.PISCINA: "Tem piscina?",
    Topico.WIFI: "Tem Wi-Fi?",
    Topico.AR: "Tem ar-condicionado?",
    Topico.CHURRASQUEIRA: "Tem churrasqueira?",
    Topico.FESTA: "Pode festa?",
    Topico.PRAIA: "Distância da praia?",
    Topico.MOBILIADO: "É mobiliado?",
}


def _plural(n: int, um: str, varios: str) -> str:
    return f"{n} {um if n == 1 else varios}"


def _sim_nao(valor: bool | None, sim: str, nao: str) -> str | None:
    if valor is None:
        return None
    return sim if valor else nao


def _capacidade(p: PropertyData) -> str | None:
    if p.max_guests is None:
        return None
    return f"Acomoda até {_plural(p.max_guests, 'pessoa', 'pessoas')}."


def _quartos(p: PropertyData) -> str | None:
    campos = (
        (p.bedrooms, "quarto", "quartos"),
        (p.suites, "suíte", "suítes"),
        (p.bathrooms, "banheiro", "banheiros"),
    )
    partes = [_plural(n, um, varios) for n, um, varios in campos if n is not None]
    return f"{', '.join(partes)}." if partes else None


def _vagas(p: PropertyData) -> str | None:
    if p.parking_spots is None:
        return None
    if p.parking_spots == 0:
        return "Não tem vaga de garagem."
    return f"{_plural(p.parking_spots, 'vaga', 'vagas')} de garagem."


def _praia(p: PropertyData) -> str | None:
    return None if p.beach_distance_m is None else f"Cerca de {p.beach_distance_m} m da praia."


RESPOSTAS: Final[dict[Topico, Callable[[PropertyData], str | None]]] = {
    Topico.CAPACIDADE: _capacidade,
    Topico.QUARTOS: _quartos,
    Topico.VAGAS: _vagas,
    Topico.PET: lambda p: _sim_nao(p.accepts_pets, "Aceita pet.", "Não aceita pet."),
    Topico.PISCINA: lambda p: _sim_nao(p.has_pool, "Tem piscina.", "Não tem piscina."),
    Topico.WIFI: lambda p: _sim_nao(p.has_wifi, "Tem Wi-Fi.", "Não tem Wi-Fi."),
    Topico.AR: lambda p: _sim_nao(
        p.ac_in_bedrooms, "Tem ar-condicionado nos quartos.", "Não tem ar-condicionado nos quartos."
    ),
    Topico.CHURRASQUEIRA: lambda p: _sim_nao(
        p.has_barbecue, "Tem churrasqueira.", "Não tem churrasqueira."
    ),
    Topico.FESTA: lambda p: _sim_nao(
        p.allows_parties, "Festas são permitidas.", "Não permite festas."
    ),
    Topico.PRAIA: _praia,
    Topico.MOBILIADO: lambda p: _sim_nao(p.furnished, "É mobiliado.", "Não é mobiliado."),
}
FONTE: Final = "Dado da ficha aprovada pela imobiliária."


def parse(raw: str | None) -> Topico | None:
    try:
        return Topico((raw or "").strip().lower())
    except ValueError:
        return None


def resposta(prop: PropertyData, topico: Topico) -> str | None:
    """Frase determinística do cadastro; `None` se o campo está vazio (chip inexistente)."""
    return RESPOSTAS[topico](prop)


def chips(prop: PropertyData) -> tuple[Chip, ...]:
    """Só os tópicos com dado no cadastro, na ordem fixa da lista."""
    return tuple(Chip(t, ROTULOS[t]) for t in Topico if resposta(prop, t) is not None)
