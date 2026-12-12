"""Portão da pse-suite no CI: o laudo novo só passa se tudo o que ele acusa já foi triado.

A régua NÃO é afrouxada aqui. O laudo sai inteiro (com todos os achados) e este portão só
confronta cada achado com `docs/pse/triagem.yaml`, onde cada item tem classe, motivo e prova:

- achado que não está na triagem → FALHA (achado novo: corrija ou trie com prova);
- item da triagem que não acontece mais → FALHA (triagem velha: o defeito foi corrigido, tire o
  item para o aceite não ficar valendo por inércia);
- check indeterminado fora da lista `indeterminados` da triagem → FALHA;
- laudo fora do schema `laudo-pse-1.0` ou entrada inválida (exit 30) → FALHA.

O casamento é por (check, arquivo, título) — sem a linha, que muda a cada edição do arquivo.

Uso: python -m scripts.pse_gate <laudo.json> <triagem.yaml> [<schema laudo-pse-1.0.json>]
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

INVALID_INPUT = 30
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
    found = problems(laudo, triagem, schema, refs)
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
