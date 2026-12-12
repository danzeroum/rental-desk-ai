"""Portão da pse-suite no CI: o laudo novo só passa se tudo o que ele acusa já foi triado.

A régua NÃO é afrouxada aqui. O laudo sai inteiro (com todos os achados) e este portão só
confronta cada achado com `docs/pse/triagem.yaml`, onde cada item tem classe, motivo e prova:

- achado que não está na triagem → FALHA (achado novo: corrija ou trie com prova);
- item da triagem que não acontece mais → FALHA (triagem velha: o defeito foi corrigido, tire o
  item para o aceite não ficar valendo por inércia);
- check indeterminado fora da lista `indeterminados` da triagem → FALHA;
- laudo fora do schema `laudo-pse-1.0` ou entrada inválida (exit 30) → FALHA;
- `aceite_de_risco` sem ratificação completa (status, quem, quando, prazo de revisão,
  justificativa) → FALHA; com `today`, aceite cujo prazo de revisão já passou → FALHA (o aceite
  vence e volta para o dono do produto decidir).

O casamento é por (check, arquivo, título) — sem a linha, que muda a cada edição do arquivo.

Uso: python -m scripts.pse_gate <laudo.json> <triagem.yaml> [<schema laudo-pse-1.0.json>]
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import yaml

INVALID_INPUT = 30
RISK = "aceite_de_risco"
RATIFICATION_FIELDS = (
    "status", "ratificado_por", "data_ratificacao", "prazo_revisao", "justificativa",
)  # fmt: skip
ARGS_WITH_SCHEMA = 4


@dataclass(frozen=True)
class Key:
    check: str
    arquivo: str
    titulo: str

    def __str__(self) -> str:
        return f"{self.check} {self.arquivo} — {self.titulo}"


def finding_keys(laudo: dict[str, Any]) -> set[Key]:
    return {
        Key(str(f["check_id"]), str(f.get("arquivo") or ""), str(f["titulo"]))
        for f in laudo.get("findings", [])
    }


def triaged_keys(triagem: dict[str, Any]) -> set[Key]:
    return {
        Key(str(item["check"]), str(item["arquivo"]), str(item["titulo"]))
        for item in triagem.get("achados", [])
    }


def indeterminate_ids(laudo: dict[str, Any]) -> set[str]:
    return {str(x.get("check_id") or x.get("id")) for x in laudo.get("checks_indeterminados", [])}


def problems(
    laudo: dict[str, Any],
    triagem: dict[str, Any],
    schema: dict[str, Any] | None = None,
    refs: tuple[dict[str, Any], ...] = (),
    today: date | None = None,
) -> list[str]:
    out: list[str] = []
    if laudo.get("exit_code") == INVALID_INPUT:
        out.append("laudo com entrada inválida (exit 30): confira tests/qa/*.yaml e o manifesto")
    if schema is not None:
        out += _schema_errors(laudo, schema, refs)
    found, triaged = finding_keys(laudo), triaged_keys(triagem)
    out += [f"achado novo, sem triagem: {k}" for k in sorted(found - triaged, key=str)]
    out += [f"triagem velha, o achado sumiu: {k}" for k in sorted(triaged - found, key=str)]
    allowed = {str(i["check"]) for i in triagem.get("indeterminados", [])}
    out += [
        f"check indeterminado sem justificativa na triagem: {c}"
        for c in sorted(indeterminate_ids(laudo) - allowed)
    ]
    return out + ratification_problems(triagem, today)


def _risk_items(triagem: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    items = [
        *((str(Key(str(i["check"]), str(i["arquivo"]), str(i["titulo"]))), i)
          for i in triagem.get("achados", [])),
        *((f"indeterminado {i['check']}", i) for i in triagem.get("indeterminados", [])),
        *((f"aceite {i.get('id')}", i) for i in triagem.get("aceites_sem_achado", [])),
    ]  # fmt: skip
    return [(label, item) for label, item in items if item.get("classe") == RISK]


def ratification_problems(triagem: dict[str, Any], today: date | None = None) -> list[str]:
    """Aceite de risco só vale ratificado por gente, com data e prazo; vencido, volta a reprovar."""
    out: list[str] = []
    for label, item in _risk_items(triagem):
        ratification = item.get("ratificacao")
        if not isinstance(ratification, dict):
            out.append(f"aceite de risco sem ratificação: {label}")
            continue
        missing = [f for f in RATIFICATION_FIELDS if not str(ratification.get(f) or "").strip()]
        if missing:
            out.append(f"ratificação incompleta ({', '.join(missing)}): {label}")
            continue
        try:
            signed = date.fromisoformat(str(ratification["data_ratificacao"]))
            review = date.fromisoformat(str(ratification["prazo_revisao"]))
        except ValueError:
            out.append(f"ratificação com data inválida (use AAAA-MM-DD): {label}")
            continue
        if review < signed:
            out.append(f"prazo de revisão anterior à ratificação: {label}")
        elif today is not None and review < today:
            out.append(f"aceite vencido em {review.isoformat()}, revise com o dono: {label}")
    return out


def _schema_errors(
    laudo: dict[str, Any], schema: dict[str, Any], refs: tuple[dict[str, Any], ...]
) -> list[str]:
    """Valida offline: os `$ref` (finding-1.0) resolvem pelos schemas vizinhos, nunca pela rede."""
    # Import tardio de propósito: jsonschema/referencing vêm com a pse-suite, não com o app.
    import jsonschema  # type: ignore[import-untyped,import-not-found,unused-ignore]  # noqa: PLC0415
    from referencing import Registry  # type: ignore[import-not-found,unused-ignore]  # noqa: PLC0415
    from referencing.jsonschema import DRAFT7  # type: ignore[import-not-found,unused-ignore]  # noqa: PLC0415

    registry = Registry().with_resources(
        (str(ref["$id"]), DRAFT7.create_resource(ref)) for ref in (schema, *refs) if "$id" in ref
    )
    validator = jsonschema.Draft7Validator(schema, registry=registry)
    return [f"laudo fora do schema: {e.message}" for e in validator.iter_errors(laudo)]


def main(argv: list[str]) -> int:
    if len(argv) not in (ARGS_WITH_SCHEMA - 1, ARGS_WITH_SCHEMA):
        print(__doc__, file=sys.stderr)
        return 2
    laudo = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
    triagem = yaml.safe_load(Path(argv[2]).read_text(encoding="utf-8")) or {}
    schema, refs = None, ()
    if len(argv) == ARGS_WITH_SCHEMA:
        schema_path = Path(argv[3])
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        refs = tuple(
            json.loads(p.read_text(encoding="utf-8"))
            for p in sorted(schema_path.parent.glob("*.json"))
            if p != schema_path
        )
    today = datetime.now(ZoneInfo("America/Sao_Paulo")).date()
    found = problems(laudo, triagem, schema, refs, today=today)
    for line in found:
        print(f"PSE: {line}", file=sys.stderr)
    total = len(laudo.get("findings", []))
    if found:
        print(f"PSE: portão REPROVADO ({len(found)} pendência(s); {total} achados no laudo)")
        return 1
    print(f"PSE: portão ok — {total} achados no laudo, todos triados em {argv[2]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
