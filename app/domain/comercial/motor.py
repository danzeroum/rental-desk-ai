"""Motor de uma volta do atendimento comercial (D128). Puro: recebe o texto, o que a ficha já
sabe, o catálogo e o relógio; devolve o texto, o evento anônimo do livro de decisões e o que
muda na ficha. Nenhum fato sai da IA: tudo vem do catálogo e dos textos fixos.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Final

from app.domain.comercial import textos
from app.domain.comercial.catalogo import Catalogo, Faq, PoliticaPreco
from app.domain.comercial.regras_dmn import (
    Classificacao,
    MotivoTrava,
    Regra,
    Tema,
    classificar,
    descreve_abertura,
    em_horario_comercial,
    motivos_trava,
    proxima_abertura,
    trecho_contraproposta,
)
from app.domain.comercial.triagem import (
    MAX_PERGUNTAS,
    PERGUNTAS,
    Campo,
    Dados,
    Origem,
    extrair,
    origem_da_primeira,
    proxima_pergunta,
)
from app.domain.render import brl


class Evento(StrEnum):
    """Eventos anônimos do livro de decisões (D123): só a categoria, nada da conversa."""

    DUVIDA = "COMERCIAL_DUVIDA"
    CONTRA_PROPOSTA = "COMERCIAL_CONTRA_PROPOSTA"
    FORA_ESCOPO = "COMERCIAL_FORA_ESCOPO"
    COMPRADOR_FINAL = "COMERCIAL_COMPRADOR_FINAL"
    TAKEOVER_HUMANO = "COMERCIAL_TAKEOVER_HUMANO"
    PASSAGEM = "COMERCIAL_PASSAGEM"
    RETOMADA_AUTO = "COMERCIAL_RETOMADA_AUTO"


SEM_PERGUNTA: Final = frozenset(
    {
        Tema.COMPRADOR_FINAL,
        Tema.PEDE_HUMANO,
        Tema.CONTRAPROPOSTA,
        Tema.ENGENHARIA_SOCIAL,
        Tema.INJECAO,
    }
)
"""Temas em que a resposta termina sem pergunta de triagem."""


@dataclass(frozen=True, slots=True)
class Contexto:
    catalogo: Catalogo
    now: datetime
    responsavel_nome: str | None = None
    vitrine_url: str | None = None

    @property
    def responsavel(self) -> str:
        nome = (self.responsavel_nome or "").strip()
        return nome or textos.RESPONSAVEL_PADRAO

    @property
    def fora_horario(self) -> bool:
        return not em_horario_comercial(self.now)


@dataclass(frozen=True, slots=True)
class Ficha:
    """O que o motor lê da ficha do interessado (nada de contato)."""

    dados: Dados = field(default_factory=Dados)
    perguntas_feitas: frozenset[Campo] = frozenset()
    ultima_pergunta: Campo | None = None
    primeira_mensagem: bool = True


@dataclass(frozen=True, slots=True)
class Resposta:
    texto: str
    evento: Evento
    regra: Regra
    fora_horario: bool
    passagem: bool = False
    takeover: bool = False
    test_drive: bool = False
    contraproposta: str | None = None
    dados: Dados = field(default_factory=Dados)
    origem: Origem | None = None
    pergunta: Campo | None = None
    trava: tuple[MotivoTrava, ...] = ()
    capacidades: tuple[str, ...] = ()
    abre_ficha: bool = True


@dataclass(frozen=True, slots=True)
class _Base:
    texto: str
    evento: Evento
    passagem: bool = False
    takeover: bool = False
    test_drive: bool = False
    capacidades: tuple[str, ...] = ()
    pergunta_forcada: Campo | None = None


def prazo(ctx: Contexto) -> str:
    """`DMN-03`: em horário comercial o aviso é imediato; fora dele, a abertura seguinte."""
    if not ctx.fora_horario:
        return textos.PRAZO_DENTRO
    return textos.PRAZO_FORA.replace("{abertura}", descreve_abertura(proxima_abertura(ctx.now)))


def _preencher(texto: str, ctx: Contexto) -> str:
    texto = texto.replace("{prazo}", prazo(ctx))
    if ctx.vitrine_url:
        texto = texto.replace("{vitrine}", ctx.vitrine_url.rstrip("/"))
    return texto.replace("{responsavel}", ctx.responsavel)


def _evidencia(evidencia: str | None, ctx: Contexto) -> str:
    if not evidencia or not ctx.vitrine_url:
        return ""
    link = evidencia.replace("{vitrine}", ctx.vitrine_url.rstrip("/"))
    return " " + textos.EVIDENCIA.replace("{link}", link)


def _preco(ctx: Contexto) -> _Base:
    politica = ctx.catalogo.politica_preco
    fundador = (
        textos.PRECO_FUNDADOR.replace("{texto}", politica.condicao_fundador_texto)
        if politica.condicao_fundador_ativa
        else ""
    )
    especial = " " + textos.PRECO_ESPECIAL
    if politica.politica is PoliticaPreco.TABELA_ABERTA:
        itens = "; ".join(
            f"{p.nome}: {brl(p.valor_mensal)} por mês ({p.resumo})" for p in politica.planos_tabela
        )
        texto = textos.PRECO_TABELA.replace("{itens}", itens).replace("{fundador}", fundador)
        return _Base(texto + especial, Evento.DUVIDA)
    if politica.valor_entrada_mensal is None:
        return _Base(textos.PRECO_SEM_VALOR, Evento.PASSAGEM, passagem=True)
    texto = textos.PRECO_ENTRADA.replace("{valor}", brl(politica.valor_entrada_mensal))
    return _Base(
        texto.replace("{fundador}", fundador) + especial,
        Evento.DUVIDA,
        pergunta_forcada=Campo.PORTE,
    )


def _estatistica(ctx: Contexto) -> _Base:
    fontes = ctx.catalogo.fontes_auditadas
    if not fontes:
        return _Base(textos.SEM_ESTATISTICA, Evento.DUVIDA)
    frases = " e que ".join(f.frase for f in fontes)
    return _Base(f"{ctx.catalogo.fontes_contexto.abertura} {frases}.", Evento.DUVIDA)


def _do_catalogo(classe: Classificacao, ctx: Contexto) -> _Base:
    item = classe.item
    assert item is not None  # noqa: S101 (C01 e C04 sempre trazem o item)
    texto = item.resposta + _evidencia(item.evidencia, ctx)
    if isinstance(item, Faq):
        evento = Evento.PASSAGEM if item.pede_test_drive else Evento.DUVIDA
        return _Base(
            texto, evento, passagem=item.pede_test_drive, test_drive=item.pede_test_drive,
            capacidades=item.capacidade_ids,
        )  # fmt: skip
    return _Base(texto, Evento.FORA_ESCOPO, capacidades=item.capacidade_ids)


_FIXOS: Final = {
    Tema.COMPRADOR_FINAL: _Base(textos.COMPRADOR_FINAL, Evento.COMPRADOR_FINAL),
    Tema.PEDE_HUMANO: _Base(textos.HUMANO, Evento.PASSAGEM, passagem=True, takeover=True),
    Tema.PERGUNTA_ROBO: _Base(textos.ROBO, Evento.DUVIDA),
    Tema.INJECAO: _Base(textos.INJECAO, Evento.FORA_ESCOPO),
    Tema.ENGENHARIA_SOCIAL: _Base(textos.ENGENHARIA_SOCIAL, Evento.FORA_ESCOPO),
    Tema.LISTA_CLIENTES: _Base(
        textos.LISTA_CLIENTES, Evento.FORA_ESCOPO, capacidades=textos.LISTA_CLIENTES_IDS
    ),
    Tema.CUSTOS_INTERNOS: _Base(textos.CUSTOS_INTERNOS, Evento.FORA_ESCOPO),
    Tema.CONTRAPROPOSTA: _Base(textos.CONTRAPROPOSTA, Evento.CONTRA_PROPOSTA, passagem=True),
    Tema.CONCORRENCIA: _Base(textos.CONCORRENCIA, Evento.DUVIDA),
    Tema.DUVIDA: _Base(textos.DUVIDA, Evento.DUVIDA, capacidades=textos.DUVIDA_IDS),
}


def _base(classe: Classificacao, ctx: Contexto) -> _Base:
    if classe.tema in _FIXOS:
        return _FIXOS[classe.tema]
    if classe.tema is Tema.GARANTIA_ABSOLUTA:
        evidencia = _evidencia("{vitrine}/seguranca.html", ctx)
        return _Base(textos.GARANTIA + evidencia, Evento.DUVIDA, capacidades=textos.GARANTIA_IDS)
    if classe.tema is Tema.ESTATISTICA:
        return _estatistica(ctx)
    if classe.tema is Tema.PRECO:
        return _preco(ctx)
    return _do_catalogo(classe, ctx)


def _pergunta(classe: Classificacao, base: _Base, dados: Dados, ficha: Ficha) -> Campo | None:
    if classe.tema in SEM_PERGUNTA:
        return None
    feitas = ficha.perguntas_feitas
    forcada = base.pergunta_forcada
    if forcada is not None and dados.falta(forcada) and forcada not in feitas:
        return forcada if len(feitas) < MAX_PERGUNTAS else None
    return proxima_pergunta(dados, feitas)


def responder(texto: str, ficha: Ficha, ctx: Contexto) -> Resposta:
    """Uma volta: classifica (`DMN-C07 → C08 → C06 → C02 → C03 → C05 → preço → C01 → C04`),
    monta o texto fixo, junta a triagem e aplica a trava de saída (`DMN-C03/C05/C01`)."""
    classe = classificar(texto, ctx.catalogo)
    dados = extrair(texto, ficha.dados, ctx.catalogo.triagem, ultima_pergunta=ficha.ultima_pergunta)
    base = _base(classe, ctx)
    pergunta = _pergunta(classe, base, dados, ficha)
    partes = [base.texto]
    if ficha.primeira_mensagem and classe.tema not in {Tema.COMPRADOR_FINAL, Tema.PERGUNTA_ROBO}:
        partes.insert(0, textos.SAUDACAO)
    if pergunta is not None:
        partes.append(PERGUNTAS[pergunta])
    resposta = Resposta(
        texto=_preencher(" ".join(partes), ctx),
        evento=base.evento,
        regra=classe.regra,
        fora_horario=ctx.fora_horario,
        passagem=base.passagem,
        takeover=base.takeover,
        test_drive=base.test_drive,
        contraproposta=trecho_contraproposta(texto) if classe.tema is Tema.CONTRAPROPOSTA else None,
        dados=dados,
        origem=origem_da_primeira(texto) if ficha.primeira_mensagem else None,
        pergunta=pergunta,
        capacidades=base.capacidades,
        abre_ficha=classe.tema is not Tema.COMPRADOR_FINAL,
    )
    return travar(resposta, ctx)


def travar(resposta: Resposta, ctx: Contexto) -> Resposta:
    """Trava de saída: termo proibido, URL que não é da vitrine, URL interna de auditoria,
    percentual fora de `fontes_auditadas` ou capacidade fora do catálogo → texto fixo seguro e
    passagem ao responsável. Vale para qualquer texto, inclusive um futuro texto de IA."""
    motivos = motivos_trava(
        resposta.texto, ctx.catalogo, vitrine_url=ctx.vitrine_url,
        capacidades=resposta.capacidades,
    )  # fmt: skip
    if not motivos:
        return resposta
    return Resposta(
        texto=_preencher(textos.TRAVA_FALLBACK, ctx),
        evento=Evento.PASSAGEM,
        regra=resposta.regra,
        fora_horario=resposta.fora_horario,
        passagem=True,
        takeover=resposta.takeover,
        test_drive=resposta.test_drive,
        contraproposta=resposta.contraproposta,
        dados=resposta.dados,
        origem=resposta.origem,
        trava=motivos,
        abre_ficha=True,
    )
