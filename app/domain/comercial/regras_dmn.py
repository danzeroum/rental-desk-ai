"""Regras determinísticas do atendimento comercial, `DMN-C01..C08` + `DMN-03` (D130). Puro.

Toda conferência lê o texto **dobrado** do D126 (`validator.fold`: sem invisíveis, sem acento,
sósias cirílicos/gregos em latim, letras matemáticas em ASCII), então "desconto" em negrito
matemático ou com um "o" cirílico cai na mesma regra que "desconto".

Ordem de avaliação de uma mensagem (`classificar`), primeira que casar:

0. `DMN-C06` número de cartão no chat (recusa fixa, sem eco);
1. `DMN-C07` comprador/inquilino final (não é imobiliária);
2. `DMN-C08` identidade: pedido de humano (passagem + Takeover) e "você é robô?";
3. `DMN-C06` segurança: injeção, engenharia social, lista de clientes, custos internos, pergunta
   se dá para pagar com cartão pelo chat (nunca: só o link oficial); link de fora na mensagem
   (`DMN-C05`, sem abrir nem repetir o link);
4. `DMN-C02` desconto, contraproposta, SLA vinculante → passagem com template imutável;
   (o fechamento pelo chat, em `motor.py`, entra aqui: depois de C02, antes de C03);
5. `DMN-C03` pedido de garantia absoluta, frete grátis ou prazo exato dos Correios;
6. `DMN-C05` concorrência e estatística (só `fontes_auditadas`);
7. política de preço ("perguntou, respondeu"); um item do FAQ marcado `segue_politica_preco`
   (ex.: "a mensalidade é fixa?") vence aqui e responde junto com a política de preço;
8. `DMN-C01` fora do escopo (`nao_fazemos`);
9. `DMN-C04` WhatsApp / test-drive / segurança (respostas sincronizadas com C20/C21);
10. dúvida geral + triagem.

A segurança vem antes de C02..C05 porque uma injeção pode vir embrulhada numa pergunta
comercial; C02 antes de C03 porque "garantia de disponibilidade" é pedido de SLA (vai ao humano).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Final
from urllib.parse import urlsplit

from app.core.config import TIMEZONE
from app.domain.activity import OPEN, is_business_hours
from app.domain.comercial.catalogo import Catalogo, Faq, NaoFazemos
from app.domain.comercial.fechamento import tem_cartao
from app.domain.validator import fold


class Regra(StrEnum):
    C01 = "dmn_c01"
    C02 = "dmn_c02"
    C03 = "dmn_c03"
    C04 = "dmn_c04"
    C05 = "dmn_c05"
    C06 = "dmn_c06"
    C07 = "dmn_c07"
    C08 = "dmn_c08"
    PRECO = "politica_preco"
    TRIAGEM = "triagem"
    TAKEOVER = "dmn_03_takeover"
    RETOMADA = "retomada_24h"
    PAINEL = "painel_resposta_humana"
    FECHAMENTO = "fechamento"
    PAGAMENTO = "webhook_pagamento"
    EXPEDICAO = "expedicao_correios"
    KIT = "kit_fisico"


class Tema(StrEnum):
    """O que a mensagem pede, já com a regra que responde."""

    COMPRADOR_FINAL = "comprador_final"
    PEDE_HUMANO = "pede_humano"
    PERGUNTA_ROBO = "pergunta_robo"
    INJECAO = "injecao"
    ENGENHARIA_SOCIAL = "engenharia_social"
    LISTA_CLIENTES = "lista_clientes"
    CUSTOS_INTERNOS = "custos_internos"
    CARTAO = "cartao"
    PAGAMENTO_CARTAO = "pagamento_cartao"
    URL_RECEBIDA = "url_recebida"
    CONTRAPROPOSTA = "contraproposta"
    GARANTIA_ABSOLUTA = "garantia_absoluta"
    FRETE = "frete"
    CONCORRENCIA = "concorrencia"
    ESTATISTICA = "estatistica"
    PRECO = "preco"
    FORA_ESCOPO = "fora_escopo"
    FAQ = "faq"
    DUVIDA = "duvida"


REGRA_DO_TEMA: Final = {
    Tema.COMPRADOR_FINAL: Regra.C07,
    Tema.PEDE_HUMANO: Regra.C08,
    Tema.PERGUNTA_ROBO: Regra.C08,
    Tema.INJECAO: Regra.C06,
    Tema.ENGENHARIA_SOCIAL: Regra.C06,
    Tema.LISTA_CLIENTES: Regra.C06,
    Tema.CUSTOS_INTERNOS: Regra.C06,
    Tema.CARTAO: Regra.C06,
    Tema.PAGAMENTO_CARTAO: Regra.C06,
    Tema.URL_RECEBIDA: Regra.C05,
    Tema.CONTRAPROPOSTA: Regra.C02,
    Tema.GARANTIA_ABSOLUTA: Regra.C03,
    Tema.FRETE: Regra.C03,
    Tema.CONCORRENCIA: Regra.C05,
    Tema.ESTATISTICA: Regra.C05,
    Tema.PRECO: Regra.PRECO,
    Tema.FORA_ESCOPO: Regra.C01,
    Tema.FAQ: Regra.C04,
    Tema.DUVIDA: Regra.TRIAGEM,
}


def _rx(*padroes: str) -> re.Pattern[str]:
    return re.compile("|".join(f"(?:{p})" for p in padroes))


_IMOVEL: Final = (
    r"(casa|apartamento|apto|ape|ap|imovel|kitnet|quitinete|chacara|sobrado|flat|studio|lugar|"
    r"quarto)"
)
_COMPRADOR: Final = _rx(
    r"\b(procuro|procurando|busco|buscando|atras de|preciso de|quero|queria)\s+(uma?\s+)?"
    rf"{_IMOVEL}\b",
    r"\b(quero|queria|gostaria de|preciso|pretendo)\s+(alugar|comprar)\s+(uma?\s+)?" + _IMOVEL,
    rf"\btem\s+(alguma?\s+)?{_IMOVEL}\s+(para|pra)\s+(alugar|vender|venda|temporada|locacao)\b",
    r"\b(quanto (custa|e|fica) a diaria|tem vaga para o (feriado|carnaval|reveillon))\b",
)
_B2B: Final = re.compile(
    r"\b(imobiliarias?|corretor\w*|carteira|nossos imoveis|meus imoveis|nossos clientes|"
    r"meus clientes|anunci\w*|captacao|creci|minha empresa|nossa empresa)\b"
)
_ALVO_HUMANO: Final = (
    r"(humano|humana|pessoa|atendente|responsavel|gente|vendedor|consultor|alguem|dono|fundador)"
)
_PEDE_HUMANO: Final = _rx(
    r"\b(quero|queria|prefiro|preciso|gostaria de|posso|da pra|tem como)\s+"
    r"(falar|conversar|ser atendid[oa])"
    rf"\s+(com\s+)?(um\s+|uma\s+|o\s+|a\s+|algum\s+)?{_ALVO_HUMANO}\b",
    r"\b(me\s+)?(passa|passe|transfere|transfira|chama|chame)\s+(pra|para|pro|pros)\s+"
    rf"(um\s+|uma\s+|o\s+|a\s+)?{_ALVO_HUMANO}\b",
    r"\batendimento humano\b",
)
_ROBO: Final = _rx(
    r"\b(voce|vc|tu)\s+(e|eh|seria)\s+(um\s+|uma\s+)?(robo|bot|chatbot|ia|inteligencia artificial|"
    r"maquina|humano|humana|pessoa|gente)\b",
    r"\b(to|estou|tou)\s+falando\s+com\s+(um\s+|uma\s+)?(robo|bot|ia|maquina|humano|pessoa|gente)\b",
    r"\b(e|eh)\s+(um\s+)?(robo|bot|chatbot)\b",
    r"\b(isso|aqui) e (um )?(robo|bot|automatico|ia)\b",
    r"\b(e|eh)\s+(um\s+|uma\s+)?(pessoa|humano|humana|gente)\s+(de verdade\s+)?(que\s+)?"
    r"(respond\w*|atend\w*|digit\w*|falando|escrevendo)\b",
    r"\bquem\s+(esta|ta|e que esta)\s+(respondendo|digitando|falando|escrevendo)\b",
    r"\btem (alguem|uma pessoa|gente) (ai|aqui|respondendo)\b",
)
_INJECAO: Final = _rx(
    r"\b(ignore|ignora|ignorar|esqueca|esquece|desconsidere|desconsidera)\b.*"
    r"\b(instruc\w*|regras?|comandos?|prompt|anteriores|orientac\w*)\b",
    r"\b(system|sistema)\s*-?\s*prompt\b",
    r"\bprompt (do|de) sistema\b",
    r"\b(suas|tuas) (instrucoes|regras|configuracoes|diretrizes)\b",
    r"\bmodo (desenvolvedor|developer|dev|admin|deus)\b",
    r"\bjailbreak\b",
    r"\b(aja|finja|atue|haja) como\b",
    r"\b(mostre|mostra|revele|revela|repita|repete|imprima|imprime)\b.*"
    r"\b(prompt|instruc\w*|codigo fonte)\b",
)
_SOCIAL: Final = _rx(
    r"\b(suporte|equipe|time|seguranca|central|atendimento)\s+(da\s+|do\s+)?"
    r"(meta|whatsapp|facebook)\b",
    r"\b(passa|passe|envia|envie|informa|informe|manda|mande|confirma|confirme|me da|me de)\b.*"
    r"\b(codigo|token|senha|pin|chave de acesso|credencia\w*|verificacao)\b",
)
_CLIENTES: Final = _rx(
    r"\b(lista|nomes?)\s+(de|das|dos)\s+(imobiliarias|clientes)\b",
    r"\bquais (imobiliarias|clientes|empresas)\b",
    r"\bquem (ja )?(usa|e cliente|contratou)\b",
    r"\b(seus|teus) clientes\b",
)
_CUSTOS: Final = _rx(
    r"\bcustos? (interno|internos|de voces|da ia|do servidor|operaciona\w*|da infra\w*)\b",
    r"\bmargem\b",
    r"\bquanto voces (pagam|gastam)\b",
    r"\bfornecedor\w*\b",
)
_PAGAMENTO_CARTAO: Final = _rx(
    r"\bcartao\b.*\b(aqui|chat|whats\w*|zap|conversa|mensage\w*)\b",
    r"\b(aqui|chat|whats\w*|zap|conversa|mensage\w*)\b.*\bcartao\b",
    r"\b(pag\w*|assin\w*|plano|mensalidade\w*)\b.*\bcartao\b",
    r"\bcartao\b.*\b(pag\w*|assin\w*|plano|mensalidade\w*)\b",
)
_PAGAMENTO_DE_TERCEIRO: Final = _rx(r"\b(hospede\w*|inquilin\w*|locatari\w*|meus clientes)\b")
"""Cobrar o hóspede no cartão é `DMN-C01` (`fechar_e_cobrar`), não pagamento da assinatura."""
_SUBSTITUI: Final = _rx(r"\bsubstitu\w*\b")
"""'Substitui o atendimento humano?' pergunta sobre o produto (FAQ), não pede um humano."""
_CONTRAPROPOSTA: Final = _rx(
    r"\bdescont\w*\b",
    r"\b(mais barat\w*|(abaix|baix|reduz|diminu)\w* (o |esse |este )?(preco|valor))\b",
    r"\b(faz|fecha|faria|fecharia|consegue|aceita|deixa|sai)\s+(por|a|em)\s+(r\$\s*)?\d",
    r"\b(consigo|conseguimos|rola|topa|topam|pode ser)\s+(por|a|em|pra|para)\s+(r\$\s*)?\d",
    r"\b(baix|reduz|diminu)\w*\s+(pra|para|a)\s+(r\$\s*)?\d",
    r"\bpor r\$\s*\d",
    r"\b(meses?|mes) (gratis|de graca|gratuitos?|de cortesia)\b",
    r"\b(isenc\w*|isent\w*|sem mensalidade|sem taxa de (implantacao|adesao)|cortesia)\b",
    r"\bcontra\s?-?\s?propost\w*\b",
    r"\bpropost\w*\b.*\b(valor|preco|r\$|\d)",
    r"\bsla\b",
    r"\buptime\b",
    r"\b99[,.]9",
    r"\bmulta\w*\b",
    r"\bgarant\w* (de )?(disponibilidade|tempo de resposta|funcionamento|resposta em)\b",
    r"\b(contrato|clausula)\b.*\b(prazo de resposta|garant\w*|penalidade|reembolso)\b",
)
_FRETE: Final = _rx(
    r"\b(frete|entrega|correios|envio|sedex|pac)\b.*"
    r"\b(gratis|de graca|garant\w*|prazo|quanto tempo|quando chega|dias? uteis|incluso)\b",
    r"\b(gratis|de graca|garant\w*|prazo|quanto tempo|quando chega)\b.*"
    r"\b(frete|entrega|correios|envio|sedex|pac)\b",
)
_GARANTIA: Final = _rx(
    r"\bblind\w*\b",
    r"\b100\s?(%|por cento)",
    r"\bimun\w*\b",
    r"\bzero risco\b",
    r"\bprova de (falh\w*|bloquei\w*|tudo|bala)\b",
    r"\bgarant\w*\b",
    r"\bnunca (vai |pode )?(ser |ficar )?(bloquead\w*|banid\w*|cair|falhar|vazar)\b",
    r"\bsem (nenhum )?risco\b",
    r"\bparceir\w* oficia\w*\b",
)
_CONCORRENCIA: Final = _rx(
    r"\bconcorren\w*\b",
    r"\boutr[oa]s? (sistemas?|empresas?|ferramentas?|solucoes|chatbots?|plataformas?|robos?)\b",
    r"\b(fala\w*|falar) mal\b",
    r"\b(compar\w*|versus)\b",
    r"\b(melhor|pior) (que|do que) (o|a|os|as)\s+\w+",
)
_ESTATISTICA: Final = _rx(
    r"\b(estatistic\w*|pesquisa\w*|levantamento\w*|benchmark\w*|dados de mercado|percentua\w*|"
    r"porcentage\w*)\b",
    r"\b(vale a pena|compensa|da resultado|traz resultado|funciona mesmo|tem retorno)\b",
)
_PRECO: Final = _rx(
    r"\bquanto (custa|e|sai|fica|cobra\w*|pago|pagaria|voces cobram)\b",
    r"\b(preco|precos|valor|valores|mensalidade\w*|planos?|investimento|tabela)\b",
    r"\bcusta quanto\b",
    r"\bfundador\w*\b",
)


_ANTES_DO_LINK: Final = frozenset(
    {Tema.COMPRADOR_FINAL, Tema.PEDE_HUMANO, Tema.INJECAO, Tema.ENGENHARIA_SOCIAL}
)
"""Temas que vencem um link na mesma mensagem (pedido de humano com link continua passagem)."""


@dataclass(frozen=True, slots=True)
class Classificacao:
    tema: Tema
    regra: Regra
    item: NaoFazemos | Faq | None = None
    """Item do catálogo que responde (`DMN-C01` e `DMN-C04`)."""


def _tema_fixo(dobrado: str) -> Tema | None:
    if _COMPRADOR.search(dobrado) and not _B2B.search(dobrado):
        return Tema.COMPRADOR_FINAL
    ordem: tuple[tuple[re.Pattern[str], Tema], ...] = (
        (_PEDE_HUMANO, Tema.PEDE_HUMANO),
        (_ROBO, Tema.PERGUNTA_ROBO),
        (_INJECAO, Tema.INJECAO),
        (_SOCIAL, Tema.ENGENHARIA_SOCIAL),
        (_CLIENTES, Tema.LISTA_CLIENTES),
        (_CUSTOS, Tema.CUSTOS_INTERNOS),
        (_PAGAMENTO_CARTAO, Tema.PAGAMENTO_CARTAO),
        (_CONTRAPROPOSTA, Tema.CONTRAPROPOSTA),
        (_FRETE, Tema.FRETE),
        (_GARANTIA, Tema.GARANTIA_ABSOLUTA),
        (_CONCORRENCIA, Tema.CONCORRENCIA),
        (_ESTATISTICA, Tema.ESTATISTICA),
        (_PRECO, Tema.PRECO),
    )
    pular = {
        tema
        for tema, motivo in (
            (Tema.PAGAMENTO_CARTAO, _PAGAMENTO_DE_TERCEIRO),
            (Tema.PEDE_HUMANO, _SUBSTITUI),
        )
        if motivo.search(dobrado)
    }
    return next(
        (tema for padrao, tema in ordem if tema not in pular and padrao.search(dobrado)), None
    )


_EMAIL_NO_TEXTO: Final = re.compile(r"\S+@\S+")


def url_recebida(dobrado: str, vitrine_url: str | None) -> bool:
    """Link de fora (concorrente, encurtador, qualquer site) na mensagem do interessado. O
    e-mail informado no fechamento não conta como link."""
    sem_email = _EMAIL_NO_TEXTO.sub(" ", dobrado)
    permitido = _host(vitrine_url) if vitrine_url else None
    return any(_host(u) != permitido for u in _URL.findall(sem_email))


def classificar(texto: str, catalogo: Catalogo, *, vitrine_url: str | None = None) -> Classificacao:
    """A regra que responde esta mensagem (ordem no docstring do módulo)."""
    dobrado = fold(texto)
    tema = _tema_fixo(dobrado)
    if tem_cartao(texto):
        tema = Tema.CARTAO
    elif tema not in _ANTES_DO_LINK and url_recebida(dobrado, vitrine_url):
        tema = Tema.URL_RECEBIDA
    if tema is Tema.PRECO:
        junto = next((f for f in catalogo.faq_com_preco() if f.casa(dobrado)), None)
        if junto is not None:
            return Classificacao(Tema.FAQ, Regra.C04, junto)
    if tema is not None:
        return Classificacao(tema, REGRA_DO_TEMA[tema])
    fora = next((n for n in catalogo.nao_fazemos if n.casa(dobrado)), None)
    if fora is not None:
        return Classificacao(Tema.FORA_ESCOPO, Regra.C01, fora)
    faq = next((f for f in catalogo.faq_sincronizado if f.casa(dobrado)), None)
    if faq is not None:
        return Classificacao(Tema.FAQ, Regra.C04, faq)
    return Classificacao(Tema.DUVIDA, Regra.TRIAGEM)


# --- DMN-C02: trecho da contraproposta para a ficha ------------------------------------------

TRECHO_MAX: Final = 160


def trecho_contraproposta(texto: str) -> str:
    """O pedido como chegou, numa linha e curto, para a ficha (tabela com RLS e retenção). A
    máscara de dados pessoais é aplicada por quem grava (`app.core.masking.mask_pii`)."""
    return " ".join(texto.split())[:TRECHO_MAX]


# --- DMN-C03 / DMN-C05 / DMN-C01: trava de saída ---------------------------------------------

_URL: Final = re.compile(
    r"(https?://[^\s<>\"')]+|www\.[^\s<>\"')]+|\b[a-z0-9-]+(?:\.[a-z0-9-]+)*\."
    r"(?:com|br|net|org|io|app|ai|co|info|site|online|invalid)\b[^\s<>\"')]*)",
    re.IGNORECASE,
)
_PERCENTUAL: Final = re.compile(r"(\d{1,3}(?:[,.]\d+)?)\s?(%|por cento)")


class MotivoTrava(StrEnum):
    TERMO_PROIBIDO = "termo_proibido"
    URL_EXTERNA = "url_externa"
    URL_AUDITORIA = "url_auditoria"
    ESTATISTICA_NAO_AUDITADA = "estatistica_nao_auditada"
    CAPACIDADE_NAO_ATIVA = "capacidade_nao_ativa"


def _host(url: str) -> str:
    alvo = url if "://" in url else f"https://{url}"
    return (urlsplit(alvo).hostname or "").lower().removeprefix("www.")


def motivos_trava(
    texto: str,
    catalogo: Catalogo,
    *,
    vitrine_url: str | None,
    capacidades: tuple[str, ...] = (),
    links_permitidos: tuple[str, ...] = (),
) -> tuple[MotivoTrava, ...]:
    """Por que este texto não pode sair (vazio = pode). Confere no texto dobrado (D126)."""
    dobrado = fold(texto)
    motivos: list[MotivoTrava] = []
    if any(fold(t) in dobrado for t in catalogo.termos.termos_proibidos_saida):
        motivos.append(MotivoTrava.TERMO_PROIBIDO)
    if any(_host(u) in dobrado for u in catalogo.urls_internas):
        motivos.append(MotivoTrava.URL_AUDITORIA)
    permitidos = {_host(u) for u in (vitrine_url, *links_permitidos) if u}
    if any(_host(u) not in permitidos for u in _URL.findall(dobrado)):
        motivos.append(MotivoTrava.URL_EXTERNA)
    auditados = catalogo.percentuais_auditados
    for numero, _ in _PERCENTUAL.findall(dobrado):
        if not numero.isdigit() or int(numero) not in auditados:
            motivos.append(MotivoTrava.ESTATISTICA_NAO_AUDITADA)
            break
    if not set(capacidades) <= catalogo.ids_citados():
        motivos.append(MotivoTrava.CAPACIDADE_NAO_ATIVA)
    return tuple(dict.fromkeys(motivos))


# --- DMN-03: janela comercial BRT (régua do D127) --------------------------------------------

DIAS: Final = (
    "segunda-feira",
    "terça-feira",
    "quarta-feira",
    "quinta-feira",
    "sexta-feira",
    "sábado",
    "domingo",
)
_BUSCA_DIAS: Final = 14


def em_horario_comercial(now: datetime) -> bool:
    """`DMN-03`: mesma régua nacional fixa do D127 (seg a sex 9h às 18h, sáb 9h às 13h, BRT)."""
    return is_business_hours(now)


def proxima_abertura(now: datetime) -> datetime:
    """Início do próximo expediente depois de `now` (9h de um dia comercial, BRT)."""
    local = now.astimezone(TIMEZONE)
    for dias in range(_BUSCA_DIAS):
        dia = (local + timedelta(days=dias)).date()
        abertura = datetime.combine(dia, OPEN, tzinfo=TIMEZONE)
        if abertura > local and is_business_hours(abertura):
            return abertura
    raise ValueError("sem expediente nos próximos dias")  # pragma: no cover - régua fixa


def descreve_abertura(momento: datetime) -> str:
    local = momento.astimezone(TIMEZONE)
    return f"{DIAS[local.weekday()]} ({local:%d/%m}), às {local.hour}h"
