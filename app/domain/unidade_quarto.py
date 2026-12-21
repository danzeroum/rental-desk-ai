"""Modo `unidade_quarto` da Tela-Ponte (D135): o QR dentro da casa ou do quarto. Puro, sem I/O.

O mesmo motor de QR da D129/D131 atende dois modos:

- `fachada` — o de sempre: placa na rua, Tela-Ponte do imóvel `/i/{slug}/{ref}` e adesivo
  numerado `/a/{slug}/{PREFIXO-001}` (código sequencial, intocado).
- `unidade_quarto` — adesivo dentro da unidade, com código **não enumerável**
  (`secrets.token_urlsafe(16)`, 128 bits, 22 caracteres) em `/a/{slug}/{token}`. Não redireciona
  para `/i/{ref}` (a REF é enumerável).

Os campos públicos (Wi-Fi, check-out, regras, recepção) mudam no painel sem reimprimir o QR. O
veto a senha de acesso físico é determinístico: fechadura, porta, portão, cadeado, cofre ou
tranca junto de senha/código/PIN ou de uma sequência de 3 a 8 dígitos → recusado, nunca gravado.
"""

from __future__ import annotations

import re
import secrets
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.domain import dmn08_seguranca as dmn08
from app.domain.cues import fold

TOKEN_BYTES: Final = 16
TOKEN_RE: Final = re.compile(r"^[A-Za-z0-9_-]{22}$")
MAX_REGRAS: Final = 5
MAX_REGRA: Final = 140
_ACESSO_FISICO: Final = re.compile(
    r"\b(?:fechadura|porta|portao|portaria|cadeado|cofre|tranca|trinco|lockbox|smart ?lock"
    r"|chaveiro|chave|garagem|interfone|alarme)s?\b"
)
_SEGREDO: Final = re.compile(r"\b(?:senha|codigo|cod|pin|combinacao|segredo|password|digite)\b")
_DIGITOS: Final = re.compile(r"(?<!\d)\d{3,8}(?!\d)")
_CEP: Final = re.compile(r"\b\d{5}-?\d{3}\b")
_HORA: Final = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$")
_TELEFONE: Final = re.compile(r"^\d{10,13}$")


class ModoPonte(StrEnum):
    FACHADA = "fachada"
    UNIDADE_QUARTO = "unidade_quarto"


def novo_token() -> str:
    return secrets.token_urlsafe(TOKEN_BYTES)


def modo_do_codigo(codigo: str) -> ModoPonte | None:
    """Despacho do `/a/{slug}/{código}` pelo formato: o antigo segue intocado."""
    if TOKEN_RE.fullmatch(codigo):
        return ModoPonte.UNIDADE_QUARTO
    if re.fullmatch(r"[A-Za-z0-9]{6}-\d{3}", codigo):
        return ModoPonte.FACHADA
    return None


def acesso_fisico(texto: str) -> bool:
    """Senha ou PIN de fechadura, porta, portão, cadeado, cofre... (fail-closed)."""
    dobrado = fold(texto)
    if not _ACESSO_FISICO.search(dobrado):
        return False
    return bool(_SEGREDO.search(dobrado) or _DIGITOS.search(dobrado))


def _texto_publico(texto: str) -> str:
    if acesso_fisico(texto):
        raise ValueError("acesso_fisico")
    if _CEP.search(texto):
        raise ValueError("endereco")
    saida = dmn08.avaliar(dmn08.EntradaSeguranca(texto=texto, origem=dmn08.Origem.PAINEL))
    if saida.injecao_detectada or saida.rota is dmn08.Rota.BLOQUEIO:
        raise ValueError("texto_bloqueado")
    return texto


class CamposPublicos(BaseModel):
    """O que a unidade mostra ao hóspede. Campo fora desta lista é recusado (`extra=forbid`)."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    wifi_ssid: str = Field(default="", max_length=32)
    wifi_senha: str = Field(default="", max_length=63)
    checkout: str = Field(default="", max_length=5)
    regras: tuple[str, ...] = ()
    telefone_recepcao: str = ""

    @field_validator("wifi_ssid")
    @classmethod
    def _ssid(cls, valor: str) -> str:
        return _texto_publico(valor) if valor else valor

    @field_validator("wifi_senha")
    @classmethod
    def _senha_wifi(cls, valor: str) -> str:
        if valor and not 8 <= len(valor) <= 63:  # noqa: PLR2004 - WPA2: 8 a 63 caracteres
            raise ValueError("wifi_senha_tamanho")
        return valor

    @field_validator("checkout")
    @classmethod
    def _checkout(cls, valor: str) -> str:
        if valor and not _HORA.fullmatch(valor):
            raise ValueError("checkout_formato")
        return valor

    @field_validator("regras")
    @classmethod
    def _regras(cls, valor: tuple[str, ...]) -> tuple[str, ...]:
        limpas = tuple(r.strip() for r in valor if r.strip())
        if len(limpas) > MAX_REGRAS or any(len(r) > MAX_REGRA for r in limpas):
            raise ValueError("regras_tamanho")
        return tuple(_texto_publico(r) for r in limpas)

    @field_validator("telefone_recepcao")
    @classmethod
    def _telefone(cls, valor: str) -> str:
        digitos = re.sub(r"\D", "", valor)
        if digitos and not _TELEFONE.fullmatch(digitos):
            raise ValueError("telefone_invalido")
        return digitos

    @model_validator(mode="after")
    def _wifi_coerente(self) -> CamposPublicos:
        if self.wifi_senha and not self.wifi_ssid:
            raise ValueError("wifi_sem_rede")
        return self


ERROS: Final = {
    "acesso_fisico": "Senha, código ou PIN de fechadura, porta, portão, cadeado ou cofre não pode "
    "ir para a tela pública. Envie esse dado ao hóspede pelo canal privado da reserva.",
    "endereco": "Endereço e CEP não aparecem na tela da unidade (D101).",
    "texto_bloqueado": "O texto parece uma instrução para o assistente e foi recusado.",
    "wifi_senha_tamanho": "A senha do Wi-Fi precisa ter de 8 a 63 caracteres.",
    "wifi_sem_rede": "Informe o nome da rede (SSID) junto com a senha do Wi-Fi.",
    "checkout_formato": "Use o horário de check-out no formato HH:MM (ex.: 11:00).",
    "regras_tamanho": f"Até {MAX_REGRAS} regras, cada uma com até {MAX_REGRA} caracteres.",
    "telefone_invalido": "Telefone da recepção: DDD + número (10 a 13 dígitos).",
}


def codigo_erro(exc: Exception) -> str:
    """Primeiro código fechado da validação (o painel mostra a frase da tabela `ERROS`)."""
    texto = str(exc)
    return next((codigo for codigo in ERROS if codigo in texto), "texto_bloqueado")


@dataclass(frozen=True)
class VistaUnidade:
    """Só o que vai para a página pública: nada de endereço, porta, hóspede ou conversa."""

    hospedagem: str
    wifi_ssid: str
    wifi_senha: str
    checkout: str
    regras: tuple[str, ...]
    telefone_recepcao: str
    whatsapp_recepcao: str | None
