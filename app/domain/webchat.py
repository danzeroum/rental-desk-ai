"""Chat do site (D082): regras puras do canal `web`, sem I/O.

- **Chave pública** (`wc_…`): é o que o script do site carrega. Endereça o canal, não a
  imobiliária: não revela o id interno e pode ser trocada no painel sem mexer em mais nada.
- **Origens autorizadas:** só páginas desses endereços (esquema + host + porta) conversam com o
  canal. HTTPS obrigatório; `http://localhost` só fora de produção (teste do site).
- **Sessão do visitante:** token aleatório entregue ao navegador. No banco fica só o SHA-256
  (o `external_user_id` do contato), então quem lê o banco não consegue se passar pelo visitante.
- **Texto:** limite de tamanho e sem caracteres de controle antes de entrar no pipeline.
"""

from __future__ import annotations

import hashlib
import re
import secrets
import unicodedata
from typing import Final
from urllib.parse import urlsplit

CHANNEL: Final = "web"
KEY_PREFIX: Final = "wc_"
KEY_FORMAT: Final = re.compile(r"^wc_[A-Za-z0-9_-]{20,40}$")
SESSION_FORMAT: Final = re.compile(r"^[A-Za-z0-9_-]{32,64}$")
CLIENT_ID_FORMAT: Final = re.compile(r"^[A-Za-z0-9-]{8,40}$")
MAX_ORIGINS: Final = 10
MAX_TEXT_CHARS: Final = 1000
SUBJECT_PREFIX: Final = "site:"
SUBJECT_CHARS: Final = 12
"""Código do visitante no painel (início do hash): 48 bits, sem colisão prática por imobiliária."""
LOCAL_HOSTS: Final = frozenset({"localhost", "127.0.0.1"})


class OriginError(ValueError):
    """Endereço de site inválido; a mensagem vai para o painel."""


def new_key() -> str:
    return f"{KEY_PREFIX}{secrets.token_urlsafe(24)}"


def new_session_token() -> str:
    return secrets.token_urlsafe(32)


def valid_key(key: str) -> bool:
    return bool(KEY_FORMAT.match(key))


def valid_session(token: str | None) -> bool:
    return token is not None and bool(SESSION_FORMAT.match(token))


def visitor_id(session_token: str) -> str:
    """O que fica no banco (`contact.external_user_id`): hash do token, 64 caracteres."""
    return hashlib.sha256(session_token.encode()).hexdigest()


def subject_code(external_user_id: str) -> str:
    """Como o visitante aparece no painel e no pedido de titular: `site:<12 hex>`."""
    return f"{SUBJECT_PREFIX}{external_user_id[:SUBJECT_CHARS]}"


def normalize_origin(raw: str, *, allow_local: bool) -> str:
    """`https://www.Exemplo.com.br/contato` → `https://www.exemplo.com.br`."""
    text = raw.strip().rstrip("/")
    if "://" not in text:
        text = f"https://{text}"
    parts = urlsplit(text)
    host = (parts.hostname or "").lower()
    if not host or parts.username or parts.password:
        raise OriginError(f"“{raw.strip()}” não é um endereço de site")
    if parts.path not in ("", "/") or parts.query or parts.fragment:
        raise OriginError(f"use só o endereço do site, sem página: {parts.scheme}://{host}")
    local = host in LOCAL_HOSTS
    if parts.scheme != "https" and not (local and allow_local and parts.scheme == "http"):
        raise OriginError(f"o site precisa usar HTTPS: {raw.strip()}")
    if local and not allow_local:
        raise OriginError("endereço local (localhost) só vale em ambiente de teste")
    if "." not in host and not local:
        raise OriginError(f"“{host}” não parece um domínio")
    port = f":{parts.port}" if parts.port else ""
    return f"{parts.scheme}://{host}{port}"


def parse_origins(raw: str, *, allow_local: bool) -> list[str]:
    """Um endereço por linha ou separados por vírgula; repetidos contam uma vez."""
    found: list[str] = []
    for piece in re.split(r"[\s,;]+", raw):
        if piece and (origin := normalize_origin(piece, allow_local=allow_local)) not in found:
            found.append(origin)
    if len(found) > MAX_ORIGINS:
        raise OriginError(f"no máximo {MAX_ORIGINS} sites por imobiliária")
    return found


def origin_allowed(origin: str | None, allowed: list[str]) -> bool:
    """Comparação exata com a lista salva (o navegador manda a origem já normalizada)."""
    return origin is not None and origin.lower().rstrip("/") in allowed


def clean_text(raw: str) -> str:
    """Tab vira espaço, `\r\n` vira quebra; outros caracteres de controle (e invisíveis como o
    espaço de largura zero) saem. Corta no limite."""
    text = raw.replace("\r\n", "\n").replace("\r", "\n").replace("\t", " ")
    kept = "".join(ch for ch in text if ch == "\n" or unicodedata.category(ch)[0] != "C")
    collapsed = re.sub(r"\n{3,}", "\n\n", kept).strip()
    return collapsed[:MAX_TEXT_CHARS]


def embed_snippet(script_url: str, key: str) -> str:
    """O que o gestor cola no site, antes de `</body>`."""
    return f'<script src="{script_url}" data-canal="{key}" defer></script>'
