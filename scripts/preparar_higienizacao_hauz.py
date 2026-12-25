#!/usr/bin/env python3
"""Prévia (dry-run) do saneamento de bairro/endereço do catálogo Hauz Riviera (N+1).

Aplica as funções canônicas de higienização (`app.importer.convert._campo_limpo`), que
reaproveitam as regras de D101 sem duplicar regex, sobre a planilha-fonte. SEM tocar no
banco, gera:

  * planilha espelhada com as colunas originais + `_saneado` (para conferência manual);
  * resumo em JSON com contagens e exemplos antes/depois.

Uso:
    uv run python -m scripts.preparar_higienizacao_hauz [--catalogo CAMINHO] [--saida DIR]
"""

from __future__ import annotations

import argparse
import json
import pathlib
import re
from typing import cast

from openpyxl import Workbook, load_workbook
from openpyxl.worksheet.worksheet import Worksheet

from app.importer.convert import _campo_limpo

ROOT = pathlib.Path(__file__).resolve().parent.parent
DEFAULT_CAT = ROOT / "tmp/tenants/hauz-riviera/catalogo/hauz-riviera-catalogo-completo.xlsx"
DEFAULT_OUT = ROOT / "tmp/diag/hauz_saneado"

_MODULO_RE = re.compile(r"(?i)\bm[óo]dulo\b")
_CODE_RE = re.compile(r"[A-Za-z0-9]+")
_CODIGO_TOKEN_MIN = 4
_MAX_EXEMPLOS = 25


def _classificacao(texto_bruto: str, texto_limpo: str | None) -> dict[str, int]:
    """Classifica o que foi removido (contadores por categoria)."""
    baix = (texto_bruto or "").lower()
    limpo = (texto_limpo or "").lower()
    rem = baix.replace(limpo, "") if limpo else baix
    return {
        "logradouro": int(bool(re.search(r"passeio|alameda|rua|avenida|largo|pra[çc]a", baix))),
        "modulo": int(bool(_MODULO_RE.search(baix))),
        "codigo_interno": int(
            any(
                len(tok) >= _CODIGO_TOKEN_MIN
                and any(c.isdigit() for c in tok)
                and any(c.isalpha() for c in tok)
                for tok in _CODE_RE.findall(rem)
            )
        ),
        "uf_estado": int(bool(re.search(r"-sp$|- sp$|, sp$|sp /", baix))),
    }


def principal(catalogo: pathlib.Path, saida: pathlib.Path) -> None:
    wb = load_workbook(catalogo, read_only=True, data_only=True)
    ws_raw = wb.active
    if ws_raw is None:
        raise RuntimeError("catalogo sem aba ativa")
    ws = cast(Worksheet, ws_raw)
    linhas = list(ws.iter_rows(values_only=True))
    header = [str(c.value) if c.value is not None else "" for c in ws[1]]
    idx = {h: i for i, h in enumerate(header)}
    n_bairro = 0
    n_end = 0
    totais = {"logradouro": 0, "modulo": 0, "codigo_interno": 0, "uf_estado": 0}
    exemplos: list[dict[str, object]] = []
    out = Workbook()
    ows = cast(Worksheet, out.active)
    ows.append([*header, "bairro_saneado", "endereco_saneado"])
    for row in linhas[1:]:
        bairros = row[idx["bairro_ou_modulo"]] if "bairro_ou_modulo" in idx else None
        enderecos = row[idx["endereco"]] if "endereco" in idx else None
        b_raw = str(bairros) if bairros is not None else ""
        e_raw = str(enderecos) if enderecos is not None else ""
        b_limpo = _campo_limpo(b_raw) if b_raw else None
        e_limpo = _campo_limpo(e_raw) if e_raw else None
        if b_raw and (b_limpo or "") != b_raw:
            n_bairro += 1
            for k, v in _classificacao(b_raw, b_limpo).items():
                totais[k] += v
        if e_raw and (e_limpo or "") != e_raw:
            n_end += 1
        ows.append([*row, b_limpo, e_limpo])
        if b_raw and (b_limpo or "") != b_raw and len(exemplos) < _MAX_EXEMPLOS:
            exemplos.append(
                {
                    "codigo": row[idx["codigo"]] if "codigo" in idx else None,
                    "antes": b_raw,
                    "depois": b_limpo,
                }
            )
    outdir = saida
    outdir.mkdir(parents=True, exist_ok=True)
    out.save(outdir / "hauz-riviera-catalogo-saneado-preview.xlsx")
    total_imoveis = len(linhas) - 1
    resumo = {
        "catalogo": str(catalogo),
        "total_imoveis": total_imoveis,
        "bairro_saneados": n_bairro,
        "endereco_saneados": n_end,
        "remocoes_por_categoria": totais,
        "exemplos_bairro": exemplos,
    }
    (outdir / "resumo.json").write_text(json.dumps(resumo, ensure_ascii=False, indent=1))
    print(f"OK: {total_imoveis} imóveis lidos")
    print(f"bairros saneados: {n_bairro}")
    print(f"endereços saneados: {n_end}")
    print(f"categorias: {totais}")
    print(f"saída: {outdir}")


def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__,
        allow_abbrev=False,
    )
    ap.add_argument("--catalogo", default=str(DEFAULT_CAT), type=pathlib.Path)
    ap.add_argument("--saida", default=str(DEFAULT_OUT), type=pathlib.Path)
    args = ap.parse_args()
    principal(args.catalogo, args.saida)


if __name__ == "__main__":
    main()
