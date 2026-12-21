"""Curadoria transparente de parceiros locais na Tela-Ponte `unidade_quarto` (D135). Puro.

Sem ranking opaco e sem leilão: cada vínculo tem só **3 travas booleanas**.

1. `active` — o gestor liga ou desliga o vínculo no painel.
2. `freshness_ok` — DMN-07 (≤ 24 h); falso → selo "Sob consulta humana" e nada de cotação.
3. `sla_auto_paused` — `missed_handoffs_streak >= sla_miss_threshold` (padrão 3): o cartão sai
   da tela para proteger a reputação da hospedagem. `partner_claimed` zera a sequência.

Ordem determinística: agenda conferida primeiro, depois a `ordem` do gestor e o nome. No máximo
3 cartões. Valores voltados ao cliente em centavos (int); o texto do parceiro passa pela DMN-08
(fail-closed contra injeção) antes de ser gravado.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum
from typing import Final
from urllib.parse import quote

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.domain import atribuicao
from app.domain import dmn07_frescor as dmn07
from app.domain import dmn08_seguranca as dmn08

MAX_CARTOES: Final = 3
SLA_PADRAO: Final = 3
SLA_MAXIMO: Final = 20
MAX_PARCEIROS: Final = 30
ORIGEM_ROTULO: Final = "rental-desk:origem-qr:v1"
_SIG_HEX: Final = 16
PARTES_ORIGEM: Final = 3
_HEX: Final = re.compile(r"[0-9a-f]{1,16}")
_TELEFONE: Final = re.compile(r"^\d{10,13}$")


class Tag(StrEnum):
    FAMILIA = "familia"
    NATUREZA = "natureza"
    LEVE_ACESSIVEL = "leve_acessivel"


class ModoPassagem(StrEnum):
    """Para onde o hóspede vai ao tocar no cartão (D136). Nos dois, quem escreve primeiro é o
    hóspede: a janela de 24 h da Meta é aberta por ele e nada é disparado a frio."""

    WHATSAPP_EXTERNO = "whatsapp_externo"
    """WhatsApp do próprio parceiro (`wa.me`), como na D135."""
    PAINEL_TAKEOVER = "painel_takeover"
    """Linha do `assistente-certo-turismo`, onde o parceiro assume pelo painel de lá."""


MODO_ROTULO: Final = {
    ModoPassagem.WHATSAPP_EXTERNO: "WhatsApp do próprio parceiro",
    ModoPassagem.PAINEL_TAKEOVER: "Linha do turismo (parceiro assume pelo painel)",
}


TAG_ROTULO: Final = {
    Tag.FAMILIA: "Família",
    Tag.NATUREZA: "Natureza",
    Tag.LEVE_ACESSIVEL: "Leve e acessível",
}


class CuradoriaError(ValueError):
    """Erro de validação do vínculo com código fechado para a mensagem do painel."""

    def __init__(self, codigo: str) -> None:
        super().__init__(codigo)
        self.codigo = codigo


class DadosParceiro(BaseModel):
    """O que o gestor grava no painel. Texto livre passa pela DMN-08 antes de persistir."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    nome: str = Field(min_length=2, max_length=80)
    descricao: str = Field(default="", max_length=200)
    condicao: str = Field(default="", max_length=120)
    tags: tuple[Tag, ...] = ()
    faixa_min_cents: int = Field(ge=0, le=10_000_000)
    faixa_max_cents: int = Field(ge=0, le=10_000_000)
    whatsapp: str
    ordem: int = Field(default=0, ge=0, le=99)
    sla_miss_threshold: int = Field(default=SLA_PADRAO, ge=1, le=SLA_MAXIMO)
    handoff_mode: ModoPassagem = ModoPassagem.WHATSAPP_EXTERNO

    @field_validator("whatsapp")
    @classmethod
    def _telefone(cls, valor: str) -> str:
        digitos = re.sub(r"\D", "", valor)
        if not _TELEFONE.fullmatch(digitos):
            raise ValueError("whatsapp_invalido")
        return digitos

    @field_validator("tags")
    @classmethod
    def _tags_unicas(cls, valor: tuple[Tag, ...]) -> tuple[Tag, ...]:
        return tuple(sorted(set(valor)))

    @model_validator(mode="after")
    def _coerente(self) -> DadosParceiro:
        if self.faixa_max_cents < self.faixa_min_cents:
            raise ValueError("faixa_invertida")
        for texto in (self.nome, self.descricao, self.condicao):
            saida = dmn08.avaliar(dmn08.EntradaSeguranca(texto=texto, origem=dmn08.Origem.PAINEL))
            if saida.injecao_detectada or saida.rota is dmn08.Rota.BLOQUEIO:
                raise ValueError("texto_bloqueado")
        return self


@dataclass(frozen=True)
class Vinculo:
    id: uuid.UUID
    nome: str
    descricao: str
    condicao: str
    tags: tuple[Tag, ...]
    faixa_min_cents: int
    faixa_max_cents: int
    whatsapp: str
    active: bool
    freshness_ok: bool
    last_freshness_at: datetime | None
    sla_auto_paused: bool
    missed_handoffs_streak: int = 0
    sla_miss_threshold: int = SLA_PADRAO
    ordem: int = 0
    numero: int = 0
    handoff_mode: ModoPassagem = ModoPassagem.WHATSAPP_EXTERNO


@dataclass(frozen=True)
class Cartao:
    vinculo: Vinculo
    frescor: dmn07.SaidaFrescor

    @property
    def selo(self) -> str:
        return dmn07.SELO_ROTULO[self.frescor.selo]


def parse_tag(raw: str | None) -> Tag | None:
    try:
        return Tag((raw or "").strip().lower())
    except ValueError:
        return None


def visivel(v: Vinculo) -> bool:
    """Travas 1 e 3 tiram o cartão da tela; a trava 2 só troca o selo e bloqueia a cotação."""
    return v.active and not v.sla_auto_paused


def cartoes(vinculos: Iterable[Vinculo], agora: datetime, tag: Tag | None = None) -> list[Cartao]:
    """Até 3 cartões, ordem determinística. O frescor é recalculado agora pela DMN-07: a coluna
    `freshness_ok` gravada nunca libera cotação sozinha se a última conferência venceu."""
    escolhidos: list[Cartao] = []
    for v in vinculos:
        if not visivel(v) or (tag is not None and tag not in v.tags):
            continue
        saida = dmn07.avaliar(
            dmn07.EntradaFrescor(last_freshness_at=v.last_freshness_at, agora=agora)
        )
        if not v.freshness_ok and saida.freshness_ok:
            saida = dmn07.avaliar(dmn07.EntradaFrescor(last_freshness_at=None, agora=agora))
        escolhidos.append(Cartao(v, saida))
    escolhidos.sort(key=lambda c: (not c.frescor.freshness_ok, c.vinculo.ordem, c.vinculo.nome))
    return escolhidos[:MAX_CARTOES]


def _sla(v: Vinculo, tipo: atribuicao.TipoEvento) -> Vinculo:
    estado = atribuicao.sla_apos(
        tipo, atribuicao.EstadoSla(v.missed_handoffs_streak, v.sla_auto_paused),
        v.sla_miss_threshold,
    )  # fmt: skip
    return replace(v, missed_handoffs_streak=estado.streak, sla_auto_paused=estado.pausado)


def handoff_perdido(v: Vinculo) -> Vinculo:
    """`handoff_missed`: +1 na sequência; no limite, pausa automática (trava 3)."""
    return _sla(v, atribuicao.TipoEvento.HANDOFF_MISSED)


def handoff_assumido(v: Vinculo) -> Vinculo:
    """`partner_claimed`: zera a sequência de falhas. Despausar é decisão do gestor."""
    return _sla(v, atribuicao.TipoEvento.PARTNER_CLAIMED)


def faixa_texto(v: Vinculo) -> str:
    if v.faixa_min_cents == v.faixa_max_cents:
        return f"R$ {_reais(v.faixa_min_cents)}"
    return f"R$ {_reais(v.faixa_min_cents)} a R$ {_reais(v.faixa_max_cents)}"


def _reais(cents: int) -> str:
    inteiro, centavos = divmod(cents, 100)
    milhar = f"{inteiro:,}".replace(",", ".")
    return f"{milhar},{centavos:02d}"


# --- Contexto assinado de origem (sem PII) ------------------------------------------------


def chave_origem(secret_key: str) -> bytes:
    """Chave derivada do `SECRET_KEY` com rótulo próprio: nenhum segredo novo no ambiente."""
    return hmac.new(secret_key.encode(), ORIGEM_ROTULO.encode(), hashlib.sha256).digest()


def placement_id(unidade_id: uuid.UUID) -> str:
    """Identificador público curto da unidade: não é o token do QR e não é enumerável."""
    return unidade_id.hex[:12]


def _assinatura(chave: bytes, placement: str, vinculo: str) -> str:
    corpo = f"{placement}.{vinculo}".encode()
    return hmac.new(chave, corpo, hashlib.sha256).hexdigest()[:_SIG_HEX]


def assinar_origem(chave: bytes, unidade_id: uuid.UUID, vinculo_id: uuid.UUID) -> str:
    placement, vinculo = placement_id(unidade_id), vinculo_id.hex[:8]
    return f"{placement}.{vinculo}.{_assinatura(chave, placement, vinculo)}"


def verificar_origem(chave: bytes, token: str) -> tuple[str, str] | None:
    """`(placement_id, prefixo do vínculo)` se a assinatura confere; senão `None`."""
    partes = token.strip().split(".")
    if len(partes) != PARTES_ORIGEM or not all(_HEX.fullmatch(p) for p in partes):
        return None
    placement, vinculo, assinatura = partes
    esperado = _assinatura(chave, placement, vinculo)
    return (placement, vinculo) if hmac.compare_digest(esperado, assinatura) else None


def mensagem_whatsapp(nome_hospedagem: str, token: str, ficha_url: str = "") -> str:
    """Resumo travado da passagem (D136): texto fixo, sem dado do hóspede. A ficha tem só o que
    o parceiro precisa para atender (sem endereço exato, porta, Wi-Fi ou token do QR)."""
    texto = f"Olá! Vim pelo QR da hospedagem {nome_hospedagem} e quero consultar."
    if ficha_url:
        texto += f" Ficha: {ficha_url}"
    return f"{texto} Origem: {token}"


def numero_livre(usados: Iterable[int]) -> int | None:
    """Menor número de 1 a 99 ainda não usado na hospedagem (o número não muda ao editar)."""
    ocupados = set(usados)
    return next((n for n in range(1, 100) if n not in ocupados), None)


def destino_whatsapp(v: Vinculo, linha_turismo: str) -> str:
    """Número que recebe o hóspede: a linha do turismo no `painel_takeover` (se configurada),
    senão o WhatsApp do próprio parceiro."""
    if v.handoff_mode is ModoPassagem.PAINEL_TAKEOVER and linha_turismo:
        return linha_turismo
    return v.whatsapp


def link_whatsapp(digitos: str, mensagem: str) -> str:
    return f"https://wa.me/{digitos}?text={quote(mensagem)}"


def ordem_estavel(vinculos: Sequence[Vinculo]) -> list[Vinculo]:
    return sorted(vinculos, key=lambda v: (v.ordem, v.nome))
