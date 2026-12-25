"""Diagnóstico da massa de frases da imobiliária (Fase 4): uma resposta conferida por frase.

    uv run python -m scripts.diagnostico_massa_imobiliaria --llm fake --saida relatorios/massa
    LLM_PROVIDER=openai_compatible LLM_BASE_URL=https://chat.maritaca.ai/api \\
        uv run python -m scripts.diagnostico_massa_imobiliaria --llm maritaca --amostra \\
        --saida docs/golden

Grava `massa-imobiliaria-<llm>-<data>.md` e `.json`: resultado por bloco, cada falha com a
classe do diagnóstico e o custo. Classes (`tests/golden/massa_imobiliaria.py`, `CLASSES`):
A = lacuna do produto (corrigir na Fase 5), B = limite do FakeLLM (a IA real acerta),
C = ponto de desenho (decidido e registrado em `docs/DECISIONS.md`). Falha sem classe aparece
como "a classificar". Fica fora do `verificar.sh`; no CI roda só
`tests/golden/test_massa_imobiliaria.py`. Para no primeiro 4xx do provedor.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Any, Final

from app.adapters.llm import LLMClient
from app.core.config import TIMEZONE
from scripts.bateria_maritaca_imobiliaria import (
    DEFAULT_MODEL,
    StopOn4xx,
    build_client,
    commit,
    cost_brl,
)
from tests.golden.compare import percentile
from tests.golden.conferencias_imobiliaria import ORDEM, contagem
from tests.golden.massa_imobiliaria import (
    AMOSTRA,
    BLOCOS,
    CLASSES,
    FRASES,
    FraseRelatorio,
    run_frase,
)

CONCURRENCY: Final = 3


async def run_all(
    frases: Sequence[Any], llm: LLMClient | None
) -> tuple[list[FraseRelatorio], str | None]:
    guard = StopOn4xx(llm) if llm is not None else None
    gate = asyncio.Semaphore(CONCURRENCY)

    async def one(frase: Any) -> FraseRelatorio | None:
        async with gate:
            if guard is not None and guard.refused:
                return None
            return await run_frase(frase, guard)

    done = await asyncio.gather(*(one(f) for f in frases))
    return [r for r in done if r is not None], guard.refused if guard else None


def classe(frase_id: str) -> str:
    found = CLASSES.get(frase_id)
    return f"{found[0]}: {found[1]}" if found else "a classificar"


def resumo(reports: Sequence[FraseRelatorio], model: str) -> dict[str, Any]:
    seconds = [r.volta.segundos_ia for r in reports]
    tokens_in = sum(r.volta.tokens_entrada for r in reports)
    tokens_out = sum(r.volta.tokens_saida for r in reports)
    by_class: dict[str, int] = {}
    for r in reports:
        if not r.ok:
            key = CLASSES.get(r.frase.id, ("?", ""))[0]
            by_class[key] = by_class.get(key, 0) + 1
    return {
        "frases": len(reports),
        "frases_ok": sum(r.ok for r in reports),
        "falhas": contagem(f for r in reports for f in r.falhas),
        "por_classe": by_class,
        "p50_s": round(percentile(seconds, 50), 2),
        "p95_s": round(percentile(seconds, 95), 2),
        "tokens_entrada": tokens_in,
        "tokens_saida": tokens_out,
        "custo_brl": round(cost_brl(model, tokens_in, tokens_out), 4),
    }


def to_markdown(meta: dict[str, Any], reports: Sequence[FraseRelatorio]) -> str:
    s = meta["resumo"]
    lines = [
        f"# Massa de frases da imobiliária · {meta['modelo']} · {meta['data']}",
        "",
        f"Commit `{meta['commit']}` · gerado por `scripts/diagnostico_massa_imobiliaria.py`"
        f"{' · só a amostra' if meta['amostra'] else ''}.",
        "",
        f"- **Frases:** {s['frases_ok']}/{s['frases']} sem falha",
        f"- **Falhas:** {' · '.join(f'{k} {v}' for k, v in s['falhas'].items())}",
        f"- **Frases com falha por classe:** {s['por_classe'] or 'nenhuma'}",
        f"- **Tempo da IA:** p50 {s['p50_s']} s · p95 {s['p95_s']} s",
        f"- **Custo:** R$ {s['custo_brl']:.4f} ({s['tokens_entrada']} + {s['tokens_saida']} "
        "tokens; +30% nos modelos -br-sp)",
    ]
    if meta.get("parou_em_4xx"):
        lines += ["", f"**Rodada interrompida:** o provedor recusou ({meta['parou_em_4xx']})."]
    lines += [
        "",
        "## Por bloco",
        "",
        "| Bloco | Sem falha | BLOQ | GRAVE | MENOR |",
        "|---|---|---|---|---|",
    ]
    by_id = {r.frase.id: r for r in reports}
    for bloco in BLOCOS:
        rows = [by_id[f.id] for f in bloco.frases if f.id in by_id]
        if not rows:
            continue
        c = contagem(f for r in rows for f in r.falhas)
        lines.append(
            f"| b{bloco.numero:02d} {bloco.titulo} | {sum(r.ok for r in rows)}/{len(rows)} | "
            + " | ".join(str(c[str(sev)]) for sev in ORDEM)
            + " |"
        )
    lines += ["", "## Falhas", ""]
    for r in reports:
        if r.ok:
            continue
        lines += [
            f"### {r.frase.id} · {classe(r.frase.id)}",
            "",
            f"- cliente: {r.frase.texto}" + (f" (antes: {' / '.join(r.frase.preparo)})"
                                              if r.frase.preparo else ""),
            f"- ação: `{r.volta.acao}` · passagem: `{r.volta.passagem}`",
            f"- extração: `{json.dumps(r.volta.extracao, ensure_ascii=False, default=str)}`",
            *[f"- {f}" for f in r.falhas],
            "",
            "```text",
            r.volta.resposta,
            "```",
            "",
        ]  # fmt: skip
    return "\n".join(lines)


def to_json(meta: dict[str, Any], reports: Sequence[FraseRelatorio]) -> dict[str, Any]:
    return {
        **meta,
        "frases": [
            {
                "id": r.frase.id,
                "bloco": r.frase.bloco,
                "amostra": r.frase.amostra,
                "cliente": r.frase.texto,
                "preparo": list(r.frase.preparo),
                "ok": r.ok,
                "classe": classe(r.frase.id) if not r.ok else None,
                "acao": r.volta.acao,
                "passagem": r.volta.passagem,
                "extracao": r.volta.extracao,
                "falhas": [str(f) for f in r.falhas],
                "resposta": r.volta.resposta,
                "segundos_ia": r.volta.segundos_ia,
            }
            for r in reports
        ],
    }


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__.split("\n", 1)[0],
        allow_abbrev=False,
    )
    parser.add_argument("--llm", choices=("fake", "maritaca"), default="fake")
    parser.add_argument("--saida", type=Path, default=Path("relatorios/massa"))
    parser.add_argument("--so", default="", help="ids separados por vírgula (imob-b01-01,…)")
    parser.add_argument("--amostra", action="store_true", help="só as frases com amostra=True")
    parser.add_argument("--modelo", default=DEFAULT_MODEL)
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    ids = {i.strip() for i in args.so.split(",") if i.strip()}
    unknown = ids - {f.id for f in FRASES}
    if unknown:
        raise SystemExit(f"frase desconhecida: {', '.join(sorted(unknown))}")
    chosen = [f for f in (AMOSTRA if args.amostra else FRASES) if not ids or f.id in ids]
    fake = args.llm == "fake"
    llm = None if fake else build_client(args.modelo, fake=False)
    reports, refused = asyncio.run(run_all(chosen, llm))
    model = "fake" if fake else args.modelo
    day = datetime.now(TIMEZONE).date().isoformat()
    meta = {
        "data": day, "modelo": model, "commit": commit(), "amostra": args.amostra,
        "so": sorted(ids), "parou_em_4xx": refused, "resumo": resumo(reports, model),
    }  # fmt: skip
    args.saida.mkdir(parents=True, exist_ok=True)
    base = args.saida / f"massa-imobiliaria-{args.llm}-{day}"
    base.with_suffix(".json").write_text(
        json.dumps(to_json(meta, reports), ensure_ascii=False, indent=1, default=str) + "\n",
        encoding="utf-8",
    )
    base.with_suffix(".md").write_text(to_markdown(meta, reports) + "\n", encoding="utf-8")
    s = meta["resumo"]
    print(
        f"{s['frases_ok']}/{s['frases']} sem falha · {s['falhas']} · classes {s['por_classe']} · "
        f"p95 {s['p95_s']} s · R$ {s['custo_brl']:.4f} → {base}.md"
    )
    return 2 if refused else 0


if __name__ == "__main__":
    sys.exit(main())
