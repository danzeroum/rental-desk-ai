"""Gestão de imobiliárias pelo operador (D084): regras puras, sem I/O.

- Suspender exige motivo (vai para a trilha imutável, já sem dado pessoal) e guarda a situação
  de antes, para a reativação.
- Reativar: quem estava atendendo volta a atender; quem não concluiu a implantação volta em modo
  sombra, se já pode (dados aprovados e número), senão volta para a implantação (o modo sombra
  sem dados ou sem número não responde nada: mesma regra de `lifecycle.check_transition`).
- Arquivar (D097): só a imobiliária suspensa; desarquivar devolve a ela a suspensão (a reativação
  segue o caminho de sempre). Mesmo isolamento da suspensa, e a trilha continua inteira.
- Nome e modalidades: os mesmos limites do cadastro.
- Número do WhatsApp (piloto): o operador vincula o chip de teste ou troca de número; os IDs da
  Meta são só dígitos e o telefone exibido vai em E.164 (`clean_number`).
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Final

from app.core.masking import mask_pii
from app.domain.lifecycle import ACTIVE, ARCHIVED, ONBOARDING, SHADOW, SUSPENDED
from app.domain.modality import ORDER, normalize
from app.domain.phones import InvalidPhoneError, to_e164

MIN_REASON: Final = 5
MAX_REASON: Final = 300
MAX_NAME: Final = 120
EMAIL: Final = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
META_ID: Final = re.compile(r"^\d{5,32}$")
"""`phone_number_id` e `waba_id` da Meta: só dígitos (aceita espaços colados no formulário)."""
MAX_TOKEN: Final = 4096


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


@dataclass(frozen=True)
class NumberForm:
    """Credencial do número, já conferida. O token nunca aparece em `repr` nem na trilha."""

    phone_number_id: str
    display_phone: str
    waba_id: str | None
    test_number: bool
    access_token: str = field(repr=False)


def _meta_id(raw: str, label: str) -> str:
    value = "".join(raw.split())
    if not META_ID.match(value):
        raise AdminError(f"{label}: só números, como aparece no gerenciador da Meta")
    return value


def clean_number(
    *, phone_number_id: str, display_phone: str, waba_id: str, access_token: str, test: bool
) -> NumberForm:
    """Dados do formulário "Vincular número" (chip de teste ou número oficial)."""
    pnid = _meta_id(phone_number_id, "ID do número (phone_number_id)")
    waba = _meta_id(waba_id, "ID da conta (WABA)") if waba_id.strip() else None
    try:
        display = to_e164(display_phone)
    except InvalidPhoneError as exc:
        raise AdminError(f"telefone do número: {exc}") from None
    token = access_token.strip()
    if not token or len(token) > MAX_TOKEN or any(ch.isspace() for ch in token):
        raise AdminError("cole o token de acesso do parceiro (uma linha, sem espaços)")
    return NumberForm(pnid, display, waba, test, token)


def can_suspend(status: str) -> None:
    if status == SUSPENDED:
        raise AdminError("a imobiliária já está suspensa")
    if status == ARCHIVED:
        raise AdminError("a imobiliária está arquivada; desarquive antes de reativá-la")


def can_archive(status: str) -> None:
    """D097: só se arquiva quem já está suspensa (o assistente já parou; nada muda de repente)."""
    if status == ARCHIVED:
        raise AdminError("a imobiliária já está arquivada")
    if status != SUSPENDED:
        raise AdminError("suspenda a imobiliária antes de arquivá-la")


def can_unarchive(status: str) -> None:
    if status != ARCHIVED:
        raise AdminError("a imobiliária não está arquivada")


def reactivation_target(before: str | None, *, ready_for_shadow: bool) -> str:
    """Situação ao reativar (decisão do produto, 09/12/2026)."""
    if before == ACTIVE:
        return ACTIVE
    return SHADOW if ready_for_shadow else ONBOARDING
