"""Regras puras do simulador comercial do operador."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.domain import simulation as sim
from app.domain.modality import Modality

NOW = datetime(2026, 12, 4, 15, 0, tzinfo=UTC)


def test_personas_are_fictitious_and_recognized() -> None:
    assert [p.display for p in sim.PERSONAS] == [
        "+55 00 99999-0001", "+55 00 99999-0002", "+55 00 99999-0003",
    ]  # fmt: skip
    for persona in sim.PERSONAS:
        assert sim.is_simulated_phone(persona.phone) and sim.is_simulated_phone(persona.wa_id)
        assert sim.persona_by_phone(persona.phone) == persona
        assert sim.persona_by_phone(persona.display) == persona
    assert not sim.is_simulated_phone("+5511999990001")  # número real de SP
    assert not sim.is_simulated_phone(None) and not sim.is_simulated_phone("")
    assert sim.persona_by_phone("+5511999990001") is None
    assert sim.persona_by_phone("+5500999990009") is None  # na faixa, mas não é persona
    assert sim.simulated_external_id().startswith(sim.SIMULATED_ID_PREFIX)


def test_scenarios_match_the_sales_script() -> None:
    assert [s.key for s in sim.SCENARIOS] == ["feriado", "sem-datas", "reveillon"]
    assert all(len(s.text) <= sim.MAX_TEXT for s in sim.SCENARIOS)
    assert sim.clean_text("  oi  ") == "oi" and len(sim.clean_text("x" * 2000)) == sim.MAX_TEXT


def test_eligibility_keeps_real_agencies_out() -> None:
    assert sim.eligibility_problem(is_demo=True, accounts=[False]) is None
    assert sim.eligibility_problem(is_demo=False, accounts=[]) is None  # sem número
    assert sim.eligibility_problem(is_demo=False, accounts=[True]) is None  # número de teste
    problem = sim.eligibility_problem(is_demo=False, accounts=[False])
    assert problem is not None and "clientes reais" in problem


def test_status_warning() -> None:
    assert sim.status_warning("active", paused=False) is None
    assert "pausado" in (sim.status_warning("active", paused=True) or "")
    assert "modo sombra" in (sim.status_warning("shadow", paused=False) or "")
    assert "não está atendendo" in (sim.status_warning("onboarding", paused=False) or "")


def test_typing_and_busy_limits() -> None:
    assert sim.typing_state(None, NOW) == sim.Typing(False, False)
    assert sim.typing_state(NOW - timedelta(seconds=5), NOW) == sim.Typing(True, False)
    assert sim.typing_state(NOW - timedelta(seconds=90), NOW) == sim.Typing(True, False)
    assert sim.typing_state(NOW - timedelta(seconds=91), NOW) == sim.Typing(True, True)
    assert sim.busy(NOW - timedelta(minutes=2, seconds=59), NOW)
    assert not sim.busy(NOW - timedelta(minutes=3), NOW) and not sim.busy(None, NOW)


def test_slot_facts_and_required() -> None:
    slots = {"modality": "temporada", "check_in": "2026-12-20", "check_out": "2026-12-24",
             "guests": 4, "neighborhood": "Maitinga", "budget_max_cents": 500000, "pets": True,
             "required": ["piscina", "ar_quartos"]}  # fmt: skip
    facts = {f.label: f.value for f in sim.slot_facts(slots)}
    assert facts == {
        "Modalidade": "Temporada", "Entrada": "20/12/2026", "Saída": "24/12/2026",
        "Noites": "4", "Hóspedes": "4", "Bairro": "Maitinga", "Orçamento máximo": "R$ 5.000,00",
        "Leva pet": "sim",
    }  # fmt: skip
    assert sim.required_labels(slots) == ["piscina", "ar nos quartos"]
    same_day = sim.slot_facts(
        {"modality": "temporada", "check_in": "2026-12-20", "check_out": "2026-12-20"}
    )
    assert "Noites" not in {f.label for f in same_day}  # check-in = check-out


def test_slot_facts_without_dates_for_sale_rent_and_undefined() -> None:
    undefined = {f.label: f.value for f in sim.slot_facts({})}
    assert undefined == {"Modalidade": "A definir", "Tipo": "—", "Bairro": "—",
                         "Quartos (mín.)": "—"}  # fmt: skip
    sale = {"modality": "venda", "property_type": "casa", "neighborhood": "Maitinga",
            "bedrooms_min": 3, "budget_max_cents": 90_000_000, "guests": 3}  # fmt: skip
    facts = {f.label: f.value for f in sim.slot_facts(sale)}
    assert facts == {"Modalidade": "Venda", "Tipo": "Casa", "Bairro": "Maitinga",
                     "Quartos (mín.)": "3", "Valor máximo": "R$ 900.000,00"}  # fmt: skip
    rent = {"modality": "locacao_anual", "budget_max_cents": 500_000}
    labels = {f.label: f.value for f in sim.slot_facts(rent)}
    assert labels["Modalidade"] == "Locação anual"
    assert labels["Aluguel máximo"] == "R$ 5.000,00/mês" and "Entrada" not in labels


def test_scenarios_follow_tenant_modalities() -> None:
    season = [s.key for s in sim.scenarios_for((Modality.TEMPORADA,))]
    assert season == ["feriado", "sem-datas", "reveillon"]
    both = [s.key for s in sim.scenarios_for((Modality.LOCACAO_ANUAL, Modality.VENDA))]
    assert both == ["ambigua", "anual", "compra", "visita"]
    assert [s.key for s in sim.scenarios_for((Modality.VENDA,))] == ["compra", "visita"]
    all_three = [s.key for s in sim.scenarios_for(tuple(Modality))]
    assert all_three[0] == "ambigua" and "feriado" in all_three and "visita" in all_three


def test_price_and_capacity_labels_and_criteria() -> None:
    sale = {"price_cents": 198_000_000, "condo_fee_cents": 218_000, "iptu_cents": 66_000}
    assert sim.price_label("venda", sale, {}) == (
        "Venda: R$ 1.980.000,00 · Cond. R$ 2.180,00 · IPTU R$ 660,00/mês"
    )
    margin = {"price_cents": 85_000_000, "iptu_cents": 18_000, "within_margin": True}
    assert sim.price_label("venda", margin, {}) == (
        "Venda: R$ 850.000,00 · Cond. Não informado · IPTU R$ 180,00/mês · até 10% acima do valor"
    )
    rent = {"price_cents": 380_000, "condo_fee_cents": None, "iptu_cents": 26_000}
    assert sim.price_label("locacao_anual", rent, {}) == (
        "Aluguel: R$ 3.800,00/mês · Cond. Não informado · IPTU R$ 260,00/mês"
    )
    season = {"total_cents": 480_000}
    stay = {"check_in": "2026-12-20", "check_out": "2026-12-24"}
    assert sim.price_label("temporada", season, stay) == "Total: R$ 4.800,00 (4 diárias)"
    assert sim.price_label("temporada", {}, {}) == "Total: R$ 0,00"  # nunca nulo
    assert sim.capacity_label("temporada", 6) == "até 6 pessoas"
    assert sim.capacity_label("temporada", 1) == "até 1 pessoa"
    assert sim.capacity_label("venda", 6) is None
    assert sim.capacity_label("locacao_anual", 6) is None
    assert sim.capacity_label("temporada", None) is None
    criteria = sim.search_criteria({"modality": "locacao_anual", "property_type": "apartamento",
                                    "bedrooms_min": 2, "required": ["pet"],
                                    "budget_max_cents": 500_000})  # fmt: skip
    assert criteria == "Locação anual · Apartamento · 2+ quartos · aceita pet · até R$ 5.000,00/mês"
    assert "sem pedir datas" in sim.decision_explanation(
        {"decision": {"action": "search"}, "search": {"modality": "venda", "results": [{}]}}
    )
    asked = sim.decision_explanation({"decision": {"action": "ask", "missing": ["modality"]}})
    assert "sem pedir datas" in asked
    refused = sim.decision_explanation({"decision": {"action": "unsupported_modality"}})
    assert "não atende" in refused


def test_decision_explanations() -> None:
    def explain(**payload: object) -> str:
        return sim.decision_explanation(payload)

    ask = explain(decision={"action": "ask", "missing": ["check_in", "check_out"]})
    assert ask == "Faltam data de entrada, data de saída: pede o período antes de falar de valores."
    assert explain(decision={"action": "ask", "missing": ["guests"]}).startswith("Falta número")
    search = {"results": [{"code": "A"}], "data_stale": True, "over_budget": True}
    found = explain(decision={"action": "search"}, search=search)
    assert "1 imóvel disponível" in found and "desatualizada" in found and "orçamento" in found
    assert explain(decision={"action": "handoff", "reason": "negotiate"}) == (
        "Passa ao corretor: quer negociar valor."
    )
    assert "IA fora do ar" in explain(llm_unavailable=True, decision={"action": None})
    assert "recusada pelo esquema" in explain(decision={"action": None})
    assert "qual" in explain(decision={"action": "ask_reference"})


def test_validator_ai_and_nightly_notes() -> None:
    assert sim.validator_note({}) is None
    assert "aprovadas" in (sim.validator_note({"validator": {"rejections": []}}) or "")
    assert "2ª" in (sim.validator_note({"validator": {"rejections": [["numero"]]}}) or "")
    assert "fixas" in (sim.validator_note({"validator": {"fallback": True}}) or "")
    model = "qwen2.5:7b"
    calls = [{"model": model, "latency_ms": 1200}, {"model": model, "latency_ms": 300}]
    assert sim.ai_note({"llm_calls": calls}) == "IA consultada 2 vezes (qwen2.5:7b) em 1,5 s."
    assert sim.ai_note({}) is None
    assert sim.nightly_reference(400000, "2026-12-20", "2026-12-24") == (
        "R$ 1.000,00 por noite (média)"
    )
    assert sim.nightly_reference(400000, "2026-12-20", "2026-12-20") is None
    assert sim.nightly_reference(0, "2026-12-20", "2026-12-24") is None


def test_extraction_summary_and_search_criteria() -> None:
    assert "recusada" in sim.extraction_summary(None)[0]
    lines = sim.extraction_summary({
        "intent": "search", "refers_to": "CASA1", "attribute_asked": "piscina aquecida",
        "slots_update": {"check_in": "2026-12-20", "check_out": "2026-12-24", "guests": 4,
                         "neighborhood": "Indaiá", "budget_max_brl": 3000,
                         "required": ["churrasqueira", "pet"]},
    })  # fmt: skip
    assert lines == [
        "Intenção: Procura imóvel",
        "Anotado: entrada 20/12/2026; saída 24/12/2026; 4 hóspedes; bairro Indaiá; "
        "até R$ 3.000,00; exige churrasqueira, aceita pet",
        "Refere-se a: CASA1",
        "Perguntou sobre: piscina aquecida",
    ]
    criteria = sim.search_criteria({"check_in": "2026-12-20", "check_out": "2026-12-24",
                                    "guests": 1, "required": ["wifi"],
                                    "budget_max_cents": 100000})  # fmt: skip
    assert criteria == "20/12/2026 a 24/12/2026 · 1 hóspede · wi-fi · até R$ 1.000,00"


def test_event_details_never_show_raw_data() -> None:
    assumed = sim.event_details("handoff_assumed", {"via": "panel", "handoff_id": "x"}, "{...}")
    assert assumed == ["Corretor assumiu pelo painel."]
    assert sim.event_details("simulator_reset", {}, "") == ["Conversa de teste apagada."]
    assert sim.event_details("rate_limit_notice", {}, '{"reason": "anti_abuso"}') == []
    assert sim.event_details("opt_out_confirmed", {}, "PARAR") == ["PARAR"]
