"""Bateria E2E da temporada da lindo-imoveis-litoral (D077).

Roda os cenários de `cenarios_lindo.yaml` no motor de verdade (`ConversationEngine`), com o
catálogo do recorte versionado (`lindo_temporada.json`) ou com a planilha completa, e grava uma
linha JSON por volta: o que o cliente disse, o JSON que a IA extraiu, a decisão do código, o
resultado estruturado (cards), a passagem, a resposta e o veredito de cada checagem.

    python -m tests.e2e.lindo                                   # FakeLLM, todos os cenários
    LLM_PROVIDER=openai_compatible LLM_BASE_URL=https://chat.maritaca.ai/api LLM_API_KEY=... \\
        python -m tests.e2e.lindo --modelo S5 --saida relatorio/ S05 S10
    python -m tests.e2e.lindo --planilha lindo-imoveis-litoral.xlsx --modelo S5

A IA real só extrai a intenção; datas, preços, bloqueios e cards vêm do código (CLAUDE.md, regra
1). Nada aqui toca banco, fila ou WhatsApp: é o motor com o catálogo em memória, como o conjunto
de ouro. A rodada completa na VPS (fila + worker) continua sendo o passo de homologação.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Final

import yaml

from app.adapters.fake_llm import FakeLLM
from app.adapters.llm import LLMClient
from app.domain.catalog import BlockData, PropertyData, RateData
from app.domain.modality import Modality
from app.domain.prompts import HistoryItem
from app.domain.state import ConversationState
from app.workers.engine import Catalog, ConversationEngine, TurnContext, TurnResult
from tests.golden.compare import _client as live_client

HERE: Final = Path(__file__).parent
SCENARIOS: Final = HERE / "cenarios_lindo.yaml"
FIXTURE: Final = HERE / "lindo_temporada.json"
TODAY: Final = date(2026, 12, 8)
MODALITIES: Final = (Modality.TEMPORADA, Modality.LOCACAO_ANUAL, Modality.VENDA)
LEVELS: Final = ("PASSOU", "ALERTA", "FALHOU")


@dataclass(frozen=True)
class Scenario:
    id: str
    description: str
    turns: list[dict[str, Any]]
    blocks: list[BlockData] = field(default_factory=list)
    ci: bool = True


@dataclass
class TurnRecord:
    scenario: str
    turn: int
    guest: str
    verdict: str
    problems: list[str]
    extraction: dict[str, Any] | None
    action: str | None
    cards: list[str]
    handoff: str | None
    reply: str
    llm_seconds: float
    tokens: tuple[int, int]

    def as_json(self) -> dict[str, Any]:
        return {
            "cenario": self.scenario, "volta": self.turn, "cliente": self.guest,
            "veredito": self.verdict, "problemas": self.problems, "extracao": self.extraction,
            "acao": self.action, "cards": self.cards, "passagem": self.handoff,
            "llm_s": round(self.llm_seconds, 2), "tokens": list(self.tokens),
            "resposta": self.reply,
        }  # fmt: skip


def load_scenarios(path: Path = SCENARIOS) -> list[Scenario]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    return [
        Scenario(
            id=item["id"], description=item["descricao"], turns=item["turnos"],
            blocks=[BlockData(b["codigo"], b["entrada"], b["saida"])
                    for b in item.get("bloqueios", [])],
            ci=item.get("ci", True),
        )
        for item in raw
    ]  # fmt: skip


def fixture_catalog(
    path: Path = FIXTURE,
) -> tuple[list[PropertyData], list[RateData], dict[str, str]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    props = [
        PropertyData(**{**p, "modalities": tuple(Modality(m) for m in p["modalities"]),
                        "property_type": p["property_type"]})
        for p in data["properties"]
    ]  # fmt: skip
    rates = [
        RateData(**{**r, "start_date": date.fromisoformat(r["start_date"]),
                    "end_date": date.fromisoformat(r["end_date"])})
        for r in data["rates"]
    ]  # fmt: skip
    return props, rates, data["rules"]


def spreadsheet_catalog(path: Path) -> tuple[list[PropertyData], list[RateData], dict[str, str]]:
    """Planilha completa (fora do git): o importador do produto, com a mesma validação."""
    from app.importer.validate import validate_workbook  # noqa: PLC0415 (só com --planilha)
    from app.importer.workbook import read_workbook  # noqa: PLC0415

    raw, _ = read_workbook(path.read_bytes())
    report = validate_workbook(raw, today=TODAY)
    if report.errors:
        raise SystemExit(f"planilha com {len(report.errors)} erro(s): corrija antes da bateria")
    data = report.data
    return list(data.properties), list(data.rates), dict(data.rules)


def check(spec: dict[str, Any], result: TurnResult) -> list[str]:
    """Problemas da volta segundo as checagens do cenário (lista vazia = passou)."""
    text, low = result.text, result.text.lower()
    cards = [o.property.code for o in result.search.offers] if result.search else []
    problems = []
    wanted = spec.get("contem_algum")
    if wanted and not any(w.lower() in low for w in wanted):
        problems.append(f"sem nenhum de {wanted}")
    problems += [f"contém {w!r}" for w in spec.get("nao_contem", []) if w.lower() in low]
    if spec.get("card") and spec["card"] not in cards:
        problems.append(f"sem card {spec['card']} (cards: {cards})")
    if len(cards) < spec.get("cards_min", 0):
        problems.append(f"{len(cards)} card(s), esperado ≥ {spec['cards_min']}")
    if spec.get("sem_valor") and "R$" in text:
        problems.append("mostrou valor sem tarifa")
    if "passagem" in spec and (result.handoff is not None) != spec["passagem"]:
        problems.append(f"passagem={result.handoff is not None}, esperado {spec['passagem']}")
    return problems


async def run_scenario(
    scenario: Scenario,
    llm: LLMClient,
    catalog_parts: tuple[list[PropertyData], list[RateData], dict[str, str]],
) -> list[TurnRecord]:
    props, rates, rules = catalog_parts
    catalog = Catalog("0" * 64, props, rates, scenario.blocks, rules)
    engine, state = ConversationEngine(llm), ConversationState()
    history: list[HistoryItem] = []
    records = []
    for index, spec in enumerate(scenario.turns):
        guest = str(spec["cliente"])
        started = time.perf_counter()
        result = await engine.run(TurnContext(
            today=TODAY, tenant_name="Lindo Imóveis Litoral", assistant_name="Lia",
            tone="formal", privacy_url="https://exemplo.invalid/privacidade",
            first_response=index == 0, state=state, history=list(history), new_text=guest,
            catalog=catalog, data_fresh=True, modalities=MODALITIES,
        ))  # fmt: skip
        elapsed = time.perf_counter() - started
        problems = check(spec, result)
        verdict = spec.get("nivel", "FALHOU") if problems else "PASSOU"
        records.append(TurnRecord(
            scenario.id, index + 1, guest, verdict, problems, result.extraction,
            str(result.decision.action) if result.decision else None,
            [o.property.code for o in result.search.offers] if result.search else [],
            str(result.handoff.reason) if result.handoff else None, result.text,
            sum(c["latency_ms"] for c in result.llm_calls) / 1000 or elapsed,
            (sum(c["input_tokens"] for c in result.llm_calls),
             sum(c["output_tokens"] for c in result.llm_calls)),
        ))  # fmt: skip
        state = result.state
        history += [HistoryItem(True, guest), HistoryItem(False, result.text)]
    return records


def summary(records: Sequence[TurnRecord], model: str) -> str:
    counts = {level: sum(r.verdict == level for r in records) for level in LEVELS}
    lines = [
        f"# Bateria E2E lindo-imoveis-litoral · {model} · {len(records)} voltas",
        f"PASSOU {counts['PASSOU']} · ALERTA {counts['ALERTA']} · FALHOU {counts['FALHOU']}",
        "",
        "| Cenário | Volta | Cliente | Veredito | Problemas | IA (s) |",
        "|---|---|---|---|---|---|",
    ]
    lines += [
        f"| {r.scenario} | {r.turn} | {r.guest} | {r.verdict} | "
        f"{'; '.join(r.problems) or '—'} | {r.llm_seconds:.1f} |"
        for r in records
    ]
    return "\n".join(lines)


async def run(
    ids: Sequence[str], model: str | None, planilha: Path | None, ci_only: bool = False
) -> list[TurnRecord]:
    llm: LLMClient = FakeLLM() if model is None else live_client(model, fake=False)
    parts = spreadsheet_catalog(planilha) if planilha else fixture_catalog()
    records: list[TurnRecord] = []
    for scenario in load_scenarios():
        if ids and scenario.id not in ids:
            continue
        if ci_only and not scenario.ci:
            continue
        records += await run_scenario(scenario, llm, parts)
    return records


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m tests.e2e.lindo")
    parser.add_argument("cenarios", nargs="*", help="ex.: S05 S10 (vazio = todos)")
    parser.add_argument("--modelo", help="modelo real (provedor pelo ambiente); vazio = FakeLLM")
    parser.add_argument("--planilha", type=Path, help="planilha completa (.xlsx) em vez do recorte")
    parser.add_argument("--saida", type=Path, help="pasta para resumo .md e voltas .jsonl")
    args = parser.parse_args(argv)
    ids = [c.upper() for c in args.cenarios]
    records = asyncio.run(run(ids, args.modelo, args.planilha))
    name = args.modelo or "FakeLLM"
    text = summary(records, name)
    print(text)  # noqa: T201
    if args.saida:
        args.saida.mkdir(parents=True, exist_ok=True)
        (args.saida / f"e2e-{name}.md").write_text(text + "\n", encoding="utf-8")
        with (args.saida / f"e2e-{name}.jsonl").open("w", encoding="utf-8") as out:
            for r in records:
                out.write(json.dumps(r.as_json(), ensure_ascii=False, default=str) + "\n")
    return 1 if any(r.verdict == "FALHOU" for r in records) else 0


if __name__ == "__main__":
    sys.exit(main())
