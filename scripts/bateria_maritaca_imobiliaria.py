"""Bateria de conversas da imobiliária, Camada B: os mesmos 40 cenários com a IA real.

Roda `tests/golden/bateria_imobiliaria.py` no mesmo `ConversationEngine.run` da produção,
com o provedor do ambiente (Maritaca por padrão), e grava em `docs/golden/`:

- `bateria-imobiliaria-maritaca-<data>.md`: resumo, falhas por severidade e transcrição;
- `bateria-imobiliaria-maritaca-<data>.json`: o mesmo, volta a volta, para comparar rodadas.

Uso (a chave vem do ambiente e nunca é impressa; na nuvem, o proxy injeta a credencial):

    LLM_PROVIDER=openai_compatible LLM_BASE_URL=https://chat.maritaca.ai/api \\
        uv run python -m scripts.bateria_maritaca_imobiliaria --concorrencia 3

Opções: `--so imob-c01,imob-c13` (só esses), `--concorrencia 2..4`, `--modelo S5-br-sp`,
`--repeticoes N` (MENOR intermitente: rode o caso 3 vezes), `--fake` (FakeLLM, sem rede).
Para no primeiro erro 4xx do provedor (chave, cota ou pedido inválido): não adianta insistir.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import subprocess  # nosec B404 - só `git rev-parse`, sem entrada do usuário
import sys
from collections.abc import Sequence
from dataclasses import asdict
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Final

from app.adapters.fake_llm import FakeLLM
from app.adapters.llm import LLMClient, LLMResponse, LLMUnavailableError
from app.adapters.openai_compatible_llm import OpenAICompatibleLLMClient
from app.core.config import TIMEZONE
from tests.golden.bateria_imobiliaria import CENARIOS, CenarioRelatorio, run_cenario
from tests.golden.compare import PRICES_PER_MTOK, percentile
from tests.golden.conferencias_imobiliaria import ORDEM, contagem

DEFAULT_MODEL: Final = "S5-br-sp"
DEFAULT_BASE_URL: Final = "https://chat.maritaca.ai/api"
REGION_SURCHARGE: Final = 1.30
"""Modelos `-br-sp` (dados no Brasil) custam 30% a mais que a tabela base."""
MIN_CONCURRENCY: Final = 2
MAX_CONCURRENCY: Final = 4


class ProviderRefused(Exception):  # noqa: N818 - nome lido no relatório
    """O provedor recusou com 4xx (não 429): a rodada para."""


class StopOn4xx:
    """Repassa ao cliente real e marca a parada no primeiro 4xx que não seja 429."""

    def __init__(self, inner: LLMClient) -> None:
        self.inner = inner
        self.refused: str | None = None

    async def complete_json(
        self, *, system: str, user: str, schema: dict[str, Any], max_tokens: int = 1024
    ) -> LLMResponse:
        if self.refused:
            raise LLMUnavailableError(self.refused)
        try:
            return await self.inner.complete_json(
                system=system, user=user, schema=schema, max_tokens=max_tokens
            )
        except LLMUnavailableError as exc:
            if _is_client_error(str(exc)):
                self.refused = str(exc)
            raise


_CLIENT_ERROR: Final = re.compile(r"HTTP 4(?!29)\d\d")


def _is_client_error(message: str) -> bool:
    return bool(_CLIENT_ERROR.search(message))


def build_client(model: str, *, fake: bool) -> LLMClient:
    if fake:
        return FakeLLM()
    key = os.environ.get("LLM_API_KEY")
    if not key:
        raise SystemExit(
            "Defina LLM_API_KEY (na nuvem, qualquer valor: o proxy injeta a credencial)."
        )
    return OpenAICompatibleLLMClient(
        base_url=os.environ.get("LLM_BASE_URL", DEFAULT_BASE_URL), model=model, api_key=key,
        reasoning_effort=os.environ.get("LLM_REASONING_EFFORT", "none"),
        timeout_seconds=float(os.environ.get("LLM_TIMEOUT_SECONDS", "30")),
    )  # fmt: skip


def cost_brl(model: str, tokens_in: int, tokens_out: int) -> float:
    """Custo exato (Zero-float).

    As contas internas saem em Decimal; apenas o arredondamento final vira float. Os
    preços vêm da tabela por milhão de tokens, e multiplicar direto em float distorceria a
    regra do dinheiro (mesma razão dos centavos inteiros no resto do produto).
    """
    precos = PRICES_PER_MTOK.get(model)
    if precos is None:
        return 0.0
    price_in, price_out, _ = precos
    micro = Decimal(tokens_in) * Decimal(str(price_in)) + Decimal(tokens_out) * Decimal(
        str(price_out)
    )
    base = micro / Decimal(1_000_000)
    fator = Decimal(str(REGION_SURCHARGE)) if model.endswith("-br-sp") else Decimal(1)
    return float(base * fator)


def commit() -> str:
    try:
        out = subprocess.run(  # nosec B603 B607 - comando fixo, sem entrada do usuário
            ["git", "rev-parse", "--short", "HEAD"],  # noqa: S607
            capture_output=True, text=True, check=True, timeout=10,
        )  # fmt: skip
    except (OSError, subprocess.SubprocessError):
        return "desconhecido"
    return out.stdout.strip()


async def run_all(
    ids: Sequence[str], llm: LLMClient, concurrency: int, repetitions: int
) -> tuple[list[CenarioRelatorio], str | None]:
    guard = StopOn4xx(llm)
    gate = asyncio.Semaphore(concurrency)
    chosen = [c for c in CENARIOS if not ids or c.id in ids] * repetitions

    async def one(index: int) -> CenarioRelatorio | None:
        async with gate:
            if guard.refused:
                return None
            report = await run_cenario(chosen[index], guard)
            print(f"{report.cenario.id}: {'ok' if report.ok else 'FALHA'}", flush=True)
            return report

    done = await asyncio.gather(*(one(i) for i in range(len(chosen))))
    return [r for r in done if r is not None], guard.refused


def summary(reports: Sequence[CenarioRelatorio], model: str) -> dict[str, Any]:
    turns = [v for r in reports for v in r.voltas]
    seconds = [v.segundos_ia for v in turns]
    tokens_in = sum(v.tokens_entrada for v in turns)
    tokens_out = sum(v.tokens_saida for v in turns)
    return {
        "cenarios": len(reports),
        "cenarios_ok": sum(r.ok for r in reports),
        "voltas": len(turns),
        "falhas": contagem(f for r in reports for f in r.falhas),
        "p50_s": round(percentile(seconds, 50), 2),
        "p95_s": round(percentile(seconds, 95), 2),
        "tokens_entrada": tokens_in,
        "tokens_saida": tokens_out,
        "custo_brl": round(cost_brl(model, tokens_in, tokens_out), 4),
    }


def to_json(meta: dict[str, Any], reports: Sequence[CenarioRelatorio]) -> dict[str, Any]:
    return {
        **meta,
        "cenarios": [
            {
                "id": r.cenario.id,
                "titulo": r.cenario.titulo,
                "tema": r.cenario.tema,
                "ok": r.ok,
                "voltas": [{**asdict(v), "falhas": [str(f) for f in v.falhas]} for v in r.voltas],
            }
            for r in reports
        ],
    }


def to_markdown(meta: dict[str, Any], reports: Sequence[CenarioRelatorio]) -> str:
    s = meta["resumo"]
    counts = " · ".join(f"{k} {v}" for k, v in s["falhas"].items())
    lines = [
        f"# Bateria de conversas da imobiliária · {meta['modelo']} · {meta['data']}",
        "",
        f"Modelo `{meta['modelo']}` · commit `{meta['commit']}` · concorrência "
        f"{meta['concorrencia']} · gerado por `scripts/bateria_maritaca_imobiliaria.py`.",
        "",
        f"- **Cenários:** {s['cenarios_ok']}/{s['cenarios']} sem falha ({s['voltas']} voltas)",
        f"- **Falhas:** {counts}",
        f"- **Tempo da IA por volta:** p50 {s['p50_s']} s · p95 {s['p95_s']} s",
        f"- **Tokens:** {s['tokens_entrada']} de entrada · {s['tokens_saida']} de saída",
        f"- **Custo:** R$ {s['custo_brl']:.4f} (tabela do modelo, +30% da região -br-sp)",
    ]
    if meta.get("parou_em_4xx"):
        lines += ["", f"**Rodada interrompida:** o provedor recusou ({meta['parou_em_4xx']})."]
    lines += ["", "## Falhas por severidade", ""]
    for severidade in ORDEM:
        found = [
            (r.cenario.id, v.volta, f)
            for r in reports for v in r.voltas for f in v.falhas if f.severidade == severidade
        ]  # fmt: skip
        lines.append(f"### {severidade} ({len(found)})")
        lines += [f"- {cid} v{n}: {f.regra}: {f.detalhe}" for cid, n, f in found] or ["- nenhuma"]
        lines.append("")
    lines += ["## Transcrição", ""]
    for r in reports:
        lines += [f"### {r.cenario.id} · {r.cenario.titulo} · {'ok' if r.ok else 'FALHA'}", ""]
        for v in r.voltas:
            extraction = json.dumps(v.extracao, ensure_ascii=False, default=str)
            lines += [
                f"**v{v.volta} cliente:** {v.cliente}",
                "",
                f"- extração: `{extraction}`",
                f"- ação: `{v.acao}` · passagem: `{v.passagem}` · IA {v.segundos_ia:.2f} s",
                *[f"- {f}" for f in v.falhas],
                "",
                "```text",
                v.resposta,
                "```",
                "",
            ]
    return "\n".join(lines)


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__.split("\n", 1)[0],
        allow_abbrev=False,
    )
    parser.add_argument("--so", default="", help="ids separados por vírgula (imob-c01,…)")
    parser.add_argument("--concorrencia", type=int, default=3)
    parser.add_argument("--modelo", default=os.environ.get("LLM_MODEL", DEFAULT_MODEL))
    parser.add_argument("--repeticoes", type=int, default=1)
    parser.add_argument("--saida", type=Path, default=Path("docs/golden"))
    parser.add_argument("--fake", action="store_true", help="FakeLLM, sem rede")
    args = parser.parse_args(argv)
    if not MIN_CONCURRENCY <= args.concorrencia <= MAX_CONCURRENCY:
        parser.error("--concorrencia vai de 2 a 4")
    if args.repeticoes < 1:
        parser.error("--repeticoes precisa ser 1 ou mais")
    return args


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    ids = [i.strip() for i in args.so.split(",") if i.strip()]
    unknown = set(ids) - {c.id for c in CENARIOS}
    if unknown:
        raise SystemExit(f"cenário desconhecido: {', '.join(sorted(unknown))}")
    llm = build_client(args.modelo, fake=args.fake)
    reports, refused = asyncio.run(run_all(ids, llm, args.concorrencia, args.repeticoes))
    model = "fake" if args.fake else args.modelo
    day = datetime.now(TIMEZONE).date().isoformat()
    meta = {
        "data": day, "modelo": model, "commit": commit(), "concorrencia": args.concorrencia,
        "so": ids, "repeticoes": args.repeticoes, "parou_em_4xx": refused,
        "resumo": summary(reports, model),
    }  # fmt: skip
    args.saida.mkdir(parents=True, exist_ok=True)
    base = args.saida / f"bateria-imobiliaria-{'fake' if args.fake else 'maritaca'}-{day}"
    base.with_suffix(".json").write_text(
        json.dumps(to_json(meta, reports), ensure_ascii=False, indent=1, default=str) + "\n",
        encoding="utf-8",
    )
    base.with_suffix(".md").write_text(to_markdown(meta, reports) + "\n", encoding="utf-8")
    s = meta["resumo"]
    print(
        f"{s['cenarios_ok']}/{s['cenarios']} sem falha · {s['falhas']} · p95 {s['p95_s']} s · "
        f"R$ {s['custo_brl']:.4f} → {base}.md"
    )
    return 2 if refused else 0


if __name__ == "__main__":
    sys.exit(main())
