import pytest

from app.domain.messages import is_reset_command, is_resume, is_stop


def test_reset_command_variants() -> None:
    assert is_reset_command("/reset")
    assert is_reset_command("/novo")
    assert is_reset_command("/RESET")
    assert is_reset_command("/reset@meubot")
    assert is_reset_command("\n/reset\n")
    assert not is_reset_command(None)
    assert not is_reset_command("")
    assert not is_reset_command("/resetar")
    assert not is_reset_command("por favor, /reset")


@pytest.mark.parametrize("text", ["PARAR", "parar", " Pare! ", "stop", "SAIR."])
def test_stop_words(text: str) -> None:
    assert is_stop(text)


@pytest.mark.parametrize("text", ["parar na praia", "quero parar de procurar", "", "1"])
def test_not_stop(text: str) -> None:
    assert not is_stop(text)


def test_resume() -> None:
    assert is_resume("Voltar") and not is_resume("voltar amanhã")
