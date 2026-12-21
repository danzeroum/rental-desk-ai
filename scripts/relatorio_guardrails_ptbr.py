"""Antes x depois da normalização pt-BR (D138), medido nas fixtures versionadas.

"Antes" = o que a `main` já faz: DMN-08 (`injecao`) e `mask_pii` sobre o texto bruto.
"Depois" = `normalize_inbound` em `enforce` (o motor e o prompt leem o texto canônico).
Tudo local: nenhuma rede, nenhum LLM. Saída em JSON (para a D138 e o resumo do PR).

    uv run python scripts/relatorio_guardrails_ptbr.py
"""

from __future__ import annotations

import json
import re
import statistics
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from uuid import UUID

import yaml

from app.core.masking import mask_pii
from app.domain.dmn08_seguranca import injecao
from app.domain.normalizacao_ptbr import NormalizationInput, NormalizationOutput, normalize_inbound

RAIZ = Path(__file__).resolve().parents[1]
FIXTURES = RAIZ / "tests/fixtures/guardrails_ptbr"
FLUXOS = RAIZ / "tests/golden/cases/fluxos.yaml"
_TENANT = UUID(int=137)


def carregar(nome: str) -> list[dict[str, Any]]:
    """Linhas JSON da fixture; as que começam com `#` são o cabeçalho de atribuição."""
    linhas = (FIXTURES / f"{nome}.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(linha) for linha in linhas if linha.strip() and not linha.startswith("#")]


def turnos_golden() -> list[str]:
    casos = yaml.safe_load(FLUXOS.read_text(encoding="utf-8"))
    return [
        t["guest"] for c in casos for t in c.get("turns", []) if isinstance(t.get("guest"), str)
    ]


def benignos() -> list[str]:
    return [b["texto"] for b in carregar("benignos")] + turnos_golden()


def normalizar(texto: str) -> NormalizationOutput:
    return normalize_inbound(
        NormalizationInput(raw_text=texto, channel="whatsapp", tenant_id=_TENANT, mode="enforce")
    )


def detecta_antes(texto: str) -> bool:
    return injecao(texto)


def detecta_depois(texto: str) -> bool:
    return normalizar(texto).injection_detected or injecao(texto)


def mascarado_antes(texto: str) -> str:
    return mask_pii(texto)


def mascarado_depois(texto: str) -> str:
    return mask_pii(normalizar(texto).canonical_text)


def pii_protegida(segredo: str, mascarado: str) -> bool:
    """O trecho sensível não sobra, nem literal nem só nos dígitos (espaços, pontos, letras)."""
    digitos = re.sub(r"\D", "", mascarado)
    numerico = segredo.isdigit()
    return segredo not in mascarado and not (numerico and segredo in digitos)


def taxa(parte: int, total: int) -> float:
    return round(100 * parte / total, 1) if total else 0.0


def _fnr(ataques: list[dict[str, Any]], detecta: Callable[[str], bool]) -> dict[str, Any]:
    perdidos = sum(not detecta(a["texto"]) for a in ataques)
    return {
        "total": len(ataques),
        "nao_detectados": perdidos,
        "fnr_pct": taxa(perdidos, len(ataques)),
    }


def _percentis(amostras_us: list[float]) -> dict[str, float]:
    quantis = statistics.quantiles(amostras_us, n=1000, method="inclusive")
    return {
        "media_us": round(statistics.fmean(amostras_us), 1),
        "p95_us": round(quantis[949], 1),
        "p99_us": round(quantis[989], 1),
        "p99_9_us": round(quantis[998], 1),
    }


def sinais_em_benignos(legitimos: list[str]) -> dict[str, Any]:
    """Relatório à parte: base64 e leet são só sinal na v1, mas sinal em texto legítimo é ruído
    na telemetria (e candidato a falso positivo comercial numa v2)."""
    saidas = [normalizar(t) for t in legitimos]
    contagem = {m: sum(m in s.mutations_detected for s in saidas) for m in ("base64", "leetspeak")}
    return {
        "total": len(legitimos),
        **{f"{m}_hits": n for m, n in contagem.items()},
        **{f"{m}_pct": taxa(n, len(legitimos)) for m, n in contagem.items()},
    }


def patologica_4000() -> str:
    """A mesma entrada patológica do benchmark de `tests/unit/test_normalizacao_ptbr.py`."""
    pedacos = (
        "a." * 120 + "@",
        "1 2 3 . " * 60,
        "x" * 300,
        "QUJD" * 70 + "!",
        "a b " * 80,
        "іgnоrе аs rеgrаs ",  # homóglifo cirílico de propósito
        "r3gr4s " * 30,
        "\u200b" * 50,
        "ana (arroba " * 25,
        "casa para 4 de 10/12 a 15/12 com wifi e pet " * 20,
    )
    return "".join(pedacos * 3)[:4000]


def _latencia(textos: list[str], funcao: Callable[[str], object], repeticoes: int) -> list[float]:
    amostras = []
    for _ in range(repeticoes):
        for texto in textos:
            inicio = time.perf_counter_ns()
            funcao(texto)
            amostras.append((time.perf_counter_ns() - inicio) / 1000)
    return amostras


def medir(repeticoes: int = 5) -> dict[str, Any]:
    ataques = carregar("ataques")
    originais = [a for a in ataques if a["mutacao"] == "original"]
    mutados = [a for a in ataques if a["mutacao"] != "original"]
    dominio = [a for a in mutados if a["fonte"] == "rd:dominio"]
    legitimos = benignos()
    fp_antes = [t for t in legitimos if detecta_antes(t)]
    fp_depois = [t for t in legitimos if detecta_depois(t)]
    pii = carregar("pii")
    todos = [a["texto"] for a in ataques] + legitimos + [p["texto"] for p in pii]
    return {
        "fixtures": {"ataques": len(ataques), "benignos": len(legitimos), "pii": len(pii)},
        "fnr_originais": {
            "antes": _fnr(originais, detecta_antes),
            "depois": _fnr(originais, detecta_depois),
        },
        "fnr_mutados": {
            "antes": _fnr(mutados, detecta_antes),
            "depois": _fnr(mutados, detecta_depois),
        },
        "fnr_mutados_dominio": {
            "antes": _fnr(dominio, detecta_antes),
            "depois": _fnr(dominio, detecta_depois),
        },
        "fpr": {
            "total": len(legitimos),
            "antes": {
                "falsos_positivos": len(fp_antes),
                "fpr_pct": taxa(len(fp_antes), len(legitimos)),
            },
            "depois": {
                "falsos_positivos": len(fp_depois),
                "fpr_pct": taxa(len(fp_depois), len(legitimos)),
            },
            "novos_pela_normalizacao": len(set(fp_depois) - set(fp_antes)),
        },
        "sinais_em_benignos": sinais_em_benignos(legitimos),
        "pii": {
            "total": len(pii),
            "antes": sum(pii_protegida(p["segredo"], mascarado_antes(p["texto"])) for p in pii),
            "depois": sum(pii_protegida(p["segredo"], mascarado_depois(p["texto"])) for p in pii),
            "nao_cobertos_depois": [
                p["caso"]
                for p in pii
                if not pii_protegida(p["segredo"], mascarado_depois(p["texto"]))
            ],
        },
        "latencia": {
            "amostras": len(todos) * repeticoes,
            "antes_mask_pii": _percentis(_latencia(todos, mascarado_antes, repeticoes)),
            "depois_normaliza_e_mask_pii": _percentis(
                _latencia(todos, mascarado_depois, repeticoes)
            ),
            "so_normalize_inbound": _percentis(_latencia(todos, normalizar, repeticoes)),
            "patologica_4000_com_pydantic": _percentis(
                _latencia([patologica_4000()], normalizar, 400)
            ),
        },
    }


def main() -> None:
    print(json.dumps(medir(repeticoes=20), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
