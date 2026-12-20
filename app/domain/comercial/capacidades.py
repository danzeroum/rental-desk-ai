"""Vínculo `catalogo_comercial.toml ↔ marketing/CAPACIDADES.md` (D128, anti-vaporware). Puro.

`CAPACIDADES.md` é a matriz `Promessa → Fonte` do kit comercial. O atendimento comercial só
afirma o que está lá **e ativo**. Esta conferência roda no CI (teste unitário) e quebra o build
se o catálogo:

- citar um ID que não existe na matriz;
- citar uma capacidade que não está ativa (status fora de `STATUS_ATIVOS`, como "Disponível no
  código; confirme o deploy" ou "[DEPENDE DO …]");
- trouxer termo proibido: os da trava de saída do próprio catálogo, os do "Portão 3" e os de tom
  listados em `CAPACIDADES.md`.

A restrição "Preço do produto" do `CAPACIDADES.md` vale para a vitrine pública estática; os campos
parametrizados de preço do Tenant Zero (`politica_preco`) não entram nesta conferência (D128).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Final

from app.domain.comercial.catalogo import Catalogo
from app.domain.validator import fold

STATUS_ATIVOS: Final = ("Disponível agora", "Compromisso comercial")
"""Prefixos do status que contam como ativo. C44 é compromisso comercial do fundador
("acompanhamento direto"), não função do software, e só vale enquanto a linha existir."""

TERMOS_PORTAO_3: Final = (
    "widget",
    "sincroniza",
    "pagamento autom",
    "stripe",
    "asaas",
    "bidirecional",
    "conexão direta",
    "conexao direta",
    "temporada via xml",
)
"""Os mesmos do `grep` do Portão 3 em `CAPACIDADES.md`."""

TERMOS_TOM: Final = (
    "ia revolucionária",
    "garantido",
    "sem erro",
    "100% automático",
    "blindagem",
    "100% à prova de falhas",
    "site acessível",
)
"""Linha "Também proibido no tom" de `CAPACIDADES.md`."""

TERMOS_TOM_NA_TRAVA: Final = tuple(t for t in TERMOS_TOM if t != "site acessível")
"""Os de tom que também são promessa ao cliente: a trava de saída precisa barrá-los."""

_LINHA: Final = re.compile(r"^\|\s*(C\d{2})\s*\|(?P<resto>.*)\|\s*$")


@dataclass(frozen=True, slots=True)
class CapacidadeMatriz:
    capacidade_id: str
    promessa: str
    status: str

    @property
    def ativa(self) -> bool:
        return self.status.startswith(STATUS_ATIVOS)


def ler_matriz(markdown: str) -> dict[str, CapacidadeMatriz]:
    """Linhas `| Cnn | promessa | onde | fonte | status |` da matriz → por ID."""
    matriz: dict[str, CapacidadeMatriz] = {}
    for linha in markdown.splitlines():
        achou = _LINHA.match(linha.strip())
        if achou is None:
            continue
        colunas = [c.strip() for c in achou.group("resto").split("|")]
        if len(colunas) < 4:  # noqa: PLR2004 (promessa, onde, fonte, status)
            continue
        cap = achou.group(1)
        matriz[cap] = CapacidadeMatriz(cap, colunas[0], colunas[-1])
    return matriz


def _termos_no_texto(texto: str, termos: tuple[str, ...]) -> list[str]:
    dobrado = fold(texto)
    return [t for t in termos if fold(t) in dobrado]


def problemas_do_vinculo(catalogo: Catalogo, markdown: str) -> list[str]:
    """Lista vazia = catálogo coerente com a matriz. Cada item diz o que quebrou."""
    matriz = ler_matriz(markdown)
    problemas: list[str] = []
    for cap in sorted(catalogo.ids_citados()):
        if cap not in matriz:
            problemas.append(f"{cap}: ID inexistente em CAPACIDADES.md")
        elif not matriz[cap].ativa:
            problemas.append(f"{cap}: capacidade não ativa ({matriz[cap].status})")
    proibidos = (*catalogo.termos.termos_proibidos_saida, *TERMOS_PORTAO_3, *TERMOS_TOM)
    for texto in catalogo.textos():
        for termo in _termos_no_texto(texto, proibidos):
            problemas.append(f"termo proibido {termo!r} em: {texto[:60]}")
    trava = tuple(fold(t) for t in catalogo.termos.termos_proibidos_saida)
    for termo in TERMOS_TOM_NA_TRAVA:
        if not any(t in fold(termo) for t in trava):
            problemas.append(f"termo de tom {termo!r} não é barrado por termos_proibidos_saida")
    return problemas
