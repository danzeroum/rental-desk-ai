"""Suíte dedicada ao resolvedor determinístico de datas relativas e feriados (D067).

Cobre os 10 padrões obrigatórios do motor de temporada mais a tabela de feriados.
O relógio é sempre injetável (`today` fixo por caso): mesma entrada, mesma saída.
"""

from datetime import date

import pytest

from app.domain.extraction import Extraction, IntentKind, SlotsUpdate
from app.domain.holidays import (
    RelativeResult,
    Span,
    date_range_from_text,
    fixed_holiday_dates,
    ground_dates,
    movable_spans,
)


def span(start: str, end: str) -> Span:
    return Span(date.fromisoformat(start), date.fromisoformat(end))


def result(start: str | None, end: str | None, ambiguous: bool = False) -> RelativeResult:
    return RelativeResult(
        date.fromisoformat(start) if start else None,
        date.fromisoformat(end) if end else None,
        ambiguous=ambiguous,
    )


class TestFeriadosCalculadosEmCodigo:
    """Regra-base: qualquer ano, sem hardcode de um único ano."""

    def test_pascoa_e_corpus_conhecidos(self) -> None:
        assert movable_spans(2026)["pascoa"].start == date(2026, 4, 3)
        assert movable_spans(2026)["corpus_christi"].start == date(2026, 6, 4)
        assert movable_spans(2027)["corpus_christi"].start == date(2027, 5, 27)

    def test_carnaval_tabela_por_ano(self) -> None:
        assert movable_spans(2027)["carnaval"] == span("2027-02-05", "2027-02-10")

    def test_fixos_do_litoral_de_sp(self) -> None:
        days = dict(fixed_holiday_dates(2027))
        assert days[date(2027, 1, 25)] == "Aniversário de São Paulo"
        assert days[date(2027, 7, 9)] == "Revolução Constitucionalista"
        assert days[date(2027, 11, 20)] == "Consciência Negra"


class TestPadrao1FimDeSemana:
    def test_quarta_esse_fds_vira_sexta_a_domingo(self) -> None:
        got = date_range_from_text("esse fim de semana", date(2026, 11, 25))
        assert got == result("2026-11-27", "2026-11-29")  # D080: sai no domingo

    def test_sabado_ja_iniciado_fica_no_proprio_fds(self) -> None:
        got = date_range_from_text("esse fim de semana", date(2026, 11, 28))
        assert got == result("2026-11-28", "2026-11-29")

    def test_proximo_fds_na_quarta(self) -> None:
        got = date_range_from_text("próximo fds", date(2026, 11, 25))
        assert got == result("2026-11-27", "2026-11-29")


class TestPadrao2SemanaQueVem:
    def test_semana_que_vem_completa(self) -> None:
        got = date_range_from_text("semana que vem", date(2026, 11, 23))
        assert got == result("2026-11-30", "2026-12-07")

    def test_sexta_que_vem_ate_domingo(self) -> None:
        got = date_range_from_text("sexta que vem até domingo", date(2026, 11, 25))
        assert got == result("2026-12-04", "2026-12-06")  # D080: sai no domingo


class TestPadrao3Reveillon:
    def test_reveillon_janela_documentada(self) -> None:
        got = date_range_from_text("Réveillon", date(2026, 11, 25))
        assert got == result("2026-12-28", "2027-01-02")

    def test_virada_do_ano_em_dezembro_antes_do_dia_28(self) -> None:
        got = date_range_from_text("virada do ano", date(2026, 12, 15))
        assert got == result("2026-12-28", "2027-01-02")

    def test_pos_reveillon_rolls_to_next_year(self) -> None:
        got = date_range_from_text("Réveillon", date(2027, 1, 4))
        assert got == result("2027-12-28", "2028-01-02")


class TestPadrao4Carnaval:
    def test_carnaval(self) -> None:
        got = date_range_from_text("Carnaval", date(2026, 11, 25))
        assert got == result("2027-02-05", "2027-02-11")

    def test_variante_sexta_ate_domingo_do_carnaval(self) -> None:
        got = date_range_from_text("sexta até domingo do Carnaval", date(2026, 11, 25))
        assert got == result("2027-02-05", "2027-02-11")

    def test_carnaval_passado_rola_para_o_ano_seguinte(self) -> None:
        got = date_range_from_text("Carnaval", date(2027, 3, 1))
        assert got == result("2028-02-25", "2028-03-02")


class TestPadrao5FeriadosNacionaisESp:
    def test_pascoa(self) -> None:
        got = date_range_from_text("Páscoa", date(2026, 11, 25))
        assert got == result("2027-03-26", "2027-03-29")

    def test_corpus_christi(self) -> None:
        got = date_range_from_text("Corpus Christi", date(2026, 11, 25))
        assert got == result("2027-05-27", "2027-05-31")

    def test_tiradentes(self) -> None:
        got = date_range_from_text("Tiradentes", date(2026, 11, 25))
        assert got == result("2027-04-21", "2027-04-22")

    def test_25_de_janeiro_aniversario_sp(self) -> None:
        # dia nomeado sem duração: só a entrada vira sugestão, sem inventar noites
        got = date_range_from_text("25 de janeiro", date(2026, 11, 25))
        assert got.check_in == date(2027, 1, 25)
        assert got.check_out is None

    def test_natal_este_ano(self) -> None:
        got = date_range_from_text("Natal", date(2026, 11, 25))
        assert got == result("2026-12-25", "2026-12-26")

    def test_7_setembro_rola_quando_passado(self) -> None:
        got = date_range_from_text("7 de setembro", date(2026, 11, 25))
        assert got.check_in == date(2027, 9, 7)
        assert got.check_out is None


class TestPadrao6DuracaoRelativa:
    def test_chegando_dia_10_por_4_noites(self) -> None:
        got = date_range_from_text("chegando dia 10/12 por 4 noites", date(2026, 11, 25))
        assert got == result("2026-12-10", "2026-12-14")

    def test_so_duracao_sem_data_base_nao_resolve(self) -> None:
        got = date_range_from_text("por 5 noites", date(2026, 11, 25))
        assert got == result(None, None)


class TestPadrao7IntervaloPorDiaDaSemana:
    def test_quinta_a_domingo_da_semana_que_vem(self) -> None:
        got = date_range_from_text("de quinta a domingo da semana que vem", date(2026, 11, 25))
        assert got == result("2026-12-03", "2026-12-06")  # D080: sai no domingo

    def test_segunda_a_quarta_destasemana(self) -> None:
        got = date_range_from_text("de segunda a quarta desta semana", date(2026, 11, 25))
        assert got == result("2026-11-23", "2026-11-25")


class TestPadrao8MesAmbiguo:
    def test_uma_semana_em_janeiro_e_ambigua(self) -> None:
        got = date_range_from_text("uma semana em janeiro", date(2026, 11, 25))
        assert got == result(None, None, ambiguous=True)

    def test_tres_noites_em_fevereiro_e_ambigua(self) -> None:
        got = date_range_from_text("três noites em fevereiro", date(2026, 11, 25))
        assert got == result(None, None, ambiguous=True)

    def test_mes_exato_com_dias_continua_resolvendo(self) -> None:
        got = date_range_from_text("de 10 de janeiro a 15 de janeiro", date(2026, 11, 25))
        assert got == result("2027-01-10", "2027-01-15")


class TestPadrao9ViradaDeMesEAno:
    def test_28_dez_a_3_jan_adjusta_ano_do_check_out(self) -> None:
        # datas explícitas dizem exatamente o que o cliente pediu: saída em 03/01
        got = date_range_from_text("28/12 a 03/01", date(2026, 11, 25))
        assert got == result("2026-12-28", "2027-01-03")

    def test_29_dez_a_2_jan_sem_ca_ir_no_passado(self) -> None:
        # com hoje em 20/dez, ambos os dias são futuros: virada resolve normalmente
        got = date_range_from_text("de 29/12 a 02/01", date(2026, 12, 20))
        assert got == result("2026-12-29", "2027-01-02")


class TestPadrao10DatasInvalidasOuPassadas:
    def test_datas_anteriores_a_hoje_devolvem_vazio(self) -> None:
        got = date_range_from_text("10/10/2026 a 15/10/2026", date(2026, 11, 25))
        assert got == result(None, None)

    def test_30_de_fevereiro_nao_vira_estadia_valida(self) -> None:
        got = date_range_from_text("30 de fevereiro a 10 de março", date(2026, 11, 25))
        # 30/02 inexiste na validação; nada de aceitar como estadia válida
        assert got == result(None, None)

    def test_datas_explicitas_no_passado_nao_resolvem(self) -> None:
        # datas com ano explícito que já passou: vazio, o fluxo pergunta novamente
        got = date_range_from_text("de 01/10/2026 a 05/10/2026", date(2026, 11, 25))
        assert got == result(None, None)

    def test_dia_sem_mes_com_ano_rola_para_proximo_ocorrencia(self) -> None:
        # "dia 01/11" sem contexto de mês usa inferência para a próxima ocorrência
        got = date_range_from_text("chegando dia 01/11 por 3 noites", date(2026, 11, 25))
        assert got.check_in == date(2027, 11, 1)


class TestGuardaNasDatasD067:
    """`ground_dates` roda no texto bruto antes dos demais guards e prevalece sobre o LLM."""

    @staticmethod
    def _ext(check_in: str | None = None, check_out: str | None = None) -> Extraction:
        return Extraction(
            intent=IntentKind.SEARCH,
            slots_update=SlotsUpdate(
                check_in=date.fromisoformat(check_in) if check_in else None,
                check_out=date.fromisoformat(check_out) if check_out else None,
                guests=4,
            ),
        )

    def test_datas_resolvidas_prevailecem_sobre_palpite_do_llm(self) -> None:
        extraction = self._ext("2026-03-01", "2026-03-05")  # palpite errado do LLM
        got = ground_dates(extraction, "quero o próximo fim de semana", date(2026, 11, 25))
        assert got.slots_update.check_in == date(2026, 11, 27)
        assert got.slots_update.check_out == date(2026, 11, 29)

    def test_mes_sem_dia_apaga_datas_inventadas_e_forca_pergunta(self) -> None:
        extraction = self._ext("2027-01-05", "2027-01-12")
        got = ground_dates(extraction, "uma semana em janeiro", date(2026, 11, 25))
        assert got.slots_update.check_in is None
        assert got.slots_update.check_out is None

    def test_texto_sem_padrao_nao_altera_as_datas(self) -> None:
        extraction = self._ext("2026-12-20", "2026-12-27")
        got = ground_dates(extraction, "casas na praia com piscina", date(2026, 11, 25))
        assert got.slots_update.check_in == date(2026, 12, 20)
        assert got.slots_update.check_out == date(2026, 12, 27)


class TestD080DatasRelativas:
    """D080 (bateria L12): a saída é o último dia dito; hoje é quarta, 09/12/2026."""

    @pytest.mark.parametrize(
        ("text", "check_in", "check_out"),
        [("quero alugar de quinta a domingo", "2026-12-10", "2026-12-13"),
         ("na verdade fala sexta até segunda", "2026-12-11", "2026-12-14"),
         ("e fim deste mês? pega o último fim de semana?", "2026-12-25", "2026-12-27"),
         ("o último fim de semana do mês que vem", "2027-01-29", "2027-01-31"),
         ("é pra JÁ, este fim de semana tem algo livre?", "2026-12-11", "2026-12-13")],
    )  # fmt: skip
    def test_datas_relativas(self, text: str, check_in: str, check_out: str) -> None:
        assert date_range_from_text(text, date(2026, 12, 9)) == result(check_in, check_out)
