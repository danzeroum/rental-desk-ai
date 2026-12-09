"""Regras puras do chat do site (D082): chave, origens autorizadas, sessão e texto."""

from __future__ import annotations

import pytest

from app.domain import webchat


def test_key_and_session_formats() -> None:
    key = webchat.new_key()
    assert key.startswith("wc_") and webchat.valid_key(key)
    assert not webchat.valid_key("wc_curta") and not webchat.valid_key("../wc_" + "a" * 30)
    token = webchat.new_session_token()
    assert webchat.valid_session(token) and not webchat.valid_session(None)
    assert not webchat.valid_session("curto") and not webchat.valid_session("a" * 31 + "!")


def test_visitor_id_is_a_hash_never_the_token() -> None:
    token = webchat.new_session_token()
    visitor = webchat.visitor_id(token)
    assert len(visitor) == 64 and token not in visitor
    assert visitor == webchat.visitor_id(token) != webchat.visitor_id(token + "x")
    assert webchat.subject_code(visitor) == f"site:{visitor[:12]}"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("https://www.Rita.com.br", "https://www.rita.com.br"),
        ("www.rita.com.br", "https://www.rita.com.br"),
        ("https://rita.com.br/", "https://rita.com.br"),
        ("https://rita.com.br:8443", "https://rita.com.br:8443"),
        ("  https://assistentecerto.com  ", "https://assistentecerto.com"),
    ],
)
def test_normalize_origin(raw: str, expected: str) -> None:
    assert webchat.normalize_origin(raw, allow_local=False) == expected


@pytest.mark.parametrize(
    ("raw", "fragment"),
    [
        ("http://rita.com.br", "HTTPS"),
        ("https://rita.com.br/contato", "sem página"),
        ("https://rita.com.br?x=1", "sem página"),
        ("https://user:senha@rita.com.br", "não é um endereço"),
        ("https://intranet", "não parece um domínio"),
        ("http://localhost:8000", "HTTPS"),
        ("https://localhost", "ambiente de teste"),
    ],
)
def test_normalize_origin_refuses(raw: str, fragment: str) -> None:
    with pytest.raises(webchat.OriginError, match=fragment):
        webchat.normalize_origin(raw, allow_local=False)


def test_localhost_only_outside_production() -> None:
    assert webchat.normalize_origin("http://localhost:8000", allow_local=True) == (
        "http://localhost:8000"
    )
    with pytest.raises(webchat.OriginError):
        webchat.normalize_origin("http://exemplo.com.br", allow_local=True)


def test_parse_origins_dedupes_and_limits() -> None:
    raw = "https://rita.com.br\nhttps://RITA.com.br/, www.rita.com.br;  "
    assert webchat.parse_origins(raw, allow_local=False) == [
        "https://rita.com.br",
        "https://www.rita.com.br",
    ]
    assert webchat.parse_origins("", allow_local=False) == []
    many = " ".join(f"https://s{i}.com.br" for i in range(webchat.MAX_ORIGINS + 1))
    with pytest.raises(webchat.OriginError, match="no máximo"):
        webchat.parse_origins(many, allow_local=False)


def test_origin_allowed_is_exact() -> None:
    allowed = ["https://rita.com.br"]
    assert webchat.origin_allowed("https://rita.com.br", allowed)
    assert webchat.origin_allowed("https://RITA.com.br/", allowed)
    assert not webchat.origin_allowed("https://rita.com.br.golpe.com", allowed)
    assert not webchat.origin_allowed("http://rita.com.br", allowed)
    assert not webchat.origin_allowed(None, allowed)
    assert not webchat.origin_allowed("null", allowed)


def test_clean_text_strips_controls_and_cuts() -> None:
    assert webchat.clean_text("  oi\x00\u200b tudo\tbem?\n\n\n\nsim  ") == "oi tudo bem?\n\nsim"
    assert webchat.clean_text("\x07\x1b") == ""
    assert webchat.clean_text("linha 1\r\nlinha 2") == "linha 1\nlinha 2"
    assert len(webchat.clean_text("a" * 5000)) == webchat.MAX_TEXT_CHARS


def test_embed_snippet() -> None:
    snippet = webchat.embed_snippet("https://assistentecerto.com/static/webchat.js", "wc_x")
    assert snippet == (
        '<script src="https://assistentecerto.com/static/webchat.js" data-canal="wc_x" '
        "defer></script>"
    )
