"""Dossiê LGPD & Governança (D120), montagem pura: fidelidade, lacunas, lista fechada da trilha,
régua regulatória (proibições e obrigações) e determinismo do `dossier_sha256`."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.domain import lgpd_dossier as d

NOW = datetime(2026, 12, 18, 13, 30, tzinfo=UTC)  # 10:30 em Brasília
HASH = "a" * 64
FEED_HASH = "b" * 64


def _event(kind: str, payload: dict[str, Any], minutes: int = 0, **kw: Any) -> d.RawEvent:
    return d.RawEvent(
        event_type=kind,
        created_at=NOW - timedelta(minutes=minutes),
        payload=payload,
        snapshot_hash=kw.get("snapshot_hash"),
        actor_role=kw.get("role", "gestor"),
    )


def full_facts(**changes: Any) -> d.DossierFacts:
    facts = d.DossierFacts(
        tenant=d.TenantFacts(
            name="Imobiliária Maré Alta",
            status="active",
            paused=False,
            modalities=("temporada", "venda"),
            profile={"creci": "J-12345", "service_region": "Ubatuba", "office_address": "Av. 1"},
            privacy_path="/privacidade/mare-alta",
        ),
        catalog=d.CatalogFacts(
            version=3,
            content_hash=HASH,
            approved_at=NOW - timedelta(days=1),
            source="upload",
            approver_role="gestor",
            counts={"temporada": 4, "venda": 2},
            total=5,
        ),
        notice=d.NoticeFacts(2, "c" * 64, NOW - timedelta(days=9), "Aviso.\n\nSegundo parágrafo."),
        channels=d.ChannelFacts(True, telegram_enabled=False, webchat_enabled=True),
        providers=(d.Provider("IA", "frases", "Anthropic (API)", True, "LLM_PROVIDER"),),
        retention=d.RetentionFacts(180, 90, 5, 3, 1, 2, 2),
        subject=d.SubjectFacts(1, NOW - timedelta(days=2), 4, NOW - timedelta(hours=3)),
        events=(
            _event("snapshot_approved", {"version": 3, "approved_by": "x"}, 1, snapshot_hash=HASH),
            _event("vrsync_imported", {"lidos": 7, "validos": 5, "excluidos": 2,
                                       "catalog_hash": FEED_HASH, "origem": "url"}, 2),
            _event("assistant_paused", {"user_id": "x"}, 3),
            _event("test_drive_purged", {"reason": "revogado", "contacts": 2}, 4, role="operador"),
        ),
    )  # fmt: skip
    return replace(facts, **changes)


def _text(data: dict[str, Any]) -> str:
    return json.dumps(data, ensure_ascii=False)


def test_full_dossier_mirrors_facts() -> None:
    data = d.build_lgpd_dossier(full_facts(), NOW)
    ident = data["identificacao"]
    assert ident == {
        "nome": "Imobiliária Maré Alta",
        "creci": "J-12345",
        "regiao_atendida": "Ubatuba",
        "endereco_escritorio": "Av. 1",
        "situacao": "Ativa (atendendo)",
        "modalidades": ["Temporada", "Venda"],
        "aviso_privacidade_rota": "/privacidade/mare-alta",
    }
    catalog = data["governanca_catalogo"]["catalogo"]
    assert catalog["versao"] == 3 and catalog["catalog_hash"] == HASH
    assert catalog["aprovado_em"] == "17/12/2026 10:30"
    assert catalog["imoveis_por_modalidade"] == {"Temporada": 4, "Locação anual": 0, "Venda": 2}
    assert catalog["imoveis_total"] == 5 and catalog["origem"] == "planilha enviada no painel"
    assert data["governanca_catalogo"]["pausa_humana"] == "Atendimento automático ativo"
    privacy = data["privacidade"]
    assert privacy["aviso_privacidade"]["versao"] == 2
    assert privacy["aviso_privacidade"]["texto"] == "Aviso.\n\nSegundo parágrafo."
    assert privacy["categorias_de_dados"] == list(d.DATA_CATEGORIES)
    assert privacy["subprocessadores"][0]["provedor"] == "Anthropic (API)"
    assert privacy["subprocessadores"][0]["localizacao"] == d.NOT_DECLARED
    assert privacy["hospedagem"]["localizacao"] == d.NOT_DECLARED
    assert privacy["canais"]["Telegram (Bot API)"] == "Não habilitado"
    assert "180 dias" in privacy["retencao"]["conversas"]
    assert privacy["retencao"]["test_drive"]["links_expurgados"] == 2
    assert privacy["retencao"]["livro_decisoes"].startswith("Livro de decisões (desligado)")
    rights = {x["direito"]: x["como"] for x in privacy["direitos_do_titular"]}
    assert rights["Correção"] == d.UNAVAILABLE_PANEL
    assert "Eliminações registradas: 1" in rights["Eliminação"]
    assert data["dossier_sha256"] == d.canonical_sha256(
        {k: v for k, v in data.items() if k not in {"gerado_em", "carimbo", "dossier_sha256"}}
    )


def test_trail_rows_are_whitelisted_summaries() -> None:
    rows = d.build_lgpd_dossier(full_facts(), NOW)["trilha_governanca"]["eventos"]
    assert rows[0] == {
        "data_hora": "18/12/2026 10:29",
        "evento": "Catálogo aprovado",
        "papel": "gestor",
        "resumo": f"Versão 3 aprovada e no ar (hash {HASH[:12]})",
    }
    assert rows[1]["resumo"] == (
        f"Feed XML convertido em rascunho: 7 lidos, 5 válidos, 2 excluídos (hash {FEED_HASH[:12]})"
    )
    assert rows[3]["papel"] == "operador" and "revogado" in rows[3]["resumo"]


def test_minimal_tenant_shows_gaps_not_inventions() -> None:
    facts = d.DossierFacts(
        tenant=d.TenantFacts("Nova", "onboarding", False, ("temporada",), {}, None),
        catalog=None,
        notice=None,
        channels=d.ChannelFacts(False, False, False),
        providers=(),
        retention=d.RetentionFacts(180, 90, 5, 0, 0, 0, 0),
        subject=d.SubjectFacts(0, None, 0, None),
    )
    data = d.build_lgpd_dossier(facts, NOW)
    ident = data["identificacao"]
    assert ident["creci"] == ident["regiao_atendida"] == d.ONBOARDING_GAP
    assert ident["aviso_privacidade_rota"] == d.NOT_CONFIGURED
    assert data["governanca_catalogo"]["catalogo"] == {"situacao": d.NO_APPROVED_CATALOG}
    assert data["privacidade"]["aviso_privacidade"] == {"situacao": d.NOTICE_ABSENT}
    assert data["trilha_governanca"] == {"limite": 10, "eventos": [], "vazio": d.NO_RECORD}
    assert "última: Nenhum registro" in _text(data)
    active = replace(facts, tenant=replace(facts.tenant, status="active"))
    assert d.build_lgpd_dossier(active, NOW)["identificacao"]["creci"] == d.NOT_CONFIGURED


def test_unknown_events_and_extra_keys_never_leak() -> None:
    secret = {"reason": "motivo livre com +5511988887777", "token": "segredo999",
              "url": "https://crm.example.com/feed.xml?token=segredo999", "version": 4}  # fmt: skip
    facts = full_facts(
        events=(
            _event("support_access", {"user_id": "x", "detail": "Fulano"}),
            _event("message_received", {"text": "quero fechar hoje"}),
            _event("snapshot_imported", secret),
            _event("tenant_suspended", secret),
        )
    )
    data = d.build_lgpd_dossier(facts, NOW)
    rows = data["trilha_governanca"]["eventos"]
    assert [r["evento"] for r in rows] == ["Catálogo importado", "Imobiliária suspensa"]
    text = _text(data)
    for leaked in ("segredo999", "crm.example.com", "+5511988887777", "Fulano", "fechar hoje"):
        assert leaked not in text


def test_trail_is_capped_at_ten() -> None:
    events = tuple(_event("assistant_resumed", {}, i) for i in range(15))
    rows = d.build_lgpd_dossier(full_facts(events=events), NOW)["trilha_governanca"]["eventos"]
    assert len(rows) == d.MAX_EVENTS


@pytest.mark.parametrize("kind", sorted(d.GOVERNANCE_EVENTS))
def test_every_whitelisted_event_tolerates_odd_payloads(kind: str) -> None:
    odd = {"version": "3", "contacts": True, "mode": "x", "reason": None, "from": "?", "to": 1}
    row = d.summarize_event(_event(kind, odd, role="desconhecido"))
    assert row is not None and row["papel"] == "sistema"
    assert "None" not in row["resumo"] and "True" not in row["resumo"]


def test_hash_ignores_generation_time_and_follows_state() -> None:
    base = d.build_lgpd_dossier(full_facts(), NOW)
    later = d.build_lgpd_dossier(full_facts(), NOW + timedelta(hours=5))
    assert base["gerado_em"] != later["gerado_em"]
    assert base["dossier_sha256"] == later["dossier_sha256"]
    facts = full_facts()
    paused = replace(facts, tenant=replace(facts.tenant, paused=True))
    assert facts.catalog is not None
    newer = replace(facts, catalog=replace(facts.catalog, version=4))
    hashes = {base["dossier_sha256"]}
    hashes |= {d.build_lgpd_dossier(f, NOW)["dossier_sha256"] for f in (paused, newer)}
    assert len(hashes) == 3


def test_regulatory_ruler_forbidden_and_mandatory() -> None:
    data = d.build_lgpd_dossier(full_facts(), NOW)
    text = _text(data)
    assert d.forbidden_terms(text) == []
    lowered = text.lower()
    assert "não constitui parecer jurídico" in lowered
    assert "reflete o estado aferido em 18/12/2026 10:30" in lowered
    assert "reemitir após alterações" in lowered
    assert data["carimbo"]["nao_parecer"] == d.NOT_LEGAL_OPINION


def test_forbidden_terms_detector() -> None:
    assert d.forbidden_terms("Conformidade GARANTIDA e blindagem total") == [
        r"conformidade garantida",
        r"garantid[oa]",
        r"blindagem",
    ]
    assert d.forbidden_terms("garante o controle") == []


def test_fixed_texts_respect_the_ruler() -> None:
    texts = [value for name, value in vars(d).items() if name.isupper() and isinstance(value, str)]
    texts += [
        t for group in (d.SYSTEM_CONTROLS, d.AGENCY_DECISIONS, d.DATA_CATEGORIES) for t in group
    ]
    texts += [t for pair in d.SECTIONS.values() for t in pair]
    joined = "\n".join(t for t in texts if t not in d.FORBIDDEN_PATTERNS)
    assert d.forbidden_terms(joined) == []


def test_local_time_and_empty() -> None:
    assert d.local(None) == d.NO_RECORD
    assert d.local(NOW) == "18/12/2026 10:30"


def test_retention_mentions_the_decision_ledger_switch_and_days() -> None:
    on = d.RetentionFacts(180, 90, 5, 0, 0, 0, 0, decision_ledger_enabled=True,
                          decision_ledger_retention_days=60)  # fmt: skip
    text = d._retention(on)["livro_decisoes"]
    assert text.startswith("Livro de decisões (ligado)")
    assert "apagado após 60 dias" in text and "sem dado pessoal" in text
