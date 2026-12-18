"""Agregação pura do resumo do test-drive (D119): mesma entrada, mesmo JSON."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from app.domain import demo_summary as ds
from app.domain.hours import BusinessHours

MONDAY_10H = datetime(2026, 11, 23, 13, 0, tzinfo=UTC)  # 10h em São Paulo
MONDAY_22H = datetime(2026, 11, 24, 1, 0, tzinfo=UTC)
HOURS = BusinessHours.from_json({str(d): [["09:00", "18:00"]] for d in range(5)})


def _turn(**fields: Any) -> ds.Turn:
    base: dict[str, Any] = {
        "action": None, "requested_modality": None, "search_modality": None,
        "searched": False, "validator_rejected": False,
    }  # fmt: skip
    return ds.Turn(**(base | fields))


def _facts(**overrides: Any) -> ds.Facts:
    base: dict[str, Any] = {
        "tenant_name": "Imobiliária Exemplo", "link_id": "l1", "mode": "cliente",
        "created_at": MONDAY_10H, "expires_at": MONDAY_22H, "visitors": 0, "visits": 0,
        "messages_used": 0, "max_messages": 200, "inbound": 0, "answered": 0,
        "first_inbound": (), "hours": HOURS, "turns": (), "shown_codes": (), "titles": {},
        "handoff_reasons": (), "modalities": ("temporada",),
    }  # fmt: skip
    return ds.Facts(**(base | overrides))


def test_empty_link_is_all_zero_and_shows_offered_modalities() -> None:
    summary = ds.summarize(_facts(modalities=("temporada", "venda")))

    assert summary["modalidades"] == {"temporada": 0, "venda": 0}
    assert summary["mensagens"]["uso_percentual"] == 0
    assert summary["imoveis_mais_mostrados"] == []
    assert summary["passagens"] == {"total": 0, "por_motivo": []}
    assert summary["recusas_seguras"] == {
        "total": 0, "fora_de_escopo": 0, "fora_da_regiao": 0, "modalidade_nao_atendida": 0,
        "frases_barradas_pelo_validador": 0,
    }  # fmt: skip


def test_turn_modality_prefers_request_then_search_then_season() -> None:
    assert _turn(requested_modality="venda", search_modality="locacao_anual").modality == "venda"
    assert _turn(search_modality="locacao_anual", searched=True).modality == "locacao_anual"
    assert _turn(searched=True).modality == "temporada"
    assert _turn().modality is None


def test_turn_from_audit_reads_only_structured_fields() -> None:
    payload = {
        "decision": {"action": "out_of_scope", "requested_modality": "venda"},
        "search": {"modality": "venda", "results": []},
        "validator": {"rejections": [["numero"]]},
        "extraction": {"texto": "livre"},
    }
    turn = ds.Turn.from_audit(payload)
    assert turn == _turn(
        action="out_of_scope", requested_modality="venda", search_modality="venda",
        searched=True, validator_rejected=True,
    )  # fmt: skip
    assert ds.Turn.from_audit({}) == _turn()


def test_counts_refusals_modalities_and_off_hours() -> None:
    turns = (
        _turn(action="out_of_scope"),
        _turn(action="out_of_region"),
        _turn(action="unsupported_modality", requested_modality="venda"),
        _turn(action="search", searched=True, validator_rejected=True),
        _turn(action="handoff"),
    )
    summary = ds.summarize(
        _facts(turns=turns, first_inbound=(MONDAY_10H, MONDAY_22H), messages_used=3)
    )

    assert summary["recusas_seguras"]["total"] == 3
    assert summary["recusas_seguras"]["frases_barradas_pelo_validador"] == 1
    assert summary["modalidades"] == {"temporada": 1, "venda": 1}
    assert summary["conversas"] == {"total": 2, "fora_do_horario": 1, "no_horario": 1}
    assert summary["mensagens"]["uso_percentual"] == 2


def test_top_properties_rank_cut_and_short_titles() -> None:
    codes = [f"C{n:02d}" for n in range(12) for _ in range(n + 1)]
    titles = {"C11": "Casa " + "muito " * 20 + "grande", "C10": "Apto"}
    top = ds.summarize(_facts(shown_codes=codes, titles=titles))["imoveis_mais_mostrados"]

    assert len(top) == ds.TOP_PROPERTIES
    assert [p["codigo"] for p in top[:2]] == ["C11", "C10"]
    assert top[0]["vezes"] == 12 and len(top[0]["titulo_curto"]) <= ds.SHORT_TITLE
    assert top[0]["titulo_curto"].endswith("…") and top[1]["titulo_curto"] == "Apto"
    assert top[-1]["titulo_curto"] == ""  # sem título no snapshot: vazio, nunca inventado


def test_ties_are_ordered_by_code_and_handoffs_by_count() -> None:
    summary = ds.summarize(
        _facts(shown_codes=("B1", "A1"), handoff_reasons=("visit", "choose", "visit", "x"))
    )
    assert [p["codigo"] for p in summary["imoveis_mais_mostrados"]] == ["A1", "B1"]
    assert summary["passagens"] == {
        "total": 4,
        "por_motivo": [
            {"motivo": "visit", "rotulo": "Visita", "quantidade": 2},
            {"motivo": "choose", "rotulo": "Escolheu um imóvel", "quantidade": 1},
            {"motivo": "x", "rotulo": "Outro motivo", "quantidade": 1},
        ],
    }


def test_deterministic_json() -> None:
    facts = _facts(shown_codes=("A1", "B1", "A1"), turns=(_turn(searched=True),))
    first = json.dumps(ds.summarize(facts), ensure_ascii=False)
    assert first == json.dumps(ds.summarize(facts), ensure_ascii=False)
    assert "Imobiliária Exemplo" in first
