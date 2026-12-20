"""Catálogo Comercial (D130): schema estrito do `catalogo_comercial.yaml`. Puro, sem I/O.

O arquivo é lido por quem tem I/O (`app/workers/comercial.py`, testes) e entregue aqui como
texto (YAML com `safe_load`). Qualquer campo desconhecido, ID fora do formato `Cnn`, maturidade
ausente, regex inválida ou modo de preço sem os campos que ele exige derruba a carga: o catálogo
errado nunca chega ao cliente.
"""

from __future__ import annotations

import re
from enum import StrEnum
from pathlib import Path
from typing import Any, Final, Literal, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

CATALOGO_PATH: Final = Path(__file__).with_name("catalogo_comercial.yaml")
_CAP_ID: Final = r"^C\d{2}$"
TERMOS_OBRIGATORIOS: Final = frozenset(
    {
        "garantia 100%",
        "blindagem",
        "imune",
        "zero risco",
        "à prova de falhas",
        "parceiro oficial da meta",
        "1,3%",
        "69s",
        "entrega grátis garantida",
    }
)
"""Os termos que o ciclo P-10B exige na trava de saída (`DMN-C03`); o catálogo pode ter mais."""


class Estrito(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Maturidade(StrEnum):
    """O quanto a capacidade já existe para o cliente (D130). O assistente nunca vende `futuro`
    nem `em_habilitacao` como pronto: o motor acrescenta a ressalva fixa de cada uma."""

    ATIVO_AGORA = "ativo_agora"
    EM_HABILITACAO = "em_habilitacao"
    FUTURO = "futuro"


class Tier(StrEnum):
    BASICO = "basico"
    CARRO_CHEFE = "carro_chefe"
    ESCALA = "escala"


class PoliticaPreco(StrEnum):
    QUALIFICAR_PRIMEIRO = "qualificar_primeiro"
    TABELA_ABERTA = "tabela_aberta"


class Plano(Estrito):
    tier: Tier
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
        tiers = [p.tier for p in self.planos_tabela]
        if len(tiers) != len(set(tiers)):
            raise ValueError("planos_tabela com plano repetido")
        return self

    def plano(self, tier: Tier) -> Plano | None:
        return next((p for p in self.planos_tabela if p.tier is tier), None)


class Triagem(Estrito):
    pequena_ate: int = Field(gt=0)
    media_ate: int = Field(gt=0)

    @model_validator(mode="after")
    def _ordem(self) -> Self:
        if self.media_ate <= self.pequena_ate:
            raise ValueError("media_ate precisa ser maior que pequena_ate")
        return self


class ComCapacidades(Estrito):
    maturidade: Maturidade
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
    segue_politica_preco: bool = False
    """Responde e emenda a política de preço (valor configurado ou passagem ao responsável).
    Vence o tema de preço quando os dois casam ("a mensalidade é fixa?")."""

    @field_validator("capacidade_ids")
    @classmethod
    def _nao_vazio(cls, ids: tuple[str, ...]) -> tuple[str, ...]:
        if not ids:
            raise ValueError("resposta de FAQ precisa citar ao menos um ID de CAPACIDADES.md")
        return ids


class PlanoKit(Estrito):
    tier: Tier
    nome: str = Field(min_length=1, max_length=40)
    adesivos_uv: int = Field(ge=0, le=500)


class KitFisicoPolitica(ComCapacidades):
    """Cota do Kit Físico por plano (D131). Liberada só depois do pagamento e da ativação do
    plano; nunca no test-drive. Frete e prazo dos Correios dependem do CEP e da modalidade."""

    liberacao: Literal["pos_pagamento"]
    planos: tuple[PlanoKit, ...] = Field(min_length=1)
    lotes_avulsos: tuple[int, ...] = ()
    frete: Literal["a_calcular_por_cep"]
    aviso_frete: str = Field(min_length=1, max_length=200)

    @field_validator("capacidade_ids")
    @classmethod
    def _nao_vazio(cls, ids: tuple[str, ...]) -> tuple[str, ...]:
        if not ids:
            raise ValueError("kit_fisico_politica precisa citar ao menos um ID de CAPACIDADES.md")
        return ids

    @model_validator(mode="after")
    def _coerente(self) -> Self:
        tiers = [p.tier for p in self.planos]
        if len(tiers) != len(set(tiers)):
            raise ValueError("kit_fisico_politica com plano repetido")
        if any(n <= 0 for n in self.lotes_avulsos):
            raise ValueError("lote avulso precisa ser maior que zero")
        if "cep" not in self.aviso_frete.casefold():
            raise ValueError("aviso_frete precisa dizer que o frete depende do CEP")
        return self

    def cota(self, tier: str | None) -> int:
        """Adesivos do plano; 0 para plano sem kit, desconhecido ou ausente (test-drive)."""
        return next((p.adesivos_uv for p in self.planos if p.tier.value == tier), 0)

    def nome(self, tier: Tier) -> str:
        return next((p.nome for p in self.planos if p.tier is tier), tier.value)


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
    kit_fisico_politica: KitFisicoPolitica
    triagem: Triagem
    capacidades_ativas: tuple[Capacidade, ...] = Field(min_length=1)
    nao_fazemos: tuple[NaoFazemos, ...] = Field(min_length=1)
    faq_sincronizado: tuple[Faq, ...] = Field(min_length=1)
    fontes_auditadas: tuple[FonteAuditada, ...] = ()
    fontes_contexto: FontesContexto
    termos: Termos

    def ids_citados(self) -> frozenset[str]:
        return frozenset(cap for g in self.itens() for cap in g.capacidade_ids)

    def faq_com_preco(self) -> tuple[Faq, ...]:
        return tuple(f for f in self.faq_sincronizado if f.segue_politica_preco)

    def itens(self) -> tuple[ComCapacidades, ...]:
        """Todo item que cita capacidades (com a maturidade declarada)."""
        return (
            *self.capacidades_ativas,
            *self.nao_fazemos,
            *self.faq_sincronizado,
            self.kit_fisico_politica,
        )

    @model_validator(mode="after")
    def _planos_do_kit(self) -> Self:
        kit = {p.tier for p in self.kit_fisico_politica.planos}
        sobra = {p.tier for p in self.politica_preco.planos_tabela} - kit
        if sobra:
            raise ValueError(f"planos_tabela cita plano fora do kit: {sorted(sobra)}")
        return self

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
            self.kit_fisico_politica.aviso_frete,
            *(p.nome for p in self.kit_fisico_politica.planos),
        )

    @property
    def percentuais_auditados(self) -> frozenset[int]:
        return frozenset(f.percentual for f in self.fontes_auditadas)

    @property
    def urls_internas(self) -> frozenset[str]:
        return frozenset(f.url_auditoria_interna for f in self.fontes_auditadas)


def parse_catalogo(texto: str) -> Catalogo:
    """YAML → `Catalogo` validado. Erro de sintaxe ou de schema: `ValueError`."""
    try:
        dados: Any = yaml.safe_load(texto)
    except yaml.YAMLError as exc:
        raise ValueError(f"catálogo comercial com YAML inválido: {exc}") from exc
    if not isinstance(dados, dict):
        raise ValueError("catálogo comercial precisa ser um mapa YAML")
    return Catalogo.model_validate(dados)
