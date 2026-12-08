# Cotação determinística por código citado e recálculo (D068).
# Valor, pacote, bloqueio e aviso legal vêm só do cálculo — nunca do LLM.
from __future__ import annotations

from datetime import date
from typing import Any

from app.domain.catalog import BlockData, PropertyData, PropertyType, RateData
from app.domain.decision import Action, Decision
from app.domain.extraction import nights_from_text
from app.domain.modality import Modality
from app.domain.render import LEGAL_NOTICE, QUOTE_UNAVAILABLE
from app.domain.state import ConversationState
from app.workers.engine import Catalog, ConversationEngine, TurnContext, TurnResult

TODAY = date(2026, 12, 7)
TEMP = (Modality.TEMPORADA,)

elem: dict[str, Any] = {
    "code": "AP265",
    "title": "Apartamento para Temporada, Bertioga",
    "neighborhood": "Riviera de São Lourenço",
    "photos_url": None,
    "max_guests": 6,
    "bedrooms": 3,
    "suites": 1,
    "bathrooms": 2,
    "parking_spots": 2,
    "has_pool": True,
    "accepts_pets": None,
    "allows_parties": None,
    "ac_in_bedrooms": None,
    "has_wifi": None,
    "has_barbecue": None,
    "beach_distance_m": None,
    "public_notes": None,
    "modalities": TEMP,
    "property_type": PropertyType.APARTAMENTO,
}
PROP = PropertyData(**elem)


def rate(
    code: str,
    start: date,
    end: date,
    daily: int,
    *,
    min_nights: int = 1,
    pkg_name: str | None = None,
    pkg_cents: int | None = None,
    closed: bool = False,
    cleaning: int = 0,
) -> RateData:
    return RateData(
        property_code=code,
        start_date=start,
        end_date=end,
        daily_cents=daily,
        min_nights=min_nights,
        package_name=pkg_name,
        package_cents=pkg_cents,
        package_closed=closed,
        cleaning_fee_cents=cleaning,
    )


RATE_REVEILLON = rate(
    "AP265",
    date(2026, 12, 28),
    date(2027, 1, 3),
    460_000,
    min_nights=10,
    pkg_name="Reveillon",
    pkg_cents=4_025_000,
    closed=True,
)
RATE_JAN = rate("AP265", date(2027, 1, 4), date(2027, 2, 5), 85_000)
RATE_FEV = rate("AP265", date(2027, 2, 5), date(2027, 2, 14), 120_000)
ALL_RATES = [RATE_REVEILLON, RATE_JAN, RATE_FEV]

CATALOG = Catalog("0" * 64, [PROP], ALL_RATES, [])
BLOCKED_CATALOG = Catalog(
    "0" * 64,
    [PROP],
    ALL_RATES,
    [BlockData("AP265", date(2026, 12, 28), date(2027, 1, 2))],
)

ENGINE = ConversationEngine(None)  # type: ignore[arg-type]


def ctx(
    state: ConversationState,
    text: str | None = None,
    catalog: Catalog | None = None,
    modality: Modality = Modality.TEMPORADA,
) -> TurnContext:
    return TurnContext(
        today=TODAY,
        tenant_name="Lindo Imóveis Litoral",
        assistant_name="Lia",
        tone="formal",
        privacy_url="https://x/p",
        first_response=False,
        state=state,
        history=[],
        new_text=text,
        catalog=catalog if catalog is not None else CATALOG,
        data_fresh=True,
        modalities=(modality,),
    )


def dec(action: Action, state: ConversationState, code: str | None = None) -> Decision:
    return Decision(action=action, state=state, property_code=code)


def st(
    ci: date | None = None,
    co: date | None = None,
    guests: int | None = None,
    active: str | None = None,
    modality: Modality = Modality.TEMPORADA,
) -> ConversationState:
    base = ConversationState()
    slots = base.slots.model_copy(
        update={
            "check_in": ci,
            "check_out": co,
            "guests": guests,
            "modality": modality,
        }
    )
    return base.model_copy(update={"slots": slots, "active_listing_code": active})


def run_quote(
    state: ConversationState,
    text: str | None = None,
    code: str | None = None,
    action: Action = Action.ASK,
    catalog: Catalog | None = None,
) -> TurnResult | None:
    return ENGINE._focused_quote(ctx(state, text, catalog=catalog), dec(action, state, code))


def test_citacao_por_codigo_com_datas_cota_o_pacote() -> None:
    state = st(ci=date(2026, 12, 28), co=date(2027, 1, 3), guests=6)
    result = run_quote(state, text="quanto fica o AP265?", code="AP265")
    assert result is not None
    assert result.text.endswith(LEGAL_NOTICE)
    assert result.search_query is not None
    assert result.search_query["property_code"] == "AP265"
    assert result.state.last_offered == ["AP265"]
    assert "Pacote *Reveillon*" in result.text
    assert "40.250,00" in result.text
    assert "Estimativa" in result.text
    assert "(6 noites" in result.text
    assert result.state.active_listing_code == "AP265"


def test_travessia_de_faixas_soma_as_diarias_certas() -> None:
    state = st(ci=date(2027, 2, 3), co=date(2027, 2, 10), guests=4)
    result = run_quote(state, text="quanto fica de 03/02 a 10/02?", code="AP265")
    assert result is not None
    assert "7.700,00" in result.text
    assert "(7 noites" in result.text


def test_imovel_bloqueado_devolve_aviso_explicite_sem_valor() -> None:
    state = st(ci=date(2026, 12, 28), co=date(2027, 1, 2), guests=4)
    result = run_quote(
        state, text="quanto fica o AP265 no reveillon?", code="AP265", catalog=BLOCKED_CATALOG
    )
    assert result is not None
    assert result.text == QUOTE_UNAVAILABLE
    assert "R$" not in result.text
    assert result.state.active_listing_code == "AP265"
    assert result.state.last_offered == []


def test_recotacao_por_duracao_sem_citar_codigo() -> None:
    state = st(ci=date(2027, 1, 10), guests=4, active="AP265")
    result = run_quote(state, text="e se fossem 6 noites?")
    assert result is not None
    assert "(6 noites" in result.text
    assert result.text.endswith(LEGAL_NOTICE)
    assert result.search_query is not None
    assert result.search_query["property_code"] == "AP265"


def test_recotacao_exige_duracao_e_foco() -> None:
    sem_noites = st(ci=date(2027, 1, 10), active="AP265")
    assert run_quote(sem_noites, text="e agora?") is None
    sem_foco = st(ci=date(2027, 1, 10), guests=4)
    assert run_quote(sem_foco, text="e se fossem 6 noites?") is None


def test_passagem_ao_corretor_nao_interferida() -> None:
    state = st(ci=date(2026, 12, 28), co=date(2027, 1, 3), guests=6)
    assert run_quote(state, action=Action.HANDOFF, code="AP265") is None


def test_modalidade_errada_nao_cota() -> None:
    state = st(ci=date(2026, 12, 28), co=date(2027, 1, 3), guests=6, modality=Modality.VENDA)
    assert run_quote(state, code="AP265") is None


def test_nights_from_text() -> None:
    assert nights_from_text("ficar 6 noites") == 6
    assert nights_from_text("quero 30 noites") == 30
    assert nights_from_text("99 noites") is None
    assert nights_from_text("0 noites") is None
