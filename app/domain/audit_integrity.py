"""Verificação da corrente de hash do `audit_log` fora do banco (D121). Puro: sem I/O.

Recalcula cada elo com o **mesmo algoritmo** da função SQL `audit_log_digest` (migração 0001):

    sha256(prev_hash || utf8(concat_ws('|', tenant, seq, conversa ou '', evento,
                                       snapshot ou '', payload::text, criado_em UTC .US Z)))

O carregador entrega os campos já como o Postgres os escreve em texto (`payload::text`,
`to_char(...)`): assim o JSON canônico do `jsonb` não precisa ser reproduzido aqui.

O diagnóstico não carrega payload, texto nem pessoa: só imobiliária, `seq`, motivo e o
rótulo mascarado do ator (`actor_mask`). Cada elo é comparado com o hash **guardado** do
anterior, então uma adulteração aparece só no elo adulterado, sem cascata.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from typing import Any, Final

from app.domain.actor_mask import ActorLabel, mask_actor

GENESIS_HASH: Final = bytes(32)
"""Hash anterior do 1º elo de cada imobiliária (`'\\x00...'::bytea` na migração 0001)."""

REASON_SEQ: Final = "seq_fora_de_ordem"
REASON_PREV: Final = "prev_hash_divergente"
REASON_HASH: Final = "hash_divergente"
REASONS: Final = (REASON_SEQ, REASON_PREV, REASON_HASH)


@dataclass(frozen=True)
class ChainLink:
    """Um elo como o banco guarda; campos de texto já no formato do Postgres."""

    tenant_id: str
    seq: int
    conversation_id: str | None
    event_type: str
    snapshot_hash: str | None
    payload_text: str
    created_utc: str
    """`to_char(created_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"')`."""
    prev_hash: bytes
    hash: bytes
    actor_role: str | None = None


def digest(link: ChainLink) -> bytes:
    """O hash que o gatilho `audit_log_chain` teria gravado para este elo."""
    text = "|".join(
        (
            link.tenant_id,
            str(link.seq),
            link.conversation_id or "",
            link.event_type,
            link.snapshot_hash or "",
            link.payload_text,
            link.created_utc,
        )
    )
    return hashlib.sha256(link.prev_hash + text.encode("utf-8")).digest()


@dataclass(frozen=True)
class BrokenLink:
    tenant_id: str
    seq: int
    reason: str
    actor: ActorLabel

    def as_dict(self) -> dict[str, Any]:
        return {"tenant_id": self.tenant_id, "seq": self.seq, "reason": self.reason,
                "actor": self.actor}  # fmt: skip


@dataclass(frozen=True)
class ChainReport:
    ok: bool
    total_checked: int
    tenants_checked: int
    broken_links: tuple[BrokenLink, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "total_checked": self.total_checked,
            "tenants_checked": self.tenants_checked,
            "broken_links": [b.as_dict() for b in self.broken_links],
        }

    def relabel(self, roles: Mapping[tuple[str, int], str | None]) -> ChainReport:
        """Põe o rótulo mascarado do ator nos elos quebrados (papel achado depois, por `seq`)."""
        broken = tuple(
            replace(b, actor=mask_actor(roles.get((b.tenant_id, b.seq)))) for b in self.broken_links
        )
        return replace(self, broken_links=broken)


@dataclass
class ChainVerifier:
    """Recebe os elos em ordem (`tenant_id`, `seq`), um de cada vez: cabe em corrente longa."""

    _tenant: str | None = None
    _expected_seq: int = 1
    _expected_prev: bytes = GENESIS_HASH
    _tenants: set[str] = field(default_factory=set)
    _total: int = 0
    _broken: list[BrokenLink] = field(default_factory=list)

    def start_tenant(self, tenant_id: str) -> None:
        """Começa a corrente de uma imobiliária (também as que não têm nenhum evento)."""
        self._tenant, self._expected_seq, self._expected_prev = tenant_id, 1, GENESIS_HASH
        self._tenants.add(tenant_id)

    def feed(self, link: ChainLink) -> None:
        if link.tenant_id != self._tenant:
            self.start_tenant(link.tenant_id)
        self._total += 1
        reason = _reason(link, self._expected_seq, self._expected_prev)
        if reason is not None:
            self._broken.append(
                BrokenLink(link.tenant_id, link.seq, reason, mask_actor(link.actor_role))
            )
        self._expected_seq, self._expected_prev = link.seq + 1, link.hash

    def report(self) -> ChainReport:
        return ChainReport(
            ok=not self._broken,
            total_checked=self._total,
            tenants_checked=len(self._tenants),
            broken_links=tuple(self._broken),
        )


def _reason(link: ChainLink, expected_seq: int, expected_prev: bytes) -> str | None:
    """Mesma ordem de checagem de `audit_log_verify`: sequência, elo anterior, conteúdo."""
    if link.seq != expected_seq:
        return REASON_SEQ
    if link.prev_hash != expected_prev:
        return REASON_PREV
    if link.hash != digest(link):
        return REASON_HASH
    return None


def verify_chain(links: Iterable[ChainLink], tenants: Iterable[str] = ()) -> ChainReport:
    """Atalho para listas em memória (testes); `tenants` inclui as correntes vazias."""
    verifier = ChainVerifier()
    for tenant_id in tenants:
        verifier.start_tenant(tenant_id)
    for link in links:
        verifier.feed(link)
    return verifier.report()
