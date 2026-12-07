"""Fase 4 (D068): lista "Para resolver" do Início. Um teste por tipo de item, depois a ordem."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from app.domain.para_resolver import (
    Falha,
    FilaItem,
    Pendencias,
    hoje_por_extenso,
    montar_fila,
)

NOW = datetime(2026, 12, 7, 13, 30, tzinfo=UTC)  # 10:30 em São Paulo
FRESH = NOW - timedelta(hours=2)


def _p(**kw: Any) -> Pendencias:
    """Pendências com as datas em dia, para isolar o item testado."""
    return Pendencias(**{"datas_atualizadas": FRESH, **kw})


def _one(p: Pendencias) -> FilaItem:
    fila = montar_fila(p, NOW)
    assert len(fila) == 1
    return fila[0]


def test_no_pending_items_means_empty_list() -> None:
    assert montar_fila(_p(), NOW) == []


def test_stopped_telegram_is_an_error_with_last_send_time() -> None:
    item = _one(_p(telegram_parado=True, telegram_ultimo_envio=NOW - timedelta(hours=3)))
    assert (item.nivel, item.titulo) == ("erro", "Telegram parou de responder")
    assert "desde 07:30" in item.detalhe and "sem resposta" in item.detalhe
    assert (item.acao_texto, item.acao_href) == ("Reconectar", "/painel/canais")
    assert "não está recebendo" in _one(_p(telegram_parado=True)).detalhe


def test_open_handoffs_show_count_and_oldest() -> None:
    item = _one(_p(passagens_abertas=2, passagem_mais_antiga=NOW - timedelta(minutes=18),
                   passagem_resumo="casa · 6 pessoas · 28/12 a 02/01"))  # fmt: skip
    assert item.nivel == "alerta" and item.titulo == "2 passagens esperando corretor"
    assert item.detalhe == "A mais antiga há 18 min: casa · 6 pessoas · 28/12 a 02/01."
    assert item.acao_href == "/painel/passagens"
    single = _one(_p(passagens_abertas=1, passagem_mais_antiga=NOW - timedelta(days=3)))
    assert single.titulo == "1 passagem esperando corretor"
    assert single.detalhe == "Chegou há 3 dias."


def test_stale_dates_need_confirmation() -> None:
    item = _one(Pendencias(datas_atualizadas=NOW - timedelta(hours=26)))
    assert (item.nivel, item.titulo) == ("alerta", "Datas sem confirmação há 26 h")
    assert item.acao_href == "/painel/bloqueios"
    assert _one(Pendencias()).titulo == "Datas das casas ainda não confirmadas"
    # 24 h ainda vale; 24 h e 1 min não.
    assert montar_fila(Pendencias(datas_atualizadas=NOW - timedelta(hours=24)), NOW) == []
    assert montar_fila(Pendencias(datas_atualizadas=NOW - timedelta(hours=24, minutes=1)), NOW)


def test_draft_sheet_links_to_the_version_to_approve() -> None:
    item = _one(_p(rascunhos=((8, "abc"),)))
    assert (item.nivel, item.titulo) == ("alerta", "Versão 8 da planilha aguarda aprovação")
    assert (item.acao_texto, item.acao_href) == ("Conferir e aprovar", "/painel/dados/abc")
    many = _one(_p(rascunhos=((9, "b"), (8, "a"))))
    assert many.titulo == "2 versões da planilha aguardam aprovação"
    assert many.acao_href == "/painel/dados"


def test_failing_calendar_names_the_house() -> None:
    falha = Falha("CASA-07", 3, NOW - timedelta(hours=16))
    item = _one(_p(calendarios_falhando=(falha,)))
    assert (item.nivel, item.titulo) == ("info", "Calendário da CASA-07 falhou 3 vezes")
    assert item.detalhe == "Última leitura boa 06/12, 18:30."
    assert item.acao_href == "/painel/calendarios"
    two = _one(_p(calendarios_falhando=(falha, Falha("CASA-09", 4, None))))
    assert two.titulo == "Calendários de 2 casas estão falhando"
    assert two.detalhe.startswith("CASA-07, CASA-09.")


def test_failing_google_sheet_shows_panel_error() -> None:
    item = _one(_p(planilha_google=Falha("planilha", 5, None, "sem permissão de leitura")))
    assert (item.nivel, item.titulo) == ("info", "Planilha Google falhou 5 vezes")
    assert item.detalhe == "sem permissão de leitura"
    assert item.acao_href == "/painel/dados"
    no_error = _one(_p(planilha_google=Falha("planilha", 3, None)))
    assert no_error.detalhe == "Nenhuma leitura boa até agora."


def test_incomplete_onboarding_points_to_next_step() -> None:
    item = _one(_p(implantacao=(3, 7, "Aprovar a planilha")))
    assert (item.nivel, item.titulo) == ("info", "Implantação: 3 de 7 passos feitos")
    assert item.detalhe == "Próximo passo: Aprovar a planilha."
    assert item.acao_href == "/painel/implantacao"


def test_errors_before_alerts_before_info_and_three_primary_buttons() -> None:
    p = _p(
        implantacao=(1, 7, "x"), calendarios_falhando=(Falha("CASA-01", 3, None),),
        rascunhos=((2, "r"),), passagens_abertas=2, passagem_mais_antiga=NOW,
        telegram_parado=True, datas_atualizadas=None,
    )  # fmt: skip
    fila = montar_fila(p, NOW)
    assert [i.nivel for i in fila] == ["erro", "alerta", "alerta", "alerta", "info", "info"]
    assert fila[0].titulo == "Telegram parou de responder"
    assert fila[1].titulo == "2 passagens esperando corretor"
    assert [i.primaria for i in fila] == [True, True, True, False, False, False]


def test_broker_only_sees_items_they_can_act_on() -> None:
    p = Pendencias(telegram_parado=True, passagens_abertas=1, rascunhos=((2, "r"),))
    fila = montar_fila(p, NOW, gestor=False)
    assert [i.acao_href for i in fila] == ["/painel/passagens", "/painel/bloqueios"]
    assert all(i.primaria for i in fila)


def test_team_word_comes_from_segment_vocabulary() -> None:
    item = _one(_p(passagens_abertas=3, pessoa_equipe="atendente"))
    assert item.titulo == "3 passagens esperando atendente"


def test_today_in_full_uses_sao_paulo_time() -> None:
    assert hoje_por_extenso(NOW) == "Segunda, 7 de dezembro"
    assert hoje_por_extenso(datetime(2026, 3, 1, 2, 0, tzinfo=UTC)) == "Sábado, 28 de fevereiro"
