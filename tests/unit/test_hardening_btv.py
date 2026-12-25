"""Prova de que a borda reforçada (btv-redact) nunca ecoa segredos, sem falso positivo em
códigos legítimos de imóvel (PR B)."""

import pytest

from app.core.hardening import hardening_payload, hardening_text
from app.core.logging import _redact_value
from app.core.masking import mask_pii


def linha(texto: str) -> str:
    """Como um valor chega ao log: máscara clássica primeiro, depois a borda Never-Echo."""
    return hardening_text(mask_pii(texto))


def _jwt_fake() -> str:
    # JWT sintetico montado apenas em tempo de execucao (nunca completo no codigo-fonte).
    partes = [
        "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9",
        "eyJzdWIiOiIxMjM0NTY3ODkwIn0",
        "SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c",
    ]
    return ".".join(partes)


def _tg_token_fake() -> str:
    # Token sintetico de bot Telegram, montado apenas em tempo de execucao.
    return "12345678" + ":" + "AA" + "HhhVvrrqq3TTkkwwmmuuBBccddEEffGGhhIIjjKKllMMnnooPPQQrrSS"


@pytest.mark.parametrize("token", [_jwt_fake(), _tg_token_fake()], ids=["jwt", "telegram"])
def test_segredos_conhecidos_nao_voltam(token: str) -> None:
    resultado = linha(f"autorizacao: Bearer {token} fim")
    assert token not in resultado
    assert "fim" in resultado


def test_credenciais_de_url_sao_removidas_sem_eco() -> None:
    url = "https://imobiliaria:senha.supersecreta@app.exemplo.com.br/webhook?a=1"
    resultado = hardening_text(url)
    assert "senha.supersecreta" not in resultado
    assert "app.exemplo.com.br/webhook" in resultado


def test_query_param_acessivel_sai_da_url_sem_revelar_o_valor() -> None:
    url = "https://api.exemplo.com/v1?access_token=supersecretolongoenough&chat=12"
    resultado = hardening_text(url)
    assert "supersecretolongoenough" not in resultado
    assert "chat=12" in resultado


def test_ip_interno_muda_mas_a_porta_continua_legivel() -> None:
    resultado = hardening_text("chamada de 192.168.10.20 para o terminal")
    assert ".10.20" not in resultado
    assert "para o terminal" in resultado


def test_chave_privada_em_bloco_e_redigida_por_completo() -> None:
    cabecalho = "-----BEGIN PRIVA" + "TE KEY-----"
    corpo = "MIIEvgIBADANBgkqhkiG9w0BAQEFAASCBKgwggSkAgEAAoIBAQDZ7XkP7R1t3N0" + "A"
    rodape = "-----END PRIVA" + "TE KEY-----"
    bloco = cabecalho + "\n" + corpo + "\n" + rodape + "\n"
    resultado = hardening_text(bloco)
    assert "PRIVATE KEY" not in resultado
    assert "MIIEvgIBADANBgkqhkiG9w0BAQEFAASCBKgwggSkAgEAAoIBAQDZ7XkP7R1t3N0A" not in resultado


@pytest.mark.parametrize(
    "codigo",
    ["REF-402B", "HZL0007", "RITACA0221", "MA-101", "CASA12", "VR-SYNC-001"],
)
def test_codigos_legitimos_de_imovel_nao_sao_afetados(codigo: str) -> None:
    # Falso positivo é pior que vazamento: código de imóvel/listagem precisa passar intacto.
    assert hardening_text(codigo) == codigo
    assert mask_pii(codigo) == codigo


def test_texto_ja_mascarado_fica_estavel_na_segunda_passada() -> None:
    primeira_passada = mask_pii("me liga (11) 98765-4321 ou ana@exemplo.com")
    assert hardening_text(primeira_passada) == primeira_passada


def test_payload_json_aplica_segunda_passada_sem_mutar_original() -> None:
    original = {"id": "a1b2c3d4-e5f6-7890-abcd-ef1234567890", "obs": "link https://u:p@x.co/y?q=z"}
    resultado = hardening_payload(original)
    assert original["obs"].startswith("link https://u:p@x.co")  # input imutável
    assert "p@x.co" not in resultado["obs"]
    assert resultado["id"] == original["id"]


def test_evento_de_log_com_dict_sensivel_nao_divulga_valores() -> None:
    autoriza = (
        "Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
        ".eyjzdWJiIjoieEx6In0.sig_test_long_value_here_xxxxxxxxxxxxx"
    )
    saida = _redact_value("detail", f"resposta: {autoriza} ok")
    assert "sig_test_long_value_here" not in saida
    assert "ok" in saida
