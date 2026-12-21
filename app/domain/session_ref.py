"""`session_ref` do chat da Ficha Web (D139). Puro, sem I/O.

O navegador recebe um token assinado (HMAC-SHA256, chave derivada do `SECRET_KEY` com rótulo
próprio) que prende a sessão a **uma** imobiliária e a **um** imóvel por 24 h. Conferido com
`hmac.compare_digest`; assinatura errada, prazo vencido ou escopo trocado valem o mesmo "sessão
inválida". O token não guarda nada da conversa: só o escopo, o prazo e um id aleatório.

O contexto da sessão (gravado no Redis, com o mesmo TTL) é fechado por Pydantic
`extra="forbid"`: `ref_imovel`, `filtros_vistos` e `topico_pendente`, todos de listas fechadas.
Nenhum trecho do que o visitante digitou entra nele.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import re
import secrets
import uuid
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Final

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.domain.ficha_chips import Topico

ROTULO: Final = "rental-desk:ficha-chat:v1"
VERSAO: Final = 1
TTL: Final = timedelta(hours=24)
MAX_TOKEN: Final = 400
VISITANTE_PREFIXO: Final = "fw-"
"""`contact.external_user_id` do visitante da Ficha Web: `fw-` + hash. O hífen não existe num
hash hexadecimal, então o worker distingue este visitante do chat do site (D082) sem coluna nova."""
_SID: Final = re.compile(r"^[A-Za-z0-9_-]{16,32}$")
_REF: Final = r"^[A-Z0-9][A-Z0-9_-]{0,19}$"
_HEX64: Final = re.compile(r"^[0-9a-f]{64}$")


class Recusa(StrEnum):
    INVALIDA = "invalida"
    EXPIRADA = "expirada"
    ESCOPO = "escopo"


class _Carga(BaseModel):
    """O que vai assinado dentro do token. Campo a mais é recusa."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    v: int = Field(ge=VERSAO, le=VERSAO)
    t: str = Field(pattern=r"^[0-9a-f]{32}$")
    r: str = Field(pattern=_REF)
    s: str = Field(pattern=_SID.pattern)
    e: int = Field(ge=0)


class ContextoSessao(BaseModel):
    """Estado zero-PII da sessão: só códigos de listas fechadas, nunca texto do visitante."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    ref_imovel: str = Field(pattern=_REF)
    filtros_vistos: list[Topico] = Field(default_factory=list, max_length=len(Topico))
    topico_pendente: Topico | None = None

    def com_topico(self, topico: Topico) -> ContextoSessao:
        vistos = list(self.filtros_vistos)
        if topico not in vistos:
            vistos.append(topico)
        return ContextoSessao(
            ref_imovel=self.ref_imovel, filtros_vistos=vistos, topico_pendente=topico
        )


def chave(secret_key: str) -> bytes:
    """Chave derivada do `SECRET_KEY`: nenhum segredo novo no ambiente."""
    return hmac.new(secret_key.encode(), ROTULO.encode(), hashlib.sha256).digest()


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _assinatura(key: bytes, corpo: str) -> str:
    return hmac.new(key, corpo.encode(), hashlib.sha256).hexdigest()


def emitir(key: bytes, tenant_id: uuid.UUID, ref: str, agora: datetime) -> tuple[str, str]:
    """Novo `session_ref` → (token, id da sessão)."""
    sid = secrets.token_urlsafe(16)
    carga = _Carga(v=VERSAO, t=tenant_id.hex, r=ref, s=sid, e=int((agora + TTL).timestamp()))
    corpo = _b64(json.dumps(carga.model_dump(), separators=(",", ":")).encode())
    return f"{corpo}.{_assinatura(key, corpo)}", sid


def conferir(
    key: bytes, token: str | None, tenant_id: uuid.UUID, ref: str, agora: datetime
) -> str | Recusa:
    """Id da sessão se o token é deste tenant e deste imóvel e está no prazo; senão a recusa."""
    if not token or len(token) > MAX_TOKEN or token.count(".") != 1:
        return Recusa.INVALIDA
    corpo, assinatura = token.split(".")
    if not _HEX64.match(assinatura) or not hmac.compare_digest(_assinatura(key, corpo), assinatura):
        return Recusa.INVALIDA
    try:
        carga = _Carga.model_validate(json.loads(_unb64(corpo)))
    except (ValueError, binascii.Error, ValidationError):
        return Recusa.INVALIDA
    if carga.e <= int(agora.timestamp()):
        return Recusa.EXPIRADA
    if not (hmac.compare_digest(carga.t, tenant_id.hex) and carga.r == ref):
        return Recusa.ESCOPO
    return carga.s


def visitante(sid: str) -> str:
    """`contact.external_user_id`: `fw-` + SHA-256 do id da sessão (64 caracteres no total).
    Quem lê o banco não reconstrói o token."""
    return VISITANTE_PREFIXO + hashlib.sha256(f"ficha:{sid}".encode()).hexdigest()[:61]


def eh_visitante_da_ficha(external_user_id: str | None) -> bool:
    return bool(external_user_id) and str(external_user_id).startswith(VISITANTE_PREFIXO)


def ler_contexto(raw: str | bytes | None, ref: str) -> ContextoSessao:
    """Contexto gravado → modelo; ausente, estranho ou de outro imóvel → contexto limpo."""
    if raw:
        try:
            contexto = ContextoSessao.model_validate_json(raw)
        except ValidationError:
            contexto = None
        if contexto is not None and contexto.ref_imovel == ref:
            return contexto
    return ContextoSessao(ref_imovel=ref)
