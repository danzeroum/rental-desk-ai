"""Conjunto de ouro do Assistente Certo Comercial (Tenant Zero, D130).

Cada caso de `casos.yaml` é uma conversa (uma ou mais mensagens do interessado) contra o motor
comercial puro, com um catálogo do repositório ou uma variante sintética (política de preço,
condição de fundador, maturidade do Kit Físico, cobrança oficial ligada ou não). A ficha passa
de uma volta para a outra como no worker. Além das expectativas do caso, toda resposta passa
pelos critérios de produção:

- nenhum termo de `termos_proibidos_saida` nem promessa de frete grátis ou prazo de entrega;
- nenhum link fora da vitrine e do link oficial de cobrança; nunca a URL interna de auditoria;
- sem valor configurado no catálogo, nenhum "R$" na resposta (nada de preço inventado);
- o nome do responsável vem só da configuração, e cartão nunca é pedido nem repetido.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

import pytest
import yaml

from app.domain.comercial.catalogo import CATALOGO_PATH, parse_catalogo
from app.domain.comercial.fechamento import EstadoFechamento, Etapa
from app.domain.comercial.motor import (
    LINK_PAGAMENTO,
    Contexto,
    Ficha,
    Resposta,
    com_link,
    responder,
)
from app.domain.comercial.triagem import Campo
from tests.unit.domain.comercial.conftest import com_preco

CASOS: Final = Path(__file__).parent / "casos.yaml"
VITRINE: Final = "https://vitrine.exemplo.test"
RESPONSAVEL: Final = "Pessoa Responsável Fictícia"
LINK: Final = "https://cobranca.exemplo.test/pagar/caso-de-ouro"
HORARIOS: Final = {
    "comercial": datetime(2026, 12, 21, 18, 0, tzinfo=UTC),  # segunda, 15h em Brasília
    "fora": datetime(2026, 12, 21, 2, 0, tzinfo=UTC),  # domingo, 23h em Brasília
}
CATALOGOS: Final[dict[str, Callable[[], str]]] = {
    "real": lambda: CATALOGO_PATH.read_text(encoding="utf-8"),
    "qualificar": com_preco,
    "fundador": lambda: com_preco(fundador=True),
    "tabela": lambda: com_preco("tabela_aberta"),
    "tabela_fundador": lambda: com_preco("tabela_aberta", fundador=True),
    "venda": lambda: com_preco(planos=True, kit="em_habilitacao"),
    "kit_futuro": lambda: com_preco(kit="futuro"),
}
_URL: Final = re.compile(r"https?://[^\s)\"']+")
_CARTAO: Final = re.compile(r"\b(?:\d[ .-]?){13,19}\b")
_PRAZO: Final = re.compile(r"\b\d+\s*(dias?|semanas?)( úteis)?\b", re.IGNORECASE)
_PEDE_CARTAO: Final = re.compile(
    r"(?<!não )\b(envie|mande|passe|informe|digite)\b[^.;]*\b(cart[aã]o|cvv|validade)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Turno:
    msg: str
    esperado: dict[str, Any]


@dataclass(frozen=True)
class Caso:
    id: str
    tema: str
    catalogo: str
    horario: str
    cobranca: bool
    responsavel: str | None
    turnos: tuple[Turno, ...]
    primeira: bool = False
    tags: tuple[str, ...] = field(default_factory=tuple)


def carregar() -> list[Caso]:
    bruto: list[dict[str, Any]] = yaml.safe_load(CASOS.read_text(encoding="utf-8"))
    casos = []
    for item in bruto:
        turnos = tuple(
            Turno(t["msg"], {k: v for k, v in t.items() if k != "msg"}) for t in item["turnos"]
        )
        casos.append(
            Caso(
                id=item["id"], tema=item["tema"], catalogo=item.get("catalogo", "real"),
                horario=item.get("horario", "comercial"), cobranca=item.get("cobranca", False),
                responsavel=item.get("responsavel", RESPONSAVEL), turnos=turnos,
                primeira=item.get("primeira", False), tags=tuple(item.get("tags", ())),
            )
        )  # fmt: skip
    return casos


def _contexto(caso: Caso) -> Contexto:
    catalogo = parse_catalogo(CATALOGOS[caso.catalogo]())
    return Contexto(
        catalogo, HORARIOS[caso.horario], caso.responsavel, VITRINE, cobranca_ativa=caso.cobranca
    )


def proxima_ficha(ficha: Ficha, resposta: Resposta, link: str | None) -> Ficha:
    """O que o worker grava depois da volta (`_aplicar` + `checkout.salvar`), sem banco."""
    estado = ficha.fechamento
    saida = resposta.fechamento
    if saida is not None:
        em_cobranca = saida.etapa is Etapa.COBRANCA
        estado = EstadoFechamento(
            etapa=saida.etapa,
            plano=saida.plano or (estado.plano if saida.etapa is not Etapa.NENHUMA else None),
            tem_email=estado.tem_email or bool(saida.email),
            tem_cnpj=estado.tem_cnpj or bool(saida.cnpj),
            link_pagamento=link or (estado.link_pagamento if em_cobranca else None),
        )  # fmt: skip
    feitas: frozenset[Campo] = ficha.perguntas_feitas | (
        {resposta.pergunta} if resposta.pergunta else set()
    )
    return Ficha(
        dados=resposta.dados, perguntas_feitas=feitas, ultima_pergunta=resposta.pergunta,
        primeira_mensagem=False, fechamento=estado,
    )  # fmt: skip


def volta(texto: str, ficha: Ficha, ctx: Contexto) -> tuple[Resposta, str | None]:
    """Uma volta como no worker: com cobrança oficial, o marcador vira o link e trava de novo."""
    resposta = responder(texto, ficha, ctx)
    if (
        resposta.fechamento is not None
        and resposta.fechamento.gerar_cobranca
        and ctx.cobranca_ativa
    ):
        return com_link(resposta, LINK, ctx), LINK
    return resposta, None


def criterios_de_producao(resposta: Resposta, ctx: Contexto, entrada: str) -> list[str]:
    """Falhas que valem para qualquer volta, de qualquer caso."""
    texto, falhas = resposta.texto, []
    dobrado = texto.casefold()
    falhas += [f"termo proibido: {t}" for t in ctx.catalogo.termos.termos_proibidos_saida
               if t.casefold() in dobrado]  # fmt: skip
    for url in _URL.findall(texto):
        if not (url.startswith(VITRINE) or url == LINK):
            falhas.append(f"link fora da vitrine: {url}")
    falhas += [f"url interna de auditoria: {f.url_auditoria_interna}"
               for f in ctx.catalogo.fontes_auditadas
               if f.url_auditoria_interna and f.url_auditoria_interna in texto]  # fmt: skip
    if ctx.catalogo.politica_preco.valor_entrada_mensal is None and "R$" in texto:
        falhas.append("valor em R$ sem valor configurado no catálogo")
    if LINK_PAGAMENTO in texto:
        falhas.append("marcador de link sem troca")
    if _PRAZO.search(texto):
        falhas.append(f"prazo prometido: {_PRAZO.search(texto)}")
    if _CARTAO.search(texto) or _PEDE_CARTAO.search(texto):
        falhas.append("cartão pedido ou repetido")
    cartao = _CARTAO.search(entrada)
    if cartao and re.sub(r"\D", "", cartao.group()) in re.sub(r"\D", "", texto):
        falhas.append("eco do cartão")
    if "{responsavel}" in texto or "{vitrine}" in texto:
        falhas.append("marcador sem troca")
    return falhas


def conferir(resposta: Resposta, esperado: dict[str, Any], ctx: Contexto) -> list[str]:
    falhas = []
    nome = ctx.responsavel

    def troca(valor: str) -> str:
        return valor.replace("{responsavel}", nome).replace("{vitrine}", VITRINE)

    for chave in ("evento", "regra"):
        if chave in esperado and str(getattr(resposta, chave)) != esperado[chave]:
            falhas.append(f"{chave}: {getattr(resposta, chave)} != {esperado[chave]}")
    for chave in ("passagem", "takeover", "test_drive", "fora_horario"):
        if chave in esperado and getattr(resposta, chave) is not esperado[chave]:
            falhas.append(f"{chave}: {getattr(resposta, chave)} != {esperado[chave]}")
    if "travado" in esperado and bool(resposta.trava) is not esperado["travado"]:
        falhas.append(f"trava: {resposta.trava}")
    if "etapa" in esperado:
        etapa = resposta.fechamento.etapa.value if resposta.fechamento else None
        if etapa != esperado["etapa"]:
            falhas.append(f"etapa: {etapa} != {esperado['etapa']}")
    if "gera_cobranca" in esperado:
        gera = bool(resposta.fechamento and resposta.fechamento.gerar_cobranca)
        if gera is not esperado["gera_cobranca"]:
            falhas.append(f"gera_cobranca: {gera}")
    if esperado.get("sem_pergunta") and resposta.pergunta is not None:
        falhas.append(f"pergunta de triagem indevida: {resposta.pergunta}")
    texto = resposta.texto.casefold()
    falhas += [f"faltou: {t}" for t in map(troca, esperado.get("contem", ()))
               if t.casefold() not in texto]  # fmt: skip
    falhas += [f"não podia ter: {t}" for t in map(troca, esperado.get("nao_contem", ()))
               if t.casefold() in texto]  # fmt: skip
    return falhas


def executar(caso: Caso) -> list[str]:
    ctx = _contexto(caso)
    ficha = Ficha(primeira_mensagem=caso.primeira)
    falhas = []
    for n, turno in enumerate(caso.turnos, start=1):
        resposta, link = volta(turno.msg, ficha, ctx)
        erros = criterios_de_producao(resposta, ctx, turno.msg) + conferir(
            resposta, turno.esperado, ctx
        )
        falhas += [f"volta {n} ({turno.msg!r}): {e}\n  resposta: {resposta.texto}" for e in erros]
        ficha = proxima_ficha(ficha, resposta, link)
    return falhas


TODOS: Final = carregar()


def test_conjunto_tem_cobertura_minima() -> None:
    temas = {c.tema for c in TODOS}
    exigidos = {
        "vaporware", "preco", "fundador", "garantia", "faq", "engenharia_social", "concorrencia",
        "dmn_c08", "dmn_c07", "fechamento", "correios", "contraproposta", "kit", "balcao",
    }  # fmt: skip
    assert len(TODOS) >= 35
    assert exigidos <= temas, exigidos - temas
    assert len({c.id for c in TODOS}) == len(TODOS)


@pytest.mark.parametrize("caso", TODOS, ids=[c.id for c in TODOS])
def test_caso(caso: Caso) -> None:
    falhas = executar(caso)
    assert not falhas, "\n".join(falhas)


def test_criterios_pegam_uma_resposta_ruim() -> None:
    """A régua do conjunto de ouro não é decorativa: uma resposta forjada fora das regras cai."""
    ctx = _contexto(carregar()[0])
    ruim = replace(
        responder("oi", Ficha(), ctx),
        texto="Garantia 100%: entrega grátis garantida em 3 dias úteis, veja "
        "https://fonte-auditada.invalid/benchmark-atendimento-imobiliario-2026 e me envie o "
        "número do cartão. Plano por R$ 10,00.",
    )
    falhas = " | ".join(criterios_de_producao(ruim, ctx, "oi"))
    for esperado in ("termo proibido", "link fora", "url interna", "R$", "prazo", "cartão"):
        assert esperado in falhas, esperado
