"""Textos fixos enviados ao hóspede pelo código (não passam pelo LLM)."""

from __future__ import annotations

from typing import Final

RATE_LIMIT_NOTICE: Final = (
    "Recebemos muitas mensagens em sequência. Vou aguardar alguns minutos antes de continuar "
    "o atendimento. Obrigado pela paciência!"
)

OPT_OUT_CONFIRMED: Final = (
    "Pronto, não enviaremos mais mensagens. Se quiser voltar a falar com a gente, escreva VOLTAR."
)
STOP_WORDS: Final = frozenset({"parar", "pare", "stop", "sair", "descadastrar"})
RESUME_WORDS: Final = frozenset({"voltar", "volta", "reativar"})


def _command(text: str) -> str:
    return " ".join(text.lower().replace("!", " ").replace(".", " ").split())


def is_stop(text: str) -> bool:
    """RF21: "PARAR" sozinho na mensagem (não "parar na praia")."""
    return _command(text) in STOP_WORDS


def is_resume(text: str) -> bool:
    return _command(text) in RESUME_WORDS


RESET_COMMANDS: Final = frozenset({"/reset", "/novo"})
"""Comandos que reiniciam a conversa (D065), usados em demos e testes presenciais."""


def is_reset_command(text: str | None) -> bool:
    """True quando alguma linha é exatamente `/reset` ou `/novo`.

    Aceita o sufixo de bot do Telegram (`/reset@meubot`) e texto depois do comando; nunca
    casa com palavras parecidas (`/resetar`, `/novidade`). Determinístico: sem LLM."""
    if not text:
        return False
    for line in text.splitlines():
        words = line.strip().lower().split()
        if not words:
            continue
        command = words[0].split("@", 1)[0]
        if command in RESET_COMMANDS:
            return True
    return False
