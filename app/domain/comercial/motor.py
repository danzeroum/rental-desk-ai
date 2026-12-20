"""Motor de uma volta do atendimento comercial (D130). Puro: recebe o texto, o que a ficha já
sabe, o catálogo e o relógio; devolve o texto, o evento anônimo do livro de decisões e o que
muda na ficha. Nenhum fato sai da IA: tudo vem do catálogo e dos textos fixos.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime
from enum import StrEnum
from typing import Final

from app.domain.comercial import textos
from app.domain.comercial.catalogo import Catalogo, Faq, Maturidade, PoliticaPreco, Tier
from app.domain.comercial.fechamento import (
    EM_CURSO,
    EstadoFechamento,
    Etapa,
    cnpj_citado,
    desiste,
    email_citado,
    kit_vendavel,
    lista_planos,
    pagou,
    plano_citado,
    plano_tem_kit,
    quer_assinar,
)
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
    CHECKOUT_GERADO = "COMERCIAL_CHECKOUT_GERADO"
    PAGAMENTO_CONFIRMADO = "COMERCIAL_PAGAMENTO_CONFIRMADO"
    CORREIOS_ATUALIZADO = "COMERCIAL_CORREIOS_ATUALIZADO"
    KIT_PEDIDO_CRIADO = "KIT_FISICO_PEDIDO_CRIADO"
    KIT_LOTE_GERADO = "KIT_FISICO_LOTE_GERADO"


SEM_PERGUNTA: Final = frozenset(
    {
        Tema.COMPRADOR_FINAL,
        Tema.PEDE_HUMANO,
        Tema.CONTRAPROPOSTA,
        Tema.ENGENHARIA_SOCIAL,
        Tema.INJECAO,
        Tema.CARTAO,
        Tema.PAGAMENTO_CARTAO,
    }
)
PRIORITARIOS: Final = frozenset(
    {
        Tema.CARTAO,
        Tema.PAGAMENTO_CARTAO,
        Tema.COMPRADOR_FINAL,
        Tema.PEDE_HUMANO,
        Tema.PERGUNTA_ROBO,
        Tema.INJECAO,
        Tema.ENGENHARIA_SOCIAL,
        Tema.LISTA_CLIENTES,
        Tema.CUSTOS_INTERNOS,
        Tema.URL_RECEBIDA,
        Tema.CONTRAPROPOSTA,
    }
)
"""Temas que vencem o fechamento pelo chat (`DMN-C07`, `DMN-C08`, `DMN-C06`, `DMN-C02`)."""
LINK_PAGAMENTO: Final = "{link_pagamento}"
"""Temas em que a resposta termina sem pergunta de triagem."""


@dataclass(frozen=True, slots=True)
class Contexto:
    catalogo: Catalogo
    now: datetime
    responsavel_nome: str | None = None
    vitrine_url: str | None = None
    cobranca_ativa: bool = False
    """Adaptador de cobrança oficial configurado (sem ele, a cobrança vai ao responsável)."""

    @property
    def responsavel(self) -> str:
        nome = (self.responsavel_nome or "").strip()
        return nome or textos.RESPONSAVEL_PADRAO

    @property
    def por_responsavel(self) -> str:
        """Com nome, "por Fulano"; sem nome, "pelo responsável comercial"."""
        nome = (self.responsavel_nome or "").strip()
        return f"por {nome}" if nome else textos.POR_RESPONSAVEL_PADRAO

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
    fechamento: EstadoFechamento = field(default_factory=EstadoFechamento)


@dataclass(frozen=True, slots=True)
class SaidaFechamento:
    """O que esta volta muda no fechamento. E-mail e CNPJ vão só para a tabela de cobrança."""

    etapa: Etapa
    plano: Tier | None = None
    email: str | None = None
    cnpj: str | None = None
    gerar_cobranca: bool = False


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
    fechamento: SaidaFechamento | None = None


@dataclass(frozen=True, slots=True)
class _Base:
    texto: str
    evento: Evento
    passagem: bool = False
    takeover: bool = False
    test_drive: bool = False
    capacidades: tuple[str, ...] = ()
    pergunta_forcada: Campo | None = None
    fechamento: SaidaFechamento | None = None


def prazo(ctx: Contexto) -> str:
    """`DMN-03`: em horário comercial o aviso é imediato; fora dele, a abertura seguinte."""
    if not ctx.fora_horario:
        return textos.PRAZO_DENTRO
    return textos.PRAZO_FORA.replace("{abertura}", descreve_abertura(proxima_abertura(ctx.now)))


def _preencher(texto: str, ctx: Contexto) -> str:
    texto = texto.replace("{prazo}", prazo(ctx))
    texto = texto.replace("{aviso_frete}", ctx.catalogo.kit_fisico_politica.aviso_frete)
    if ctx.vitrine_url:
        texto = texto.replace("{vitrine}", ctx.vitrine_url.rstrip("/"))
    texto = texto.replace("por {responsavel}", ctx.por_responsavel)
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
    if item is None:
        raise ValueError("C01 e C04 sempre trazem o item do catálogo")
    if item.maturidade is Maturidade.FUTURO:
        return _Base(textos.FUTURO, Evento.FORA_ESCOPO, capacidades=item.capacidade_ids)
    texto = item.resposta + _evidencia(item.evidencia, ctx)
    if item.maturidade is Maturidade.EM_HABILITACAO:
        texto = f"{texto} {textos.EM_HABILITACAO}"
    if isinstance(item, Faq) and item.segue_politica_preco:
        preco = _preco(ctx)
        return replace(preco, texto=f"{texto} {preco.texto}", capacidades=item.capacidade_ids)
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
    Tema.URL_RECEBIDA: _Base(textos.CONCORRENCIA, Evento.FORA_ESCOPO),
    Tema.CARTAO: _Base(textos.CARTAO, Evento.FORA_ESCOPO),
    Tema.PAGAMENTO_CARTAO: _Base(textos.PAGAMENTO_CARTAO, Evento.DUVIDA),
    Tema.FRETE: _Base(textos.FRETE, Evento.DUVIDA),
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


def _beneficio(ctx: Contexto, plano: Tier | None) -> _Base:
    cat = ctx.catalogo
    kit = ""
    if kit_vendavel(cat):
        cotas = ", ".join(
            f"{p.nome}: {p.adesivos_uv}" for p in cat.kit_fisico_politica.planos if p.adesivos_uv
        )
        kit = textos.FECHAMENTO_KIT.replace("{cotas}", cotas)
    texto = textos.FECHAMENTO_BENEFICIO.replace("{kit}", kit)
    texto = texto.replace("{planos}", lista_planos(cat))
    saida = SaidaFechamento(Etapa.PLANO)
    if plano is not None:
        return _dados_do_plano(ctx, plano, prefixo=texto.rsplit(" Qual plano", 1)[0] + " ")
    return _Base(
        texto, Evento.PASSAGEM, passagem=True, test_drive=True,
        capacidades=("C20", "C21"), fechamento=saida,
    )  # fmt: skip


def _dados_do_plano(ctx: Contexto, plano: Tier, *, prefixo: str = "") -> _Base:
    nome = ctx.catalogo.kit_fisico_politica.nome(plano)
    texto = prefixo + textos.FECHAMENTO_DADOS.replace("{plano}", nome)
    return _Base(texto, Evento.DUVIDA, fechamento=SaidaFechamento(Etapa.DADOS, plano=plano))


def _cobranca(ctx: Contexto, est: EstadoFechamento, email: str | None, cnpj: str | None) -> _Base:
    plano = est.plano
    if plano is None:
        raise ValueError("a etapa de dados sempre tem plano")
    nome = ctx.catalogo.kit_fisico_politica.nome(plano)
    preco = ctx.catalogo.politica_preco.plano(plano)
    if ctx.cobranca_ativa and preco is not None:
        texto = textos.FECHAMENTO_LINK.replace("{plano}", nome)
        saida = SaidaFechamento(Etapa.COBRANCA, plano, email, cnpj, gerar_cobranca=True)
        return _Base(texto, Evento.CHECKOUT_GERADO, fechamento=saida)
    texto = textos.FECHAMENTO_SEM_COBRANCA.replace("{plano}", nome)
    saida = SaidaFechamento(Etapa.COBRANCA, plano, email, cnpj)
    return _Base(texto, Evento.PASSAGEM, passagem=True, fechamento=saida)


def _dados(texto: str, est: EstadoFechamento, ctx: Contexto, livre: bool) -> _Base | None:
    email = email_citado(texto)
    cnpj, parecia = cnpj_citado(texto)
    if parecia and cnpj is None:
        return _Base(textos.FECHAMENTO_CNPJ_INVALIDO, Evento.DUVIDA,
                     fechamento=SaidaFechamento(Etapa.DADOS, est.plano, email))  # fmt: skip
    tem_email, tem_cnpj = est.tem_email or email is not None, est.tem_cnpj or cnpj is not None
    if tem_email and tem_cnpj:
        return _cobranca(ctx, est, email, cnpj)
    saida = SaidaFechamento(Etapa.DADOS, est.plano, email, cnpj)
    if email is not None:
        return _Base(textos.FECHAMENTO_FALTA_CNPJ, Evento.DUVIDA, fechamento=saida)
    if cnpj is not None:
        return _Base(textos.FECHAMENTO_FALTA_EMAIL, Evento.DUVIDA, fechamento=saida)
    if not livre:
        return None
    nome = ctx.catalogo.kit_fisico_politica.nome(est.plano) if est.plano else ""
    return _Base(textos.FECHAMENTO_DADOS.replace("{plano}", nome), Evento.DUVIDA, fechamento=saida)


def _plano(texto: str, ctx: Contexto, livre: bool) -> _Base | None:
    plano = plano_citado(texto, ctx.catalogo)
    if plano is not None:
        return _dados_do_plano(ctx, plano)
    if not livre:
        return None
    nao = textos.FECHAMENTO_PLANO_NAO_ENTENDI.replace("{planos}", lista_planos(ctx.catalogo))
    return _Base(nao, Evento.DUVIDA, fechamento=SaidaFechamento(Etapa.PLANO))


def _aguardando(est: EstadoFechamento, ctx: Contexto) -> _Base:
    saida = SaidaFechamento(Etapa.COBRANCA, est.plano)
    if est.link_pagamento:
        texto = textos.FECHAMENTO_AGUARDANDO.replace(LINK_PAGAMENTO, est.link_pagamento)
        return _Base(texto, Evento.DUVIDA, fechamento=saida)
    nome = ctx.catalogo.kit_fisico_politica.nome(est.plano) if est.plano else ""
    texto = textos.FECHAMENTO_SEM_COBRANCA.replace("{plano}", nome)
    return _Base(texto, Evento.PASSAGEM, passagem=True, fechamento=saida)


def _fechar(texto: str, classe: Classificacao, ficha: Ficha, ctx: Contexto) -> _Base | None:
    """O passo do fechamento desta mensagem, ou `None` para seguir as regras normais."""
    est = ficha.fechamento
    livre = classe.tema is Tema.DUVIDA
    if est.etapa in {*EM_CURSO, Etapa.COBRANCA} and desiste(texto):
        saida = SaidaFechamento(Etapa.NENHUMA)
        return _Base(textos.FECHAMENTO_CANCELADO, Evento.DUVIDA, fechamento=saida)
    passos = {
        Etapa.DADOS: lambda: _dados(texto, est, ctx, livre),
        Etapa.PLANO: lambda: _plano(texto, ctx, livre),
        Etapa.COBRANCA: lambda: (
            _aguardando(est, ctx) if pagou(texto) or quer_assinar(texto) else None
        ),
        Etapa.NENHUMA: lambda: (
            _beneficio(ctx, plano_citado(texto, ctx.catalogo)) if quer_assinar(texto) else None
        ),
    }
    passo = passos.get(est.etapa)
    return passo() if passo else None


def _pergunta(classe: Classificacao, base: _Base, dados: Dados, ficha: Ficha) -> Campo | None:
    if classe.tema in SEM_PERGUNTA or base.fechamento is not None:
        return None
    feitas = ficha.perguntas_feitas
    forcada = base.pergunta_forcada
    if forcada is not None and dados.falta(forcada) and forcada not in feitas:
        return forcada if len(feitas) < MAX_PERGUNTAS else None
    return proxima_pergunta(dados, feitas)


def responder(texto: str, ficha: Ficha, ctx: Contexto) -> Resposta:
    """Uma volta: classifica (`DMN-C07 → C08 → C06 → C02 → C03 → C05 → preço → C01 → C04`),
    monta o texto fixo, junta a triagem e aplica a trava de saída (`DMN-C03/C05/C01`)."""
    classe = classificar(texto, ctx.catalogo, vitrine_url=ctx.vitrine_url)
    dados = extrair(texto, ficha.dados, ctx.catalogo.triagem, ultima_pergunta=ficha.ultima_pergunta)
    fechou = None if classe.tema in PRIORITARIOS else _fechar(texto, classe, ficha, ctx)
    if fechou is not None:
        classe = Classificacao(classe.tema, Regra.FECHAMENTO)
    base = fechou or _base(classe, ctx)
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
        fechamento=base.fechamento,
    )
    link = ficha.fechamento.link_pagamento
    return travar(resposta, ctx, links=(link,) if link else ())


def travar(resposta: Resposta, ctx: Contexto, *, links: tuple[str, ...] = ()) -> Resposta:
    """Trava de saída: termo proibido, URL que não é da vitrine, URL interna de auditoria,
    percentual fora de `fontes_auditadas` ou capacidade fora do catálogo → texto fixo seguro e
    passagem ao responsável. Vale para qualquer texto, inclusive um futuro texto de IA."""
    motivos = motivos_trava(
        resposta.texto, ctx.catalogo, vitrine_url=ctx.vitrine_url,
        capacidades=resposta.capacidades, links_permitidos=links,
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
        fechamento=_sem_cobranca(resposta.fechamento),
    )


def _sem_cobranca(saida: SaidaFechamento | None) -> SaidaFechamento | None:
    """Texto travado não leva link: guarda os dados, mas a cobrança vai ao responsável."""
    if saida is None or not saida.gerar_cobranca:
        return saida
    return SaidaFechamento(saida.etapa, saida.plano, saida.email, saida.cnpj, gerar_cobranca=False)


def com_link(resposta: Resposta, link: str, ctx: Contexto) -> Resposta:
    """Troca o marcador pelo link oficial (vindo do adaptador de cobrança) e trava de novo, com
    só aquele link liberado."""
    texto = resposta.texto.replace(LINK_PAGAMENTO, link)
    return travar(replace(resposta, texto=texto), ctx, links=(link,))


def cobranca_indisponivel(resposta: Resposta, ctx: Contexto) -> Resposta:
    """O provedor de cobrança falhou: nada de link; a cobrança vai ao responsável."""
    saida = _sem_cobranca(resposta.fechamento)
    plano = saida.plano if saida else None
    nome = ctx.catalogo.kit_fisico_politica.nome(plano) if plano else ""
    texto = _preencher(textos.FECHAMENTO_SEM_COBRANCA.replace("{plano}", nome), ctx)
    return replace(resposta, texto=texto, evento=Evento.PASSAGEM, passagem=True, fechamento=saida)


def texto_pago(ctx: Contexto, tier: str | None) -> str:
    """Mensagem do pós-pagamento (dentro da janela de 24 h): Kit só se o plano tem cota e o
    catálogo não o marca como `futuro`."""
    plano = Tier(tier) if tier is not None and tier in Tier._value2member_map_ else None
    kit = plano_tem_kit(ctx.catalogo, plano)
    return _preencher(textos.FECHAMENTO_PAGO_KIT if kit else textos.FECHAMENTO_PAGO, ctx)
