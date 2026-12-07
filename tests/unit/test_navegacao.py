"""D067: vocabulário do segmento, contagem do Início no menu e rótulos do modo suporte."""

from __future__ import annotations

import json
from dataclasses import asdict, replace
from datetime import UTC, datetime

from app.domain.segment import rotulos
from app.web.auth import PanelSession
from app.web.nav import Nav

BASE = Nav(passagens_abertas=0, planilha_pendentes=0, datas_alerta=False, canais_erro=False,
           implantacao_concluida=True, pausado=False, rotulo=rotulos())  # fmt: skip


def test_segment_vocabulary_defaults_to_real_estate() -> None:
    assert rotulos().cliente == "cliente" and rotulos().pessoa_equipe == "corretor"
    assert rotulos("pousada-que-nao-existe") == rotulos("imobiliaria")


def test_para_resolver_counts_kinds_of_pending_items() -> None:
    assert BASE.para_resolver == 0
    assert replace(BASE, passagens_abertas=7).para_resolver == 1  # tipos, não a soma
    every = replace(BASE, passagens_abertas=1, planilha_pendentes=2, datas_alerta=True,
                    canais_erro=True, implantacao_concluida=False)  # fmt: skip
    assert every.para_resolver == 5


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
