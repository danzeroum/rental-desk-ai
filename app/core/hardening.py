"""Borda Never-Echo reforçada com btv-redact (PR B, pilares BTV).

A máscara clássica (`app.core.masking`) continua sendo a primeira camada. Este módulo é a camada
complementar que fecha o que ela não cobre: JWT/bearer/API keys, blocos de chave privada,
credenciais em URL, IPv4 e checagens com validação (checksum de CPF/CNPJ/cartão). Política
`log.v1`: identifica dados pessoais por tipo e mantém apenas metadados agregados (por exemplo,
últimos dígitos de um telefone), porque o propósito aqui é correlacionar eventos, não exibir.

Regra de ouro: qualquer valor removido NUNCA volta nem é ecoado — relatórios internos de
contagens ficam fora do caminho chamado.
"""

from __future__ import annotations

import threading
from typing import Any

from btv_redact.engine import DefaultRedactor, default_log_policy

__all__ = ["hardening_payload", "hardening_text"]

_borda_cache: dict[str, Any] = {}
_lock = threading.Lock()


def _borda() -> tuple[DefaultRedactor, Any]:
    """Singleton preguiçoso: evita importar o pacote pesado no caminho de boot."""
    if "redator" in _borda_cache:
        return _borda_cache["redator"], _borda_cache["politica"]
    with _lock:
        if "redator" not in _borda_cache:
            redator = DefaultRedactor()
            try:
                # Limite ampliado para campos de log: acima do padrão a política trunca e sinaliza,
                # mas nunca levanta exceção no meio do processamento (fail-safe).
                politica = default_log_policy().model_copy(update={"max_input_chars": 1_000_000})
            except Exception:  # pragma: no cover - defesa contra mudança de schema
                politica = default_log_policy()
            _borda_cache["redator"] = redator
            _borda_cache["politica"] = politica
    return _borda_cache["redator"], _borda_cache["politica"]


def hardening_text(text: str) -> str:
    """Segunda passada de redação em texto livre (estável para entradas já mascaradas)."""
    if not text:
        return text
    redator, politica = _borda()
    try:
        saida, _ = redator.redact_text(text, politica)
        return saida
    except Exception:  # pragma: no cover - limites extremos (entrada gigantesca)
        return text


def hardening_payload(payload: Any) -> Any:
    """Segunda passada em estruturas JSON-like (payloads de rastreio e exportações)."""
    redator, politica = _borda()
    try:
        saida, _ = redator.redact_mapping(payload, politica)
        return saida
    except Exception:  # pragma: no cover
        return payload
