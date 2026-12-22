"""Kit Físico (D131): lote vetorial de adesivos com sangria, romaneio A4 e trava D101."""

from __future__ import annotations

import re
from dataclasses import replace

import pytest

from app.domain import kit_fisico as kf
from app.domain import sharing
from app.domain.catalog import PropertyData
from app.domain.divulgacao import Agency, PrivateLeakError
from tests.unit.test_divulgacao import ALL, MARE, season

PREFIXO = "K3F9A2"
CAB = kf.CabecalhoRomaneio(imobiliaria=MARE.name, lote="K3F9A2", gerado_em="21/12/2026")
PRIVADOS = ("Rua Privada", "999", "11260", "11260-999", "Avenida Sigilosa")


def _itens(*props: PropertyData) -> list[tuple[sharing.PublicListing, PropertyData]]:
    return [(sharing.public_listing(p, ALL, region="Litoral Norte"), p) for p in props]


def _lote(n: int = 2) -> list[kf.Adesivo]:
    props = [season(code=f"MA-{100 + i}") for i in range(n)]
    return kf.adesivos_do_lote(_itens(*props), MARE, PREFIXO)


def _caixas(pdf: bytes) -> list[tuple[str, list[float]]]:
    return [
        (nome.decode(), [float(v) for v in valores.split()])
        for nome, valores in re.findall(rb"/(MediaBox|TrimBox|BleedBox) \[([^\]]+)\]", pdf)
    ]


def test_lote_tem_um_adesivo_por_imovel_com_qr_de_placa() -> None:
    lote = _lote(3)
    assert [a.codigo for a in lote] == ["K3F9A2-001", "K3F9A2-002", "K3F9A2-003"]
    assert lote[0].qr == "https://SEU-SUBDOMINIO.example.com/i/mare-alta/MA-100?src=placa"
    assert lote[0].ref == "MA-100" and lote[0].bairro == "Praia da Enseada"


def test_pdf_vetorial_150x200_com_3mm_de_sangria() -> None:
    pdf = kf.gerar_lote(_lote(2))
    assert pdf.startswith(b"%PDF-1.4") and pdf.rstrip().endswith(b"%%EOF")
    assert pdf.count(b"/Type /Page ") == 2
    assert b"/Image" not in pdf and b"http" not in pdf.split(b"stream")[0]  # sem recurso externo
    caixas = dict(_caixas(pdf)[:3])
    mm = 72 / 25.4
    assert caixas["MediaBox"][2] == pytest.approx(156 * mm, abs=0.01)
    assert caixas["MediaBox"][3] == pytest.approx(206 * mm, abs=0.01)
    assert caixas["TrimBox"][0] == pytest.approx(3 * mm, abs=0.01)
    assert caixas["TrimBox"][2] == pytest.approx(153 * mm, abs=0.01)


def test_formato_configuravel_e_validado() -> None:
    pdf = kf.gerar_lote(_lote(1), kf.FormatoLote(largura_mm=100, altura_mm=140, sangria_mm=0))
    media = dict(_caixas(pdf))["MediaBox"]
    assert media[2] == pytest.approx(100 * 72 / 25.4, abs=0.01)
    for ruim in ({"largura_mm": 20}, {"altura_mm": 900}, {"sangria_mm": -1}):
        with pytest.raises(kf.KitFisicoError):
            kf.FormatoLote(**ruim)


def test_textos_do_adesivo_sem_dado_privado() -> None:
    textos = " ".join(kf.textos_do_pdf(kf.gerar_lote(_lote(2))))
    assert "Cód. MA-100" in textos and "PLANTÃO 24H NO WHATSAPP" in textos
    assert "Adesivo K3F9A2-001" in textos and "CRECI 00000-J" in textos
    for privado in PRIVADOS:
        assert privado not in textos, privado


def test_qr_e_desenhado_em_retangulos() -> None:
    pdf = kf.gerar_lote(_lote(1))
    (stream,) = re.findall(rb"stream\n(.*?)\nendstream", pdf, flags=re.DOTALL)
    import zlib  # noqa: PLC0415

    conteudo = zlib.decompress(stream).decode()
    assert conteudo.count(" re") > 100  # módulos do QR viram retângulos vetoriais


def test_mesmo_lote_mesmos_bytes() -> None:
    assert kf.gerar_lote(_lote(2)) == kf.gerar_lote(_lote(2))


def test_d101_saneia_bairro_sujo_sem_vazar_nem_bloquear_o_lote() -> None:
    # D101 pós-saneamento: logradouro/código interno no bairro NÃO vaza no material
    # impresso e não bloqueia mais o lote inteiro (o bloqueio fica só p/ dado crú em linha).
    vazado = season(code="MA-200", neighborhood="Rua Privada D101, 999")
    lote = kf.adesivos_do_lote(_itens(season(), vazado), MARE, PREFIXO)
    textos = " ".join(kf.textos_do_pdf(kf.gerar_lote(lote)))
    for privado in ("Privada", "999"):
        assert privado not in textos, privado


def test_romaneio_a4_com_conferencia_e_sem_endereco() -> None:
    props = [season(code=f"MA-{100 + i}") for i in range(35)]
    lote = kf.adesivos_do_lote(_itens(*props), MARE, PREFIXO)
    pdf = kf.gerar_romaneio(CAB, lote, props)
    assert pdf.count(b"/Type /Page ") == 2  # 30 linhas por página
    media = dict(_caixas(pdf))["MediaBox"]
    assert media[2:] == pytest.approx([595.28, 841.89], abs=0.05)
    textos = kf.textos_do_pdf(pdf)
    for coluna in ("Nº", "Código", "REF", "Bairro", "Tipologia", "Conferido"):
        assert coluna in textos, coluna
    assert "Página 2 de 2" in textos and "MA-134" in textos and "K3F9A2-035" in textos
    assert "Endereço exato informado somente no atendimento direto." in textos
    juntos = " ".join(textos)
    for privado in PRIVADOS:
        assert privado not in juntos, privado


def test_romaneio_recusa_texto_com_endereco() -> None:
    lote = _lote(1)
    vazado = [replace(lote[0], bairro="Rua Privada D101")]
    with pytest.raises(PrivateLeakError):
        kf.gerar_romaneio(CAB, vazado, [season()])
    com_cep = replace(CAB, lote="lote 11260-999")
    with pytest.raises(PrivateLeakError):
        kf.gerar_romaneio(com_cep, lote, [season()])


def test_avulsos_numerados_e_pareaveis() -> None:
    lote = kf.adesivos_avulsos(MARE, PREFIXO, 10, inicio=11)
    assert [a.codigo for a in lote][:2] == ["K3F9A2-011", "K3F9A2-012"] and len(lote) == 10
    assert lote[0].ref is None
    assert lote[0].qr == "https://SEU-SUBDOMINIO.example.com/a/mare-alta/K3F9A2-011"
    textos = kf.textos_do_pdf(kf.gerar_romaneio(CAB, lote))
    assert "(parear)" in textos


@pytest.mark.parametrize(
    ("prefixo", "numero"), [("ab", 1), ("ABCDEFGHI", 1), ("ABCD", 0), ("ABCD", 1000)]
)
def test_codigo_de_adesivo_invalido(prefixo: str, numero: int) -> None:
    with pytest.raises(kf.KitFisicoError):
        kf.codigo_adesivo(prefixo, numero)


def test_lote_vazio_recusado() -> None:
    with pytest.raises(kf.KitFisicoError):
        kf.adesivos_do_lote([], MARE, PREFIXO)
    with pytest.raises(kf.KitFisicoError):
        kf.gerar_lote([])
    with pytest.raises(kf.KitFisicoError):
        kf.adesivos_avulsos(MARE, PREFIXO, 0)


def test_texto_acentuado_e_parenteses_escapados() -> None:
    agencia = Agency(name="Imobiliária (Teste) Ção", slug="t", creci=None, origin="https://t.test")
    lote = kf.adesivos_avulsos(agencia, PREFIXO, 1)
    textos = kf.textos_do_pdf(kf.gerar_lote(lote))
    assert any("Imobiliária (Teste) Ção" in t for t in textos)
