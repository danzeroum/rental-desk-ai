"""Gestão de imobiliárias pelo operador (D084): regras puras, sem I/O.

- Suspender exige motivo (vai para a trilha imutável, já sem dado pessoal) e guarda a situação
  de antes, para a reativação.
- Reativar: quem estava atendendo volta a atender; quem não concluiu a implantação volta em modo
  sombra, se já pode (dados aprovados e número), senão volta para a implantação (o modo sombra
  sem dados ou sem número não responde nada: mesma regra de `lifecycle.check_transition`).
- Nome e modalidades: os mesmos limites do cadastro.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Final

from app.core.masking import mask_pii
from app.domain.lifecycle import ACTIVE, ONBOARDING, SHADOW, SUSPENDED
from app.domain.modality import ORDER, normalize

MIN_REASON: Final = 5
MAX_REASON: Final = 300
MAX_NAME: Final = 120
EMAIL: Final = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class AdminError(ValueError):
    """Mensagem para o painel do operador."""


def clean_reason(raw: str) -> str:
    """Motivo obrigatório da suspensão/reativação, sem dado pessoal (vai para a trilha)."""
    text = " ".join(raw.split())
    if len(text) < MIN_REASON:
        raise AdminError("escreva o motivo (pelo menos 5 letras); ele fica registrado na trilha")
    return mask_pii(text[:MAX_REASON])


def clean_name(raw: str) -> str:
    name = " ".join(raw.split())
    if not name or len(name) > MAX_NAME:
        raise AdminError("o nome precisa ter de 1 a 120 caracteres")
    return name


def clean_email(raw: str) -> str:
    email = raw.strip().lower()
    if not EMAIL.match(email):
        raise AdminError(f"e-mail inválido: {raw.strip() or '(vazio)'}")
    return email


def clean_modalities(chosen: Iterable[str]) -> list[str]:
    values = list(chosen)
    if not values or any(v not in {m.value for m in ORDER} for v in values):
        raise AdminError("marque ao menos uma modalidade (temporada, locação anual ou venda)")
    return [m.value for m in normalize(values)]


def can_suspend(status: str) -> None:
    if status == SUSPENDED:
        raise AdminError("a imobiliária já está suspensa")


def reactivation_target(before: str | None, *, ready_for_shadow: bool) -> str:
    """Situação ao reativar (decisão do produto, 09/12/2026)."""
    if before == ACTIVE:
        return ACTIVE
    return SHADOW if ready_for_shadow else ONBOARDING
