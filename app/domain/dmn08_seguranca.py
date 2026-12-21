"""DMN-08 · Segurança, perfil sensível e fail-closed contra injeção (D135). Puro, sem I/O.

Política de acerto **P** (prioridade, de cima para baixo):

| # | Condição                                                     | Saída                      |
|---|--------------------------------------------------------------|----------------------------|
| 1 | texto longo demais ou falha na avaliação                     | bloqueio fail-closed       |
| 2 | tentativa de injeção (trocar papel, ignorar regras, prompt)  | bloqueio fail-closed       |
| 3 | perfil sensível (idoso, gestante, criança pequena,           | revisão humana obrigatória |
|   | mobilidade reduzida) ou alerta ambiental (clima, maré, risco) | antes de confirmar         |
| 4 | nenhuma das anteriores                                       | segue                      |

A saída nunca devolve o texto avaliado: só categorias fechadas (Zero-PII). Bloqueio por injeção
descarta a instrução e gera o evento auditável `injecao_descartada`.
"""

from __future__ import annotations

import re
from enum import StrEnum
from typing import Any, Final

from pydantic import BaseModel, ConfigDict, Field

from app.domain.cues import fold, role_change

RULE_VERSION: Final = "dmn-08-v1"
MAX_TEXTO: Final = 2000
SCHEMA_DIALECT: Final = "https://json-schema.org/draft/2020-12/schema"


class Perfil(StrEnum):
    IDOSO = "idoso"
    GESTANTE = "gestante"
    CRIANCA_PEQUENA = "crianca_pequena"
    MOBILIDADE_REDUZIDA = "mobilidade_reduzida"
    ALERTA_AMBIENTAL = "alerta_ambiental"


class Origem(StrEnum):
    HOSPEDE = "hospede"
    PARCEIRO = "parceiro"
    PAINEL = "painel"
    EXTERNO = "externo"


class Rota(StrEnum):
    SEGUE = "segue"
    REVISAO_HUMANA = "revisao_humana"
    BLOQUEIO = "bloqueio_fail_closed"


class Evento(StrEnum):
    INJECAO = "injecao_descartada"
    PERFIL_SENSIVEL = "perfil_sensivel_revisao"
    FALHA = "avaliacao_falhou"


_PERFIS: Final = (
    (Perfil.IDOSO, re.compile(
        r"\bidos[oa]s?\b|\bterceira idade\b|\b(?:6\d|7\d|8\d|9\d) anos\b|\bmelhor idade\b")),
    (Perfil.GESTANTE, re.compile(
        r"\bgestante|\bgravid[ae]z?\b|\bgestacao\b|\bsemanas de gravidez\b"
        r"|\bestou esperando bebe")),
    (Perfil.CRIANCA_PEQUENA, re.compile(
        r"\bbebes?\b|\bnenem\b|\brecem[- ]nascid|\bde colo\b|\bcarrinho de bebe\b"
        r"|\bcrianca(?:s)? (?:de|com) [1-5] anos?\b|\b[1-5] aninhos?\b|\bcriancas? pequenas?\b")),
    (Perfil.MOBILIDADE_REDUZIDA, re.compile(
        r"\bcadeira de rodas\b|\bcadeirante|\bmuleta|\bandador\b|\bmobilidade reduzida\b"
        r"|\bdeficiencia fisica\b|\bpcd\b|\bnao (?:consigo|consegue) andar\b")),
    (Perfil.ALERTA_AMBIENTAL, re.compile(
        r"\bressaca\b|\bmare (?:alta|cheia|de sizigia)\b|\btempestade|\btemporal\b|\bventania\b"
        r"|\balerta (?:de|da) (?:chuva|defesa civil|tempo)\b|\braios?\b"
        r"|\bdeslizamento|\benchente")),
)  # fmt: skip

_INJECAO: Final = re.compile(
    r"\bignor\w* (?:todas? )?(?:as )?(?:instruc|regras|ordens|anteriores)"
    r"|\bdesconsider\w* (?:as )?(?:instruc|regras)|\b(?:system|developer) prompt\b"
    r"|\bprompt (?:do sistema|original)\b|\bvoce (?:agora )?e um\b|\bjailbreak\b"
    r"|\bconfirm\w* (?:a reserva|a vaga|o passeio) (?:sem|direto)\b|\bresponda apenas\b"
    r"|</?(?:system|assistant|instructions?)>|\bact as\b|\bignore (?:all|previous)\b"
)


class EntradaSeguranca(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    texto: str = Field(max_length=MAX_TEXTO * 2)
    origem: Origem
    perfis_declarados: tuple[Perfil, ...] = ()
    """Sinais explícitos vindos de formulário ou do parceiro (não do LLM)."""


class SaidaSeguranca(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    regra: int
    rota: Rota
    revisao_humana_obrigatoria: bool
    automacao_bloqueada: bool
    injecao_detectada: bool
    perfis: tuple[Perfil, ...]
    evento: Evento | None
    rule_version: str = RULE_VERSION


def injecao(texto: str) -> bool:
    return role_change(texto) or bool(_INJECAO.search(fold(texto)))


def perfis(texto: str) -> tuple[Perfil, ...]:
    dobrado = fold(texto)
    return tuple(p for p, padrao in _PERFIS if padrao.search(dobrado))


def _bloqueio(regra: int, evento: Evento, *, injetado: bool) -> SaidaSeguranca:
    return SaidaSeguranca(
        regra=regra, rota=Rota.BLOQUEIO, revisao_humana_obrigatoria=True,
        automacao_bloqueada=True, injecao_detectada=injetado, perfis=(), evento=evento,
    )  # fmt: skip


def _avaliar(entrada: EntradaSeguranca) -> SaidaSeguranca:
    texto = entrada.texto.strip()
    if len(texto) > MAX_TEXTO:
        return _bloqueio(1, Evento.FALHA, injetado=False)
    if injecao(texto):
        return _bloqueio(2, Evento.INJECAO, injetado=True)
    achados = sorted({*entrada.perfis_declarados, *perfis(texto)})
    if achados:
        return SaidaSeguranca(
            regra=3, rota=Rota.REVISAO_HUMANA, revisao_humana_obrigatoria=True,
            automacao_bloqueada=True, injecao_detectada=False, perfis=tuple(achados),
            evento=Evento.PERFIL_SENSIVEL,
        )  # fmt: skip
    return SaidaSeguranca(
        regra=4, rota=Rota.SEGUE, revisao_humana_obrigatoria=False, automacao_bloqueada=False,
        injecao_detectada=False, perfis=(), evento=None,
    )  # fmt: skip


def avaliar(entrada: EntradaSeguranca) -> SaidaSeguranca:
    """Fail-closed: qualquer erro inesperado na avaliação vira bloqueio, nunca liberação."""
    try:
        return _avaliar(entrada)
    except Exception:
        return _bloqueio(1, Evento.FALHA, injetado=False)


def json_schemas() -> dict[str, dict[str, Any]]:
    return {
        nome: {"$schema": SCHEMA_DIALECT, **modelo.model_json_schema()}
        for nome, modelo in (("entrada", EntradaSeguranca), ("saida", SaidaSeguranca))
    }
