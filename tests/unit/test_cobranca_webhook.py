"""Assinatura e corpo do webhook de cobrança; referência e fake do provedor (D130)."""

from __future__ import annotations

import hashlib
import hmac
import uuid
from datetime import UTC, datetime

import pytest

from app.adapters.cobranca import CobrancaError, FakeCobrancaGateway, PedidoCobranca
from app.api.cobranca_webhook import TOLERANCIA_SEGUNDOS, _campos, _no_prazo, assinatura_valida
from app.workers.checkout import TipoEvento, ler_referencia, referencia

SEGREDO = "segredo-de-teste-" + "x" * 16
CORPO = b'{"evento_id":"e1","tipo":"pagamento_confirmado","referencia":"r"}'


def _assinar(ts: str, corpo: bytes = CORPO, segredo: str = SEGREDO) -> str:
    mac = hmac.new(segredo.encode(), ts.encode() + b"." + corpo, hashlib.sha256)
    return "sha256=" + mac.hexdigest()


def test_assinatura_confere() -> None:
    assert assinatura_valida(SEGREDO, "100", CORPO, _assinar("100"))


@pytest.mark.parametrize(
    ("segredo", "ts", "corpo", "cabecalho"),
    [
        ("", "100", CORPO, _assinar("100")),  # sem segredo configurado: recusa tudo
        (SEGREDO, "100", CORPO, None),
        (SEGREDO, "100", CORPO, _assinar("100").removeprefix("sha256=")),
        (SEGREDO, "101", CORPO, _assinar("100")),  # timestamp trocado
        (SEGREDO, "100", CORPO + b" ", _assinar("100")),  # corpo adulterado
        (SEGREDO, "100", CORPO, _assinar("100", segredo="outro")),
    ],
)
def test_assinatura_recusada(segredo: str, ts: str, corpo: bytes, cabecalho: str | None) -> None:
    assert not assinatura_valida(segredo, ts, corpo, cabecalho)


def test_janela_de_tempo() -> None:
    assert _no_prazo("1000", 1000 + TOLERANCIA_SEGUNDOS)
    assert not _no_prazo("1000", 1001 + TOLERANCIA_SEGUNDOS)
    assert not _no_prazo("1000", 999 - TOLERANCIA_SEGUNDOS)
    assert not _no_prazo("agora", 1000)


def test_campos_validos() -> None:
    tipo, evento, ref, externo, valor = _campos(
        {"tipo": "pagamento_confirmado", "evento_id": "e1", "referencia": "a.b",
         "id_externo": "x1", "valor_centavos": 100}
    )  # fmt: skip
    assert (tipo, evento, ref, externo, valor) == (TipoEvento.PAGO, "e1", "a.b", "x1", 100)


@pytest.mark.parametrize(
    "payload",
    [
        [],
        {"tipo": "estorno", "evento_id": "e1"},
        {"tipo": "pagamento_confirmado", "evento_id": ""},
        {"tipo": "pagamento_confirmado", "evento_id": "e" * 81},
        {"tipo": "pagamento_confirmado", "evento_id": "e1", "valor_centavos": "100"},
        {"tipo": "pagamento_confirmado", "evento_id": "e1", "valor_centavos": True},
        {"tipo": "pagamento_confirmado", "evento_id": "e1", "valor_centavos": 1.5},
    ],
)
def test_campos_invalidos(payload: object) -> None:
    with pytest.raises(ValueError):
        _campos(payload)


def test_referencia_ida_e_volta() -> None:
    tenant, pedido = uuid.uuid4(), uuid.uuid4()
    assert ler_referencia(referencia(tenant, pedido)) == (tenant, pedido)
    for ruim in ("", "abc", f"{tenant}", f"{tenant}.{pedido}.x", f"{tenant}.nao-uuid"):
        assert ler_referencia(ruim) is None


def _pedido(chave: str) -> PedidoCobranca:
    return PedidoCobranca(
        chave_idempotencia=chave, referencia="t.p", descricao="plano", valor_centavos=100,
        email="financeiro@exemplo.test", expira_em=datetime(2026, 12, 24, tzinfo=UTC),
    )  # fmt: skip


async def test_fake_e_deterministico_pela_chave() -> None:
    fake = FakeCobrancaGateway()
    a, b = await fake.criar(_pedido("k1")), await fake.criar(_pedido("k1"))
    c = await fake.criar(_pedido("k2"))
    assert a == b and a != c and a.url.startswith("https://cobranca.exemplo.test/")
    with pytest.raises(CobrancaError):
        await FakeCobrancaGateway(falhar=True).criar(_pedido("k1"))
