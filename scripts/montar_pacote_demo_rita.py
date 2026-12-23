#!/usr/bin/env python3
"""Monta o pacote de demonstracao da rita-imoveis (N+1): 10 casos com foto verificada.

Le os candidatos ja curados em tmp/diag/rita10.json (capas diretas validadas com HTTP 200)
e produz, de forma reprodutivel:

  * tmp/diag/rita_demo/pacote.json - dados completos dos 10 casos;
  * tmp/diag/rita_demo/pacote.md   - tabela de conferencia humana (fotos, valores).

So usa dados extraidos; nada toca o banco nem a aplicacao.
"""

from __future__ import annotations

import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
LISTA = ROOT / "tmp/diag/rita10.json"
OUTDIR = ROOT / "tmp/diag/rita_demo"


def _texto(valor: object) -> str:
    if valor is None or valor == "":
        return "-"
    return str(valor)


def principal() -> None:
    casos = json.loads(LISTA.read_text())
    linhas = [
        "# Pacote de demonstracao - rita-imoveis (10 casos)",
        "",
        "Candidatos curados para o ambiente de demonstracao (Ficha Web ativa). As capas foram",
        "verificadas com HTTP 200 e image/jpeg, sem bloqueio de hotlink (sem Referer).",
        "Fonte: extracao temporaria do catalogo publico da ritaimoveis.com.br (imagens Kenlo).",
        "",
        "| Codigo | Tipo | Bairro | Negocio | Quartos | Venda | Aluguel | Cond. | IPTU | Capa |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for c in casos:
        linha = (
            f"| {c.get('codigo')} | {_texto(c.get('tipo'))} | {_texto(c.get('bairro'))} "
            f"| {_texto(c.get('modalidades'))} | {_texto(c.get('quartos'))} "
            f"| {_texto(c.get('valor_venda'))} | {_texto(c.get('aluguel_mensal'))} "
            f"| {_texto(c.get('condominio_mensal'))} | {_texto(c.get('iptu_mensal'))} "
            f"| [{c.get('foto_capa_url')}]({c.get('foto_capa_url')}) |"
        )
        linhas.append(linha)
    OUTDIR.mkdir(parents=True, exist_ok=True)
    (OUTDIR / "pacote.json").write_text(json.dumps(casos, ensure_ascii=False, indent=1))
    (OUTDIR / "pacote.md").write_text("\n".join(linhas) + "\n")
    print(f"OK: {len(casos)} casos no pacote")
    print(f"saida: {OUTDIR}")


if __name__ == "__main__":
    principal()
