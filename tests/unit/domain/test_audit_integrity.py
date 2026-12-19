"""Verificador puro da corrente do audit_log (D121) e máscara única de ator."""

from __future__ import annotations

import hashlib
from dataclasses import replace

import pytest

from app.domain import audit_integrity as ai
from app.domain.actor_mask import LABELS, mask_actor

TENANT_A = "00000000-0000-0000-0000-00000000000a"
TENANT_B = "00000000-0000-0000-0000-00000000000b"


def _chain(tenant: str, n: int, *, role: str | None = None) -> list[ai.ChainLink]:
    links: list[ai.ChainLink] = []
    prev = ai.GENESIS_HASH
    for seq in range(1, n + 1):
        link = ai.ChainLink(
            tenant_id=tenant, seq=seq, conversation_id=None if seq % 2 else f"c-{seq}",
            event_type="teste", snapshot_hash="ab" * 32 if seq == 2 else None,
            payload_text=f'{{"i": {seq}, "ç": "ã"}}',
            created_utc=f"2026-12-18T12:00:0{seq}.000123Z",
            prev_hash=prev, hash=b"", actor_role=role,
        )  # fmt: skip
        link = replace(link, hash=ai.digest(link))
        links.append(link)
        prev = link.hash
    return links


def test_digest_matches_the_sql_formula_literally() -> None:
    link = _chain(TENANT_A, 2)[1]
    text = "|".join(
        (TENANT_A, "2", "c-2", "teste", "ab" * 32, '{"i": 2, "ç": "ã"}',
         "2026-12-18T12:00:02.000123Z")
    )  # fmt: skip
    assert ai.digest(link) == hashlib.sha256(link.prev_hash + text.encode()).digest()


def test_null_fields_become_empty_strings_like_coalesce() -> None:
    link = _chain(TENANT_A, 1)[0]
    text = f'{TENANT_A}|1||teste||{{"i": 1, "ç": "ã"}}|2026-12-18T12:00:01.000123Z'
    assert ai.digest(link) == hashlib.sha256(bytes(32) + text.encode()).digest()


def test_intact_chains_of_several_tenants() -> None:
    report = ai.verify_chain(_chain(TENANT_A, 3) + _chain(TENANT_B, 2))
    assert report.as_dict() == {
        "ok": True, "total_checked": 5, "tenants_checked": 2, "broken_links": [],
    }  # fmt: skip


def test_empty_tenants_count_as_checked() -> None:
    report = ai.verify_chain([], tenants=[TENANT_A, TENANT_B])
    assert (report.ok, report.total_checked, report.tenants_checked) == (True, 0, 2)


def test_tampered_payload_breaks_only_that_link() -> None:
    links = _chain(TENANT_A, 4, role="gestor")
    links[1] = replace(links[1], payload_text='{"i": 99}')
    report = ai.verify_chain(links)
    assert not report.ok
    assert [b.as_dict() for b in report.broken_links] == [
        {"tenant_id": TENANT_A, "seq": 2, "reason": ai.REASON_HASH, "actor": "gestor"}
    ]


def test_wrong_prev_hash_and_gap_in_seq() -> None:
    links = _chain(TENANT_A, 3)
    prev_broken = [links[0], replace(links[1], prev_hash=b"\x01" * 32), links[2]]
    assert ai.verify_chain(prev_broken).broken_links[0].reason == ai.REASON_PREV
    gap = [links[0], links[2]]  # seq 2 apagado
    broken = ai.verify_chain(gap).broken_links
    assert [(b.seq, b.reason) for b in broken] == [(3, ai.REASON_SEQ)]


def test_first_link_must_point_to_genesis() -> None:
    first = _chain(TENANT_A, 1)[0]
    forged = replace(first, prev_hash=b"\xff" * 32)
    forged = replace(forged, hash=ai.digest(forged))  # hash refeito pelo atacante
    assert ai.verify_chain([forged]).broken_links[0].reason == ai.REASON_PREV


def test_relabel_masks_actor_and_report_carries_no_payload() -> None:
    links = _chain(TENANT_A, 2)
    links[0] = replace(links[0], payload_text='{"email": "ana@exemplo.com"}')
    report = ai.verify_chain(links)
    assert report.broken_links[0].actor == "sistema"
    relabeled = report.relabel({(TENANT_A, 1): "corretor"})
    assert relabeled.broken_links[0].actor == "gestor"
    assert "ana@" not in str(relabeled.as_dict())
    assert set(relabeled.as_dict()["broken_links"][0]) == {"tenant_id", "seq", "reason", "actor"}


@pytest.mark.parametrize(
    ("role", "label"),
    [
        ("gestor", "gestor"), ("corretor", "gestor"), (" Operador ", "operador"),
        ("sistema", "sistema"), ("desconhecido", "sistema"), ("", "sistema"),
        (None, "sistema"), (42, "sistema"), ("ana@exemplo.com", "sistema"),
    ],
)  # fmt: skip
def test_actor_mask_has_exactly_three_labels(role: object, label: str) -> None:
    assert mask_actor(role) == label
    assert LABELS == ("gestor", "operador", "sistema")
