"""Fotos da Ficha Web (D137, PR-C1): conferência, redimensionamento e legenda, sem I/O.

- **Entrada:** a mesma conferência das imagens do chat (`media.sanitize`): JPEG, PNG ou WebP
  pelos *magic bytes*, até 5 MB, até 40 MP, EXIF/GPS/XMP/ICC removidos e orientação aplicada.
- **Saída:** três variantes regravadas do zero, cada uma endereçada pelo próprio conteúdo
  (`sha256[:16]`), o que deixa o cache `immutable` seguro (conteúdo novo = endereço novo):
  - `webp` e `jpg` com o lado maior em até 1600 px e no máximo ~200 KB (qualidade cai em
    degraus; se ainda passar, a imagem encolhe 15% e tenta de novo);
  - `og` em JPEG 1200 x 630 (recorte central), para a prévia de link (nem todo robô lê WebP).
- **Teto:** 8 fotos por imóvel; a posição 1 é a capa.
- **Legenda (opcional):** até 80 caracteres, recusada se repetir rua/número/CEP do cadastro,
  falar de senha de porta/portão/cofre/fechadura ou trouxer instrução de injeção (D101/DMN-08).
"""

from __future__ import annotations

import hashlib
import io
import re
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Final

from PIL import Image, ImageOps

from app.domain import dmn08_seguranca as dmn08
from app.domain import media
from app.domain.catalog import PropertyData
from app.domain.cues import fold
from app.domain.privacidade import leaks_private
from app.domain.unidade_quarto import acesso_fisico

MAX_FOTOS: Final = 8
LADO_MAX: Final = 1600
ALVO_BYTES: Final = 200_000
OG_TAMANHO: Final = (1200, 630)
MAX_LEGENDA: Final = 80
QUALIDADES: Final = (82, 74, 66, 58, 50)
ENCOLHE: Final = 0.85
LADO_MIN: Final = 320
HASH_RE: Final = re.compile(r"^[0-9a-f]{16}$")
_CEP: Final = re.compile(r"\b\d{5}-?\d{3}\b")
_PORTA: Final = re.compile(r"\b(?:numero|n[o\u00ba\u00b0]\.?|apto?|apartamento|lote|bloco)\s*\d+")
"""Número de porta, apartamento, lote ou bloco (D101): nunca em legenda pública."""

ERROS: Final = {
    "limite": f"Este imóvel já tem {MAX_FOTOS} fotos. Apague uma antes de enviar outra.",
    "legenda_longa": f"A legenda passa de {MAX_LEGENDA} caracteres.",
    "legenda_privada": (
        "A legenda repete o endereço do imóvel ou fala de senha/código de acesso. Reescreva sem "
        "rua, número, CEP ou senha."
    ),
    "legenda_bloqueada": "A legenda tem um texto não aceito. Reescreva com palavras simples.",
    "nao_encontrada": "Foto não encontrada. Atualize a página e tente de novo.",
    "grande": media.TOO_LARGE,
    "tipo": "Envie uma foto JPG, PNG ou WebP que abra normalmente.",
    "vazia": media.EMPTY,
    "disco": "Não foi possível guardar a foto agora. Tente de novo em instantes.",
}
"""Código fechado (vai na URL do painel) → mensagem para o gestor."""
CODIGO_MEDIA: Final = {"MEDIA_TOO_LARGE": "grande", "MEDIA_UNSUPPORTED_TYPE": "tipo"}


class Variante(StrEnum):
    WEBP = "webp"
    JPG = "jpg"
    OG = "og"


EXTENSAO: Final = {Variante.WEBP: "webp", Variante.JPG: "jpg", Variante.OG: "jpg"}
MIME: Final = {"webp": "image/webp", "jpg": "image/jpeg"}


@dataclass(frozen=True)
class Arquivo:
    content: bytes = field(repr=False)
    hash: str
    largura: int
    altura: int

    @property
    def bytes(self) -> int:
        return len(self.content)


@dataclass(frozen=True)
class FotoProcessada:
    webp: Arquivo
    jpg: Arquivo
    og: Arquivo


def _hash(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()[:16]


def _rgb(image: Image.Image) -> Image.Image:
    """Só pixels RGB (transparência vira fundo branco); `info` vazio, sem metadado nenhum."""
    if image.mode in {"RGBA", "LA"} or (image.mode == "P" and "transparency" in image.info):
        rgba = image.convert("RGBA")
        fundo = Image.new("RGB", rgba.size, (255, 255, 255))
        fundo.paste(rgba, mask=rgba.getchannel("A"))
        image = fundo
    fresh = image.convert("RGB") if image.mode != "RGB" else image.copy()
    fresh.info = {}
    return fresh


def _gravar(image: Image.Image, formato: str, qualidade: int) -> bytes:
    buffer = io.BytesIO()
    if formato == "WEBP":
        image.save(buffer, format="WEBP", quality=qualidade, method=4)
    else:
        image.save(buffer, format="JPEG", quality=qualidade, optimize=True, progressive=True)
    return buffer.getvalue()


def caber(image: Image.Image, formato: str, alvo: int = ALVO_BYTES) -> Arquivo:
    """A maior qualidade que cabe em `alvo`; sem caber, encolhe 15% e tenta de novo."""
    atual = image
    while True:
        for qualidade in QUALIDADES:
            content = _gravar(atual, formato, qualidade)
            if len(content) <= alvo:
                return Arquivo(content, _hash(content), atual.width, atual.height)
        if max(atual.size) <= LADO_MIN:
            return Arquivo(content, _hash(content), atual.width, atual.height)
        novo = (max(1, round(atual.width * ENCOLHE)), max(1, round(atual.height * ENCOLHE)))
        atual = atual.resize(novo, Image.Resampling.LANCZOS)


def processar(content: bytes) -> FotoProcessada:
    """Arquivo do gestor → três variantes limpas. Recusa com `media.MediaRejectedError`."""
    limpa = media.sanitize(content)
    with Image.open(io.BytesIO(limpa.content)) as aberta:
        aberta.load()
        base = _rgb(aberta)
    reduzida = base.copy()
    reduzida.thumbnail((LADO_MAX, LADO_MAX), Image.Resampling.LANCZOS)
    og = ImageOps.fit(base, OG_TAMANHO, Image.Resampling.LANCZOS, centering=(0.5, 0.5))
    return FotoProcessada(
        webp=caber(reduzida, "WEBP"), jpg=caber(reduzida, "JPEG"), og=caber(og, "JPEG")
    )


def legenda_problema(legenda: str, prop: PropertyData) -> str | None:
    """Código do erro (`ERROS`) se a legenda não pode ir a público; `None` se pode."""
    texto = legenda.strip()
    if not texto:
        return None
    if len(texto) > MAX_LEGENDA:
        return "legenda_longa"
    if _endereco(texto, prop) or acesso_fisico(texto):
        return "legenda_privada"
    saida = dmn08.avaliar(dmn08.EntradaSeguranca(texto=texto, origem=dmn08.Origem.PAINEL))
    if saida.injecao_detectada or saida.rota is dmn08.Rota.BLOQUEIO:
        return "legenda_bloqueada"
    return None


def _endereco(texto: str, prop: PropertyData) -> bool:
    """Rua, CEP, número de porta genérico ou o número do endereço cadastrado (D101)."""
    if leaks_private(texto, prop) or _CEP.search(texto) or _PORTA.search(fold(texto)):
        return True
    numeros = re.findall(r"\d+", prop.address or "")
    return any(re.search(rf"(?<!\d){n}(?!\d)", texto) for n in numeros)


def cabe_mais(quantidade: int) -> bool:
    return quantidade < MAX_FOTOS


def mover(ordem: list[str], item: str, passo: int) -> list[str]:
    """Troca `item` com o vizinho (`passo` -1 sobe, +1 desce); nas pontas, nada muda."""
    if item not in ordem or passo not in {-1, 1}:
        return list(ordem)
    i = ordem.index(item)
    j = i + passo
    if not 0 <= j < len(ordem):
        return list(ordem)
    nova = list(ordem)
    nova[i], nova[j] = nova[j], nova[i]
    return nova


def nome_valido(nome: str) -> tuple[str, str] | None:
    """`<hash>.<webp|jpg>` → (hash, extensão); qualquer outra coisa → `None` (404)."""
    base, ponto, ext = nome.partition(".")
    if not ponto or ext not in MIME or not HASH_RE.fullmatch(base):
        return None
    return base, ext
