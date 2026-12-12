"""O slug de teste não pode carregar dígitos: ele vai no link do aviso de privacidade da 1ª
resposta, e 8+ dígitos seguidos casavam a regra de telefone dos cenários (A13 intermitente)."""

import re
import uuid

from tests.factories import tenant_slug


def test_slug_has_no_digits_even_when_the_uuid_starts_with_digits() -> None:
    tenant_id = uuid.UUID("12345678-9012-4345-8678-901234567890")
    slug = tenant_slug(tenant_id)
    assert slug.startswith("t-")
    assert not re.search(r"\d", slug.removeprefix("t-"))
    assert not re.search(r"\(?\d{2}\)? ?9?\d{4}-?\d{4}", f"/privacidade/{slug}")


def test_slug_stays_unique_per_tenant() -> None:
    ids = [uuid.uuid4() for _ in range(200)]
    assert len({tenant_slug(i) for i in ids}) == len(ids)
