"""Cobrança oficial do Tenant Zero (D130): interface + implementação fake.

O atendimento nunca recebe número de cartão: ele só entrega o link oficial que o provedor de
cobrança gerou, e o pagamento volta por webhook assinado (`app/api/cobranca_webhook.py`).

- `criar` é idempotente pela `chave_idempotencia`: repetir a chamada devolve a mesma cobrança.
- `referencia` volta no webhook e identifica `{tenant_id}.{pedido_id}` (assinada pelo provedor).
- O provedor real é pendência humana (conta, chaves e contrato): `docs/runbooks/
  ATIVACAO-NUMERO-META-CLOUD-API.md`. Enquanto `COBRANCA_PROVIDER=desligado`, o chat anota o
  plano e os dados e passa a cobrança ao responsável, sem link nenhum.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol


class CobrancaError(Exception):
    """Falha do provedor de cobrança: o chat volta para a passagem ao responsável."""


@dataclass(frozen=True, slots=True)
class Cobranca:
    id_externo: str
    url: str


@dataclass(frozen=True, slots=True)
class PedidoCobranca:
    chave_idempotencia: str
    referencia: str
    descricao: str
    valor_centavos: int
    email: str
    expira_em: datetime


class CobrancaGateway(Protocol):
    async def criar(self, pedido: PedidoCobranca) -> Cobranca: ...


@dataclass
class FakeCobrancaGateway:
    """Cobrança fictícia, determinística pela chave de idempotência (testes e demonstração)."""

    base_url: str = "https://cobranca.exemplo.test/c"
    pedidos: list[PedidoCobranca] = field(default_factory=list)
    falhar: bool = False

    async def criar(self, pedido: PedidoCobranca) -> Cobranca:
        if self.falhar:
            raise CobrancaError("provedor fake configurado para falhar")
        self.pedidos.append(pedido)
        codigo = hashlib.sha256(pedido.chave_idempotencia.encode()).hexdigest()[:16]
        return Cobranca(id_externo=f"fake_{codigo}", url=f"{self.base_url}/{codigo}")
