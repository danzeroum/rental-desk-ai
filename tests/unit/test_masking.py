import re
import time

import pytest

from app.core.masking import mask_pii, mask_structured, strip_forward_stamps


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("meu cpf é 123.456.789-09", "meu cpf é [CPF]"),
        ("cpf 12345678909 ok", "cpf [CPF] ok"),
        ("cnpj 12.345.678/0001-95", "cnpj [CNPJ]"),
        ("cartão 4111 1111 1111 1111 validade", "cartão [CARTAO] validade"),
        ("cartão 4111-1111-1111-1111", "cartão [CARTAO]"),
        ("cartão 4111111111111111", "cartão [CARTAO]"),
        ("mande para joao.silva+viagem@exemplo.com.br", "mande para [EMAIL]"),
        ("pix 123e4567-e89b-12d3-a456-426614174000", "pix [CHAVE_PIX]"),
        ("me liga (11) 98765-4321", "me liga [TELEFONE]"),
        ("whats +55 11 98765-4321", "whats [TELEFONE]"),
        ("whats 5511987654321", "whats [TELEFONE]"),
        ("fixo 11 3456-7890", "fixo [TELEFONE]"),
    ],
)
def test_masks_personal_data(raw: str, expected: str) -> None:
    assert mask_pii(raw) == expected


@pytest.mark.parametrize(
    "text",
    [
        "Casa para 12 pessoas de 28/12 a 02/01",
        "CASA12 28/12-02/01",
        "orçamento de R$ 40.000,00",
        "pagamos 2000 reais",
        "check-in às 14h, 3 quartos, 2 suítes",
        "ano 2026",
    ],
)
def test_keeps_business_data(text: str) -> None:
    assert mask_pii(text) == text


def test_empty_string() -> None:
    assert mask_pii("") == ""


def test_multiple_items_in_one_text() -> None:
    text = "cpf 123.456.789-09 e email a@b.co"
    assert mask_pii(text) == "cpf [CPF] e email [EMAIL]"


def test_structured_keeps_ids_and_dates_but_masks_free_text() -> None:
    uid = "0ab2b2f0-c19a-4ea4-990d-cebde3bb8922"
    payload = {
        "user_id": uid, "approved_by": uid, "inbound_message_ids": [uid], "at": "2026-11-24",
        "text": "Meu e-mail é ana@x.com e o CPF 123.456.789-09",
        "nested": {"snapshot_id": uid, "obs": f"chave {uid}"},
    }  # fmt: skip
    masked = mask_structured(payload)
    assert masked["user_id"] == uid and masked["approved_by"] == uid
    assert masked["inbound_message_ids"] == [uid] and masked["nested"]["snapshot_id"] == uid
    assert "ana@x.com" not in masked["text"] and "123.456.789-09" not in masked["text"]
    assert masked["nested"]["obs"] == "chave [CHAVE_PIX]"  # em texto livre, continua mascarado


@pytest.mark.parametrize(
    "raw",
    [
        "https://wa.me/1133334444",
        "https://wa.me/11987654321",
        "https://x.com/tel/98765-4321",
        "https://x.com/t/987654321?ref=site",
        "wa.me/5511987654321",
        "https://api.whatsapp.com/send?phone=11987654321&text=oi",
    ],
)
def test_phone_inside_a_link_never_survives(raw: str) -> None:
    """D107: o telefone dentro de um link (wa.me, ?phone=, caminho) sai mascarado, com ou sem
    DDI e DDD; nenhum trecho de 8 ou mais dígitos fica no link."""
    masked = mask_pii(f"me chama em {raw} por favor")
    assert re.search(r"\d(?:[\d.\-()]*\d){7,}", masked) is None, masked
    assert masked.startswith("me chama em ") and masked.endswith(" por favor")


def test_link_without_phone_is_kept() -> None:
    text = "veja https://imob.com.br/imovel/CASA01?foto=2 de 15/12/2026"
    assert mask_pii(text) == text


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("[15/12 10:32] Maria: Quero casa para 8", "Quero casa para 8"),
        ("[15/12/2026, 10:32] João da Silva: oi", "oi"),
        ("[10:32, 15/12/2026] Ana Paula: tudo bem?", "tudo bem?"),
        ("[15/12 10:32:05] Maria: oi", "oi"),
        ("[15/12 10:32] Maria: oi\n[15/12 10:33] Maria: somos 6", "oi\nsomos 6"),
        ("  [3/1 9:05] Zé: casa", "casa"),
    ],
)
def test_forwarded_stamp_with_third_party_name_never_reaches_the_ai(
    raw: str, expected: str
) -> None:
    """Mensagem encaminhada traz o nome de outra pessoa e a hora da conversa original: nenhum
    dos dois é pedido do cliente (LGPD: nome de terceiro não vai à IA nem aos logs)."""
    assert strip_forward_stamps(raw) == expected
    assert mask_pii(raw) == expected


@pytest.mark.parametrize(
    "text",
    [
        "[nota] Quero casa",
        "Maria: quero casa",
        "Quero de 10/12 a 15/12 [urgente]",
        "Chego 15/12 10:32 Maria: ok",
    ],
)
def test_text_without_forward_stamp_is_kept(text: str) -> None:
    assert strip_forward_stamps(text) == text


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("contato: ana.souza+reserva@exemplo.com.br.", "contato: [EMAIL]."),
        ("x.ana@exemplo.com e b-c@d.org", "[EMAIL] e [EMAIL]"),
    ],
)
def test_email_matches_from_the_start_of_the_word(raw: str, expected: str) -> None:
    assert mask_pii(raw) == expected


def test_email_regex_is_linear_on_huge_words() -> None:
    """D138: sem o lookbehind, uma "palavra" de 20 mil letras sem @ custava tempo quadrático
    (centenas de ms por mensagem; ReDoS barato). Com ele, é linear."""
    huge = "a" * 20_000
    start = time.perf_counter()
    assert mask_pii(huge) == huge
    assert time.perf_counter() - start < 0.1
