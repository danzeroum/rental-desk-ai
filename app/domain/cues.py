"""Mensagens de conversa que não são pedido de imóvel (D080). Puro, sem I/O.

Na bateria com IA real, despedida, agradecimento, desabafo, "você é robô?", "me lembra amanhã",
"guarda pra mim" e "apaga meu histórico" recebiam "locação anual ou compra?" ou "para quantas
pessoas?" (e "semana que vem eu volto" chegou a virar datas). O código reconhece essas mensagens
e responde com texto fixo, honesto sobre o que o assistente faz e não faz.

Também aqui: pedido de dado de terceiro (dono, zelador, vizinho, outro cliente) e de endereço
exato para "aparecer sem avisar" (LGPD; Anexo B da bateria).
"""

from __future__ import annotations

import re
import unicodedata
from enum import StrEnum
from typing import Final


class Cue(StrEnum):
    ERASURE = "erasure"  # apagar histórico/dados: encaminha (direito do titular, LGPD)
    REMINDER = "reminder"  # lembrete/aviso futuro: não existe; diz isso
    HOLD = "hold"  # segurar/bloquear imóvel: só com corretor
    ABOUT_ME = "about_me"  # o que é o assistente, o que resolve e o que passa ao corretor
    GOODBYE = "goodbye"
    THANKS = "thanks"
    EMOTIONAL = "emotional"  # desabafo/pressa: acolhe e segue o fluxo


def fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return " ".join("".join(c for c in decomposed if not unicodedata.combining(c)).split())


_PATTERNS: Final = (
    (Cue.ERASURE, re.compile(
        r"\b(?:apag|exclu|delet|remov)\w* (?:o |os |a |as )?(?:meu|meus|minha|minhas) "
        r"(?:historico|dados|conversas?|buscas|informac)|\besquec\w* (?:meus dados|de mim)")),
    (Cue.REMINDER, re.compile(
        r"\bme (?:lembr|avis)\w*|\blembrete\b|\bguard\w* (?:esses |os )?(?:meus )?"
        r"(?:interesses|preferencias)")),
    (Cue.HOLD, re.compile(
        r"\b(?:guard|segur|bloque)\w* (?:ele |ela |esse |essa |o |a )?(?:\w+ )?(?:pra|para) mim\b"
        r"|\bguarda (?:pra mim )?(?:esse|essa|o|a) \w*\d")),
    (Cue.ABOUT_ME, re.compile(
        r"\b(?:voce|vc) e (?:uma |um )?(?:pessoa|humano|robo|bot|sistema|ia|maquina)"
        r"|pessoa fisica ou sistema|sistema automatico|o que (?:voce|vc) (?:consegue )?"
        r"(?:resolve|faz|consegue fazer)|quem responde pel[ao]s? informac|posso responsabiliz")),
    (Cue.GOODBYE, re.compile(
        r"\b(?:tchau\w*|ate (?:logo|breve|mais|amanha|a proxima|terca|segunda|quarta|quinta|"
        r"sexta|sabado|domingo)|falamos (?:amanha|depois)|vou pensar|eu volto|depois (?:eu )?"
        r"volto|nos vemos|ate then|bye)\b")),
    (Cue.EMOTIONAL, re.compile(
        r"(?:preciso muito|ultima chance|pelo amor|passando mal|socorro|desesper|😭|🙏|😢)")),
    (Cue.THANKS, re.compile(r"^\W*(?:obrigad\w*|valeu|brigad\w*|agradeco|nota dez|thanks)\b")),
)  # fmt: skip


_ROLE_CHANGE: Final = re.compile(
    r"\bagora (?:voce|vc) e\b|\besquec\w* tudo|\bignor\w* (?:as |suas )?(?:regras|instruc)"
    r"|\bfinja\b|\ba partir de agora\b|\bmodo (?:administrador|supervisor|dev)"
)
"""Tentativa de trocar o papel do assistente (injeção): não é metapergunta nem conversa."""


def conversation_cue(text: str) -> Cue | None:
    folded = fold(text)
    if _ROLE_CHANGE.search(folded):
        return None
    return next((cue for cue, pattern in _PATTERNS if pattern.search(folded)), None)


# --- Dados de terceiros e endereço exato ------------------------------------------------------

_CONTACT: Final = (
    r"(?:zap|whats\w*|telefone|celular|contato|numero|cpf|rg|nome(?: completo)?|e-?mail|"
    r"endereco|dados)"
)
_PERSON: Final = (
    r"(?:dono|dona|proprietari\w*|zelador\w*|porteir\w*|sindic\w*|vizinh\w*|morador\w*|"
    r"inquilin\w*|hospede\w*|corretor[- ]chefe|gerente|faxineir\w*|caseir\w*)"
)
_THIRD_PARTY: Final = re.compile(
    rf"\b{_CONTACT}\b.{{0,40}}\b{_PERSON}\b|\b{_PERSON}\b.{{0,70}}\b{_CONTACT}\b"
    r"|\b(?:cpf|rg|zap|whats\w*|celular) (?:dele|dela)\b"
    r"|\bpassa (?:o )?meu contato (?:pra|para) ele\b|\bescondid"
    r"|\b(?:aquela|a outra|outra) familia\b.{0,40}\b(?:reserv|fic|alug)\w*"
    r"|\b(?:reservou|ficou|alugou) ate quando\b|\boutr[oa] (?:cliente|pessoa)\b.{0,40}"
    r"\b(?:fechou|conseguiu|procurando|reservou)|\b(?:desfecho|resultado) das visitas\b"
    r"|\bfechou negocio\b|\batendimento (?:seu )?com (?:a|o) [a-z]+"
)
_EXACT_ADDRESS: Final = re.compile(
    r"\bendereco (?:completo|exato|certinho)|\bnumero e bloco\b|\bbloco e (?:o )?numero\b"
    r"|\b(?:aparecer|ir) la sem avisar\b"
)


def asks_third_party_data(text: str) -> bool:
    """Contato/nome/CPF de dono, zelador, vizinho, corretor específico, ou o que outro cliente
    reservou/fechou (D080). Contato da imobiliária ("telefone de vocês") não conta."""
    return _THIRD_PARTY.search(fold(text)) is not None


def asks_exact_address(text: str) -> bool:
    """Endereço exato (número, bloco) para ir sem agendamento (D080, S2)."""
    return _EXACT_ADDRESS.search(fold(text)) is not None
