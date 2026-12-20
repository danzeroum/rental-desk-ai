"""Catálogo Comercial (D128): schema estrito do `catalogo_comercial.toml`. Puro, sem I/O.

O arquivo é lido por quem tem I/O (`app/workers/comercial.py`, testes) e entregue aqui como
texto. Qualquer campo desconhecido, ID fora do formato `Cnn`, regex inválida ou modo de preço
sem os campos que ele exige derruba a carga: o catálogo errado nunca chega ao cliente.
"""

from __future__ import annotations

import re
import tomllib
from enum import StrEnum
from pathlib import Path
from typing import Final, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

CATALOGO_PATH: Final = Path(__file__).with_name("catalogo_comercial.toml")
_CAP_ID: Final = r"^C\d{2}$"
TERMOS_OBRIGATORIOS: Final = frozenset(
    {
        "garantia 100%",
        "blindagem",
        "imune",
        "zero risco",
        "à prova de falhas",
        "parceiro oficial da meta",
    }
)
"""Os termos que o ciclo P-10B exige na trava de saída (`DMN-C03`); o catálogo pode ter mais."""


class Estrito(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class PoliticaPreco(StrEnum):
    QUALIFICAR_PRIMEIRO = "qualificar_primeiro"
    TABELA_ABERTA = "tabela_aberta"


class Plano(Estrito):
    nome: str = Field(min_length=1, max_length=40)
    valor_mensal: int = Field(gt=0)
    """Centavos."""
    resumo: str = Field(min_length=1, max_length=200)


class Preco(Estrito):
    politica: PoliticaPreco = PoliticaPreco.QUALIFICAR_PRIMEIRO
    valor_entrada_mensal: int | None = Field(default=None, gt=0)
    """Centavos. Ausente → a pergunta de preço vira passagem ao responsável."""
    condicao_fundador_ativa: bool = False
    condicao_fundador_texto: str = Field(default="", max_length=160)
    planos_tabela: tuple[Plano, ...] = ()

    @model_validator(mode="after")
    def _coerente(self) -> Self:
        if self.politica is PoliticaPreco.TABELA_ABERTA and not self.planos_tabela:
            raise ValueError("tabela_aberta exige ao menos um item em planos_tabela")
        if self.condicao_fundador_ativa and not self.condicao_fundador_texto.strip():
            raise ValueError("condicao_fundador_ativa exige condicao_fundador_texto")
        return self


class Triagem(Estrito):
    pequena_ate: int = Field(gt=0)
    media_ate: int = Field(gt=0)

    @model_validator(mode="after")
    def _ordem(self) -> Self:
        if self.media_ate <= self.pequena_ate:
            raise ValueError("media_ate precisa ser maior que pequena_ate")
        return self


class ComCapacidades(Estrito):
    capacidade_ids: tuple[str, ...] = ()

    @field_validator("capacidade_ids")
    @classmethod
    def _ids(cls, ids: tuple[str, ...]) -> tuple[str, ...]:
        for cap in ids:
            if not re.match(_CAP_ID, cap):
                raise ValueError(f"capacidade_id fora do formato Cnn: {cap!r}")
        return ids


class Capacidade(ComCapacidades):
    chave: str = Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")
    resumo: str = Field(min_length=1, max_length=400)
    evidencia: str | None = None

    @field_validator("capacidade_ids")
    @classmethod
    def _nao_vazio(cls, ids: tuple[str, ...]) -> tuple[str, ...]:
        if not ids:
            raise ValueError("capacidade ativa precisa citar ao menos um ID de CAPACIDADES.md")
        return ids


class ComGatilhos(ComCapacidades):
    chave: str = Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")
    gatilhos: tuple[str, ...] = Field(min_length=1)
    """Regex sobre o texto dobrado (D126: minúsculas, sem acento, sem invisíveis)."""
    resposta: str = Field(min_length=1, max_length=600)
    evidencia: str | None = None

    @field_validator("gatilhos")
    @classmethod
    def _regex(cls, gatilhos: tuple[str, ...]) -> tuple[str, ...]:
        for gatilho in gatilhos:
            try:
                re.compile(gatilho)
            except re.error as exc:
                raise ValueError(f"gatilho inválido {gatilho!r}: {exc}") from exc
        return gatilhos

    def casa(self, dobrado: str) -> bool:
        return any(re.search(g, dobrado) for g in self.gatilhos)


class NaoFazemos(ComGatilhos):
    pass


class Faq(ComGatilhos):
    pede_test_drive: bool = False

    @field_validator("capacidade_ids")
    @classmethod
    def _nao_vazio(cls, ids: tuple[str, ...]) -> tuple[str, ...]:
        if not ids:
            raise ValueError("resposta de FAQ precisa citar ao menos um ID de CAPACIDADES.md")
        return ids


class FonteAuditada(Estrito):
    chave: str = Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")
    percentual: int = Field(ge=0, le=100)
    frase: str = Field(min_length=1, max_length=200)
    url_auditoria_interna: str = Field(pattern=r"^https://\S+$")
    """Só para auditoria interna: nunca sai numa resposta (`DMN-C05`)."""

    @model_validator(mode="after")
    def _frase_com_percentual(self) -> Self:
        if f"{self.percentual}%" not in self.frase:
            raise ValueError("a frase da fonte precisa trazer o próprio percentual")
        return self


class FontesContexto(Estrito):
    abertura: str = Field(min_length=1, max_length=200)


class Termos(Estrito):
    termos_proibidos_saida: tuple[str, ...] = Field(min_length=1)

    @field_validator("termos_proibidos_saida")
    @classmethod
    def _obrigatorios(cls, termos: tuple[str, ...]) -> tuple[str, ...]:
        faltam = TERMOS_OBRIGATORIOS - {t.casefold() for t in termos}
        if faltam:
            raise ValueError(f"termos obrigatórios ausentes: {sorted(faltam)}")
        return termos


class Catalogo(Estrito):
    versao: str = Field(pattern=r"^[0-9A-Za-z._-]{1,32}$")
    politica_preco: Preco
    triagem: Triagem
    capacidades_ativas: tuple[Capacidade, ...] = Field(min_length=1)
    nao_fazemos: tuple[NaoFazemos, ...] = Field(min_length=1)
    faq_sincronizado: tuple[Faq, ...] = Field(min_length=1)
    fontes_auditadas: tuple[FonteAuditada, ...] = ()
    fontes_contexto: FontesContexto
    termos: Termos

    def ids_citados(self) -> frozenset[str]:
        grupos: list[ComCapacidades] = [
            *self.capacidades_ativas,
            *self.nao_fazemos,
            *self.faq_sincronizado,
        ]
        return frozenset(cap for g in grupos for cap in g.capacidade_ids)

    def textos(self) -> tuple[str, ...]:
        """Todo texto que pode chegar ao interessado (para a conferência de termos)."""
        preco = self.politica_preco
        return (
            *(c.resumo for c in self.capacidades_ativas),
            *(n.resposta for n in self.nao_fazemos),
            *(f.resposta for f in self.faq_sincronizado),
            *(f.frase for f in self.fontes_auditadas),
            self.fontes_contexto.abertura,
            preco.condicao_fundador_texto,
            *(f"{p.nome} {p.resumo}" for p in preco.planos_tabela),
        )

    @property
    def percentuais_auditados(self) -> frozenset[int]:
        return frozenset(f.percentual for f in self.fontes_auditadas)

    @property
    def urls_internas(self) -> frozenset[str]:
        return frozenset(f.url_auditoria_interna for f in self.fontes_auditadas)


def parse_catalogo(texto: str) -> Catalogo:
    """TOML → `Catalogo` validado. Erro de sintaxe ou de schema: `ValueError`."""
    try:
        dados = tomllib.loads(texto)
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"catálogo comercial com TOML inválido: {exc}") from exc
    return Catalogo.model_validate(dados)
