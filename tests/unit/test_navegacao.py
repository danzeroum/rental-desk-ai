"""D067: vocabulário do segmento, contagem do Início no menu e rótulos do modo suporte."""

from __future__ import annotations

import json
from dataclasses import asdict
from datetime import UTC, datetime

from app.domain.para_resolver import Pendencias, montar_fila
from app.domain.segment import rotulos
from app.web.auth import PanelSession
from app.web.nav import Nav

BASE = Nav(passagens_abertas=0, planilha_pendentes=0, datas_alerta=False, canais_erro=False,
           implantacao_concluida=True, pausado=False, rotulo=rotulos())  # fmt: skip


def test_segment_vocabulary_defaults_to_real_estate() -> None:
    assert rotulos().cliente == "cliente" and rotulos().pessoa_equipe == "corretor"
    assert rotulos("pousada-que-nao-existe") == rotulos("imobiliaria")


def test_para_resolver_counts_items_of_the_home_list() -> None:
    """O número do Início é o tamanho da lista "Para resolver" (D068): tipos, não a soma."""
    now = datetime(2026, 12, 7, tzinfo=UTC)
    p = Pendencias(passagens_abertas=7, telegram_parado=True, rascunhos=((2, "r"),),
                   datas_atualizadas=now)  # fmt: skip
    assert len(montar_fila(p, now)) == 3
    assert BASE.para_resolver == 0


def test_support_labels_and_old_sessions_still_load() -> None:
    since = datetime(2026, 12, 7, 13, 5, tzinfo=UTC).timestamp()
    data = PanelSession(user_id="u", stage="active", csrf="c", support_reason="incidente",
                        support_since=since)  # fmt: skip
    assert data.support_reason_label == "Incidente ou falha"
    assert data.support_since_label == "10:05"  # America/Sao_Paulo
    empty = PanelSession(user_id="u", stage="active", csrf="c")
    assert empty.support_reason_label is None and empty.support_since_label is None
    old = {k: v for k, v in asdict(empty).items() if not k.startswith("support_")}
    assert PanelSession(**json.loads(json.dumps(old))).support_reason is None
