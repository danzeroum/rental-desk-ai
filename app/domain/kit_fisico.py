"""Kit Físico (D131): PDF vetorial do lote de adesivos para a gráfica e romaneio A4. Puro.

- **Adesivo:** página de 150 x 200 mm (configurável) com 3 mm de sangria (`BleedBox`/`TrimBox`),
  alto contraste, sem foto. O QR é desenhado como retângulos vetoriais (segno, local; nenhuma
  API ou CDN) e aponta para `/i/{slug}/{ref}?src=placa`. Adesivo de lote avulso ainda sem imóvel
  aponta para `/a/{slug}/{código}`: o painel pareia o código com a REF depois; sem par, a página
  pública cai no fallback do DMN-04.
- **Romaneio A4:** Nº, código do adesivo, REF, bairro, tipologia e uma coluna de conferência.
- **D101 (fail-closed):** os textos vêm da placa de `divulgacao` (só a vista pública aprovada) e
  passam pela mesma trava final; se algum repetir rua, número ou CEP do cadastro, nada é gerado
  (`PrivateLeakError`). Endereço da sede nunca entra no lote nem no romaneio.

O PDF sai com fontes base-14 (Helvetica, WinAnsi), sem imagem e sem data variável: o mesmo lote
gera os mesmos bytes, o que permite conferir o arquivo enviado à gráfica.
"""

from __future__ import annotations

import re
import unicodedata
import zlib
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Final

import segno

from app.domain.catalog import PropertyData
from app.domain.divulgacao import (
    D101_NOTICE,
    LEAK_MESSAGE,
    PLACA_FOOTER,
    PLACA_HEADER,
    Agency,
    PrivateLeakError,
    leaks_private_any,
    placa,
)
from app.domain.privacidade import leaks_private
from app.domain.sharing import PublicListing

PT_POR_MM: Final = 72 / 25.4
A4_MM: Final = (210.0, 297.0)
LINHAS_POR_PAGINA: Final = 30
CODIGO_RE: Final = re.compile(r"^[A-Z0-9]{4,8}-\d{3}$")
AVULSO_TITULO: Final = "ADESIVO PARA PAREAR"
AVULSO_TEXTO: Final = "Vincule este código a um imóvel no painel antes de afixar."
NAVY: Final = (0x22 / 255, 0x30 / 255, 0x4A / 255)

# Larguras AFM (1/1000 em) de Helvetica e Helvetica-Bold, ASCII 32..126.
_HELV: Final = (
    "278 278 355 556 556 889 667 191 333 333 389 584 278 333 278 278 556 556 556 556 556 556 556 "
    "556 556 556 278 278 584 584 584 556 1015 667 667 722 722 667 611 778 722 278 500 667 556 "
    "833 722 778 667 778 722 667 611 722 667 944 667 667 611 278 278 278 469 556 333 556 556 500 "
    "556 556 278 556 556 222 222 500 222 833 556 556 556 556 333 500 278 556 500 722 500 500 500 "
    "334 260 334 584"
)
_HELV_B: Final = (
    "278 333 474 556 556 889 722 238 333 333 389 584 278 333 278 278 556 556 556 556 556 556 556 "
    "556 556 556 333 333 584 584 584 611 975 722 722 722 722 667 611 778 722 278 556 722 611 "
    "833 722 778 667 778 722 667 611 722 667 944 667 667 611 333 278 333 584 556 333 556 611 556 "
    "611 556 333 611 611 278 278 556 278 889 611 611 611 611 389 556 333 611 556 778 556 556 500 "
    "389 280 389 584"
)
_LARGURAS: Final = {
    "F1": [int(w) for w in _HELV.split()],
    "F2": [int(w) for w in _HELV_B.split()],
}
_ESPECIAIS: Final = {"·": 278, "—": 1000, "º": 365, "ª": 370, "“": 500, "”": 500}


class KitFisicoError(ValueError):
    """Lote inválido (vazio, formato fora da faixa ou código de adesivo malformado)."""


# --- Dados do lote ---------------------------------------------------------------------------


@dataclass(frozen=True)
class FormatoLote:
    largura_mm: float = 150.0
    altura_mm: float = 200.0
    sangria_mm: float = 3.0

    def __post_init__(self) -> None:
        if not (80 <= self.largura_mm <= 420 and 80 <= self.altura_mm <= 600):  # noqa: PLR2004
            raise KitFisicoError("formato do adesivo fora da faixa (80 a 420 por 80 a 600 mm)")
        if not 0 <= self.sangria_mm <= 10:  # noqa: PLR2004
            raise KitFisicoError("sangria fora da faixa (0 a 10 mm)")


@dataclass(frozen=True)
class Adesivo:
    numero: int
    codigo: str
    qr: str
    titulo: str
    ref: str | None
    linhas: tuple[str, ...]
    rodape: str
    bairro: str | None = None
    tipologia: str | None = None


@dataclass(frozen=True)
class CabecalhoRomaneio:
    imobiliaria: str
    lote: str
    gerado_em: str
    """Data já formatada (dd/mm/aaaa) pelo chamador: o domínio não lê relógio."""


def codigo_adesivo(prefixo: str, numero: int) -> str:
    codigo = f"{prefixo.upper()}-{numero:03d}"
    if not CODIGO_RE.fullmatch(codigo) or not 1 <= numero <= 999:  # noqa: PLR2004
        raise KitFisicoError("código de adesivo inválido")
    return codigo


def link_avulso(agency: Agency, codigo: str) -> str:
    return f"{agency.origin.rstrip('/')}/a/{agency.slug}/{codigo}"


def _rodape(agency: Agency, codigo: str) -> str:
    creci = f" · CRECI {agency.creci}" if agency.creci else ""
    return f"{agency.name}{creci} · Adesivo {codigo}"


def adesivos_do_lote(
    itens: Sequence[tuple[PublicListing, PropertyData]], agency: Agency, prefixo: str
) -> list[Adesivo]:
    """Um adesivo por imóvel aprovado, já pareado com a REF. Trava D101 em cada um."""
    if not itens:
        raise KitFisicoError("lote sem imóvel selecionado")
    lote = []
    for numero, (listing, prop) in enumerate(itens, start=1):
        dados = placa(listing, agency)
        if leaks_private_any(dados, prop):
            raise PrivateLeakError(LEAK_MESSAGE)
        codigo = codigo_adesivo(prefixo, numero)
        linhas = (dados.deal, f"Cód. {dados.ref}", " · ".join(
            t for t in (dados.type_label, dados.typology, dados.neighborhood) if t
        ))  # fmt: skip
        lote.append(
            Adesivo(
                numero, codigo, dados.qr_target, dados.header, dados.ref, linhas,
                _rodape(agency, codigo), dados.neighborhood, dados.typology or None,
            )
        )  # fmt: skip
    return lote


def adesivos_avulsos(
    agency: Agency, prefixo: str, quantidade: int, inicio: int = 1
) -> list[Adesivo]:
    """Lote avulso (+10/+20): adesivos numerados, sem REF, pareáveis no painel."""
    if quantidade < 1:
        raise KitFisicoError("lote avulso sem adesivo")
    lote = []
    for numero in range(inicio, inicio + quantidade):
        codigo = codigo_adesivo(prefixo, numero)
        lote.append(
            Adesivo(
                numero, codigo, link_avulso(agency, codigo), PLACA_HEADER, None,
                (AVULSO_TITULO, f"Código {codigo}", AVULSO_TEXTO), _rodape(agency, codigo),
            )
        )  # fmt: skip
    return lote


def vaza_d101(textos: Iterable[str], props: Iterable[PropertyData]) -> bool:
    """Trava final do romaneio: nenhum texto pode repetir rua, número ou CEP de imóvel algum."""
    lista = [t for t in textos if t]
    return any(leaks_private(t, p) for p in props for t in lista)


# --- Escrita do PDF (1.4, base-14, vetorial) -------------------------------------------------


def _largura(texto: str, fonte: str, tamanho: float) -> float:
    tabela, total = _LARGURAS[fonte], 0
    for c in texto:
        if c in _ESPECIAIS:
            total += _ESPECIAIS[c]
            continue
        base = unicodedata.normalize("NFKD", c)[:1] or c
        codigo = ord(base)
        total += tabela[codigo - 32] if 32 <= codigo <= 126 else 556  # noqa: PLR2004
    return total * tamanho / 1000


def _literal(texto: str) -> str:
    dados = texto.encode("cp1252", errors="replace")
    saida = []
    for byte in dados:
        ch = chr(byte)
        if ch in "\\()":
            saida.append("\\" + ch)
        elif 32 <= byte <= 126:  # noqa: PLR2004
            saida.append(ch)
        else:
            saida.append(f"\\{byte:03o}")
    return "(" + "".join(saida) + ")"


def _quebrar(texto: str, fonte: str, tamanho: float, largura: float) -> list[str]:
    linhas: list[str] = []
    atual = ""
    for palavra in texto.split():
        tentativa = f"{atual} {palavra}".strip()
        if atual and _largura(tentativa, fonte, tamanho) > largura:
            linhas.append(atual)
            atual = palavra
        else:
            atual = tentativa
    return [*linhas, atual] if atual else linhas


@dataclass
class _Pagina:
    largura: float
    altura: float
    trim: float = 0.0
    ops: list[str] = field(default_factory=list)

    def cor(self, rgb: tuple[float, float, float]) -> None:
        self.ops.append("{:.3f} {:.3f} {:.3f} rg".format(*rgb))

    def retangulo(self, x: float, y: float, w: float, h: float) -> None:
        self.ops.append(f"{x:.2f} {y:.2f} {w:.2f} {h:.2f} re f")

    def contorno(self, x: float, y: float, w: float, h: float) -> None:
        self.ops.append(f"0.6 w 0 0 0 RG {x:.2f} {y:.2f} {w:.2f} {h:.2f} re S")

    def texto(
        self, x: float, y: float, conteudo: str, *, fonte: str = "F1", tam: float = 10
    ) -> None:
        self.ops.append(f"BT /{fonte} {tam:.1f} Tf {x:.2f} {y:.2f} Td {_literal(conteudo)} Tj ET")

    def centrado(self, y: float, conteudo: str, *, fonte: str = "F1", tam: float = 10) -> None:
        x = (self.largura - _largura(conteudo, fonte, tam)) / 2
        self.texto(x, y, conteudo, fonte=fonte, tam=tam)

    def qr(self, alvo: str, x: float, y: float, lado: float) -> None:
        matriz = [list(linha) for linha in segno.make(alvo, error="m").matrix_iter(border=0)]
        modulo = lado / len(matriz)
        for i, linha in enumerate(matriz):
            topo = y + lado - (i + 1) * modulo
            inicio = None
            for j, escuro in enumerate([*linha, 0]):
                if escuro and inicio is None:
                    inicio = j
                elif not escuro and inicio is not None:
                    self.ops.append(
                        f"{x + inicio * modulo:.3f} {topo:.3f} {(j - inicio) * modulo:.3f} "
                        f"{modulo:.3f} re"
                    )
                    inicio = None
        self.ops.append("f")

    def conteudo(self) -> bytes:
        return zlib.compress("\n".join(self.ops).encode("latin-1"), 9)


def _pdf(paginas: Sequence[_Pagina], titulo: str) -> bytes:
    objetos: list[bytes] = []

    def novo(corpo: bytes) -> int:
        objetos.append(corpo)
        return len(objetos)

    catalogo, raiz_paginas = novo(b""), novo(b"")
    f1 = novo(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    f2 = novo(
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>"
    )
    filhos = []
    for pagina in paginas:
        dados = pagina.conteudo()
        stream = novo(
            f"<< /Length {len(dados)} /Filter /FlateDecode >>\nstream\n".encode()
            + dados + b"\nendstream"
        )  # fmt: skip
        w, h, t = pagina.largura, pagina.altura, pagina.trim
        caixas = f"/MediaBox [0 0 {w:.2f} {h:.2f}] /BleedBox [0 0 {w:.2f} {h:.2f}] " + (
            f"/TrimBox [{t:.2f} {t:.2f} {w - t:.2f} {h - t:.2f}]"
        )
        filhos.append(novo(
            f"<< /Type /Page /Parent {raiz_paginas} 0 R {caixas} /Contents {stream} 0 R "
            f"/Resources << /Font << /F1 {f1} 0 R /F2 {f2} 0 R >> >> >>".encode()
        ))  # fmt: skip
    kids = " ".join(f"{k} 0 R" for k in filhos)
    objetos[raiz_paginas - 1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(filhos)} >>".encode()
    objetos[catalogo - 1] = f"<< /Type /Catalog /Pages {raiz_paginas} 0 R >>".encode()
    info = novo(
        b"<< /Producer (Assistente Certo) /Title " + _literal(titulo).encode("latin-1") + b" >>"
    )
    return _serializar(objetos, catalogo, info)


def _serializar(objetos: list[bytes], raiz: int, info: int) -> bytes:
    saida = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    posicoes = []
    for numero, corpo in enumerate(objetos, start=1):
        posicoes.append(len(saida))
        saida += f"{numero} 0 obj\n".encode() + corpo + b"\nendobj\n"
    inicio_xref = len(saida)
    saida += f"xref\n0 {len(objetos) + 1}\n0000000000 65535 f \n".encode()
    for pos in posicoes:
        saida += f"{pos:010d} 00000 n \n".encode()
    saida += (
        f"trailer\n<< /Size {len(objetos) + 1} /Root {raiz} 0 R /Info {info} 0 R >>\n"
        f"startxref\n{inicio_xref}\n%%EOF\n"
    ).encode()
    return bytes(saida)


# --- Páginas ---------------------------------------------------------------------------------


def _pagina_adesivo(a: Adesivo, formato: FormatoLote) -> _Pagina:
    b = formato.sangria_mm * PT_POR_MM
    w, h = formato.largura_mm * PT_POR_MM, formato.altura_mm * PT_POR_MM
    p = _Pagina(w + 2 * b, h + 2 * b, trim=b)
    p.cor((1, 1, 1))
    p.retangulo(0, 0, p.largura, p.altura)
    faixa = h * 0.14
    p.cor(NAVY)
    p.retangulo(0, p.altura - b - faixa, p.largura, faixa + b)  # faixa sangra para fora
    p.cor((1, 1, 1))
    p.centrado(p.altura - b - faixa * 0.62, a.titulo, fonte="F2", tam=_caber(a.titulo, w * 0.9, 16))
    p.cor((0, 0, 0))
    y = p.altura - b - faixa - 30
    for i, linha in enumerate(a.linhas):
        tam = 26.0 if i == 1 else 13.0
        fonte = "F2" if i < 2 else "F1"  # noqa: PLR2004
        p.centrado(y, linha, fonte=fonte, tam=_caber(linha, w * 0.9, tam))
        y -= tam + 10
    lado = min(w * 0.62, y - b - 70)
    p.qr(a.qr, (p.largura - lado) / 2, b + 62, lado)
    for k, linha in enumerate(_quebrar(PLACA_FOOTER if a.ref else AVULSO_TEXTO, "F1", 9, w * 0.85)):
        p.centrado(b + 44 - k * 11, linha, tam=9)
    p.cor((0.33, 0.36, 0.41))
    p.centrado(b + 12, a.rodape, tam=_caber(a.rodape, w * 0.9, 7))
    return p


def _caber(texto: str, largura: float, tamanho: float) -> float:
    """Reduz a fonte até o texto caber na largura (nunca abaixo de 6 pt)."""
    medida = _largura(texto, "F2", tamanho)
    return tamanho if medida <= largura else max(6.0, tamanho * largura / medida)


def gerar_lote(adesivos: Sequence[Adesivo], formato: FormatoLote | None = None) -> bytes:
    if not adesivos:
        raise KitFisicoError("lote sem adesivo")
    escolhido = formato or FormatoLote()
    paginas = [_pagina_adesivo(a, escolhido) for a in adesivos]
    return _pdf(paginas, "Lote de adesivos")


_COLUNAS: Final = (
    ("Nº", 10.0), ("Código", 26.0), ("REF", 26.0), ("Bairro", 40.0), ("Tipologia", 60.0),
    ("Conferido", 18.0),
)  # fmt: skip


def _encurtar(texto: str, largura: float, tamanho: float) -> str:
    """Corta o texto com reticências até caber na coluna (fonte regular)."""
    if _largura(texto, "F1", tamanho) <= largura:
        return texto
    while texto and _largura(texto + "...", "F1", tamanho) > largura:
        texto = texto[:-1]
    return texto.rstrip(" ·") + "..."


def _cabecalho_romaneio(p: _Pagina, cab: CabecalhoRomaneio, pagina: int, total: int) -> float:
    m = 15 * PT_POR_MM
    p.cor((0, 0, 0))
    p.texto(m, p.altura - m - 12, f"Romaneio do lote {cab.lote}", fonte="F2", tam=14)
    p.texto(m, p.altura - m - 30, f"{cab.imobiliaria} · gerado em {cab.gerado_em}", tam=10)
    p.texto(p.largura - m - 70, p.altura - m - 12, f"Página {pagina} de {total}", tam=9)
    y = p.altura - m - 58
    x = m
    for nome, largura in _COLUNAS:
        p.texto(x + 2, y, nome, fonte="F2", tam=9)
        x += largura * PT_POR_MM
    return y - 6


def _linha_romaneio(p: _Pagina, a: Adesivo, y: float) -> None:
    m, x = 15 * PT_POR_MM, 15 * PT_POR_MM
    valores = (str(a.numero), a.codigo, a.ref or "(parear)", a.bairro or "—", a.tipologia or "—")
    for (_, largura), valor in zip(_COLUNAS, valores, strict=False):
        p.texto(x + 2, y - 13, _encurtar(valor, largura * PT_POR_MM - 6, 8.5), tam=8.5)
        x += largura * PT_POR_MM
    p.contorno(x + 6, y - 16, 12, 12)  # caixa de conferência
    p.ops.append(f"0.3 w 0.6 G {m:.2f} {y - 20:.2f} m {p.largura - m:.2f} {y - 20:.2f} l S")


def gerar_romaneio(
    cab: CabecalhoRomaneio, adesivos: Sequence[Adesivo], props: Iterable[PropertyData] = ()
) -> bytes:
    """Romaneio A4 do lote. `props`: cadastros dos imóveis do lote, para a trava D101."""
    if not adesivos:
        raise KitFisicoError("romaneio sem adesivo")
    textos = [cab.imobiliaria, cab.lote]
    for a in adesivos:
        textos.extend((a.codigo, a.ref or "", a.bairro or "", a.tipologia or ""))
    if vaza_d101(textos, props):
        raise PrivateLeakError(LEAK_MESSAGE)
    blocos = [
        adesivos[i : i + LINHAS_POR_PAGINA] for i in range(0, len(adesivos), LINHAS_POR_PAGINA)
    ]
    paginas = []
    for n, bloco in enumerate(blocos, start=1):
        p = _Pagina(A4_MM[0] * PT_POR_MM, A4_MM[1] * PT_POR_MM)
        y = _cabecalho_romaneio(p, cab, n, len(blocos))
        for a in bloco:
            _linha_romaneio(p, a, y)
            y -= 22
        p.cor((0.33, 0.36, 0.41))
        p.texto(15 * PT_POR_MM, 15 * PT_POR_MM, D101_NOTICE, tam=8)
        paginas.append(p)
    return _pdf(paginas, f"Romaneio {cab.lote}")


def textos_do_pdf(pdf: bytes) -> list[str]:
    """Os textos desenhados (para conferência e testes): descomprime e decodifica cada `Tj`."""
    saida = []
    for bruto in re.findall(rb"stream\n(.*?)\nendstream", pdf, flags=re.DOTALL):
        conteudo = zlib.decompress(bruto).decode("latin-1")
        for literal in re.findall(r"\((.*?)(?<!\\)\) Tj", conteudo):
            texto = re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), literal)
            texto = re.sub(r"\\([\\()])", r"\1", texto)
            saida.append(texto.encode("latin-1").decode("cp1252", errors="replace"))
    return saida


__all__ = [
    "Adesivo",
    "CabecalhoRomaneio",
    "FormatoLote",
    "KitFisicoError",
    "PrivateLeakError",
    "adesivos_avulsos",
    "adesivos_do_lote",
    "codigo_adesivo",
    "gerar_lote",
    "gerar_romaneio",
    "link_avulso",
    "textos_do_pdf",
    "vaza_d101",
]
