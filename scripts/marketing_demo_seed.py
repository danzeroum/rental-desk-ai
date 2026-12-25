"""Seed 100% fictício da mídia da landing (`make marketing-media`): só para banco descartável.

Usado por `scripts/gerar_midia_marketing.sh`, que sobe um Postgres e um Redis efêmeros e apaga
tudo ao sair. Nunca aponte para um banco de verdade: o comando se recusa a rodar sem
`MARKETING_MEDIA_EPHEMERAL=1` (variável que só o orquestrador define).

Subcomandos (resultado em JSON no arquivo de `--saida`; o stdout fica para os logs do app):

- `base`: operador, imobiliária "Imobiliária Maré Alta · Litoral Norte" em implantação, gestor
  com senha e autenticador, perfil e catálogo sintético (MA-101, MA-102, MA-204, MA-305) gravado
  como **rascunho** pela rota oficial de importação. A aprovação acontece no painel, na cena 1.
- `link --tenant-id ID --operator-id ID`: link de test-drive (modo Cliente) pelo mesmo
  `insert_link` do painel do operador, depois da aprovação, e o visitante dele com o cookie
  pronto. É o que `/demo/entrar/{token}` faz, com uma diferença só: o telefone fictício do
  visitante é fixo (`+550099999090001`, na sub-faixa do test-drive) em vez de sorteado, para a
  ficha da passagem sair igual a cada geração.

Sem dado pessoal: e-mails em `.example` (RFC 2606), sem telefone, sem endereço nem CEP de
imóvel (D101). O catálogo usa `build_catalog` (o mesmo do demo do RF25) e passa por
`prepare_import`, a mesma validação de uma planilha enviada no painel.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy.ext.asyncio import create_async_engine  # noqa: E402
from sqlalchemy.pool import NullPool  # noqa: E402

from app.adapters.factory import build_keyring  # noqa: E402
from app.adapters.link_checker import FakeLinkChecker  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.core.db import async_url  # noqa: E402
from app.core.rls import global_session, scoped_session_factory, tenant_session  # noqa: E402
from app.core.security import hash_password, hash_token, new_token, new_totp_secret  # noqa: E402
from app.domain import test_drive as td  # noqa: E402
from app.importer.sample import build_catalog  # noqa: E402
from app.importer.service import prepare_import, save_draft  # noqa: E402
from app.importer.workbook import build_workbook  # noqa: E402
from app.models import AppUser, DemoVisitor, Tenant  # noqa: E402
from app.onboarding import create_tenant  # noqa: E402
from app.web.auth import totp_context  # noqa: E402
from app.workers.test_drive import audit_link_created, cookie_value, insert_link  # noqa: E402

TENANT_NAME: Final = "Imobiliária Maré Alta · Litoral Norte"
OPERATOR_EMAIL: Final = "operador@mare-alta.example"
GESTOR_EMAIL: Final = "gestor@mare-alta.example"
PASSWORD: Final = "mare alta catalogo ficticio 2026"  # noqa: S105 - banco descartável
SEASON_YEAR: Final = 2026
PHOTOS_BASE: Final = "https://example.com/mare-alta/fotos"  # RFC 2606: domínio reservado
PROFILE: Final = {
    "service_region": "Litoral Norte (catálogo fictício)",
    "business_hours": "Segunda a sábado, das 9h às 18h",
}
# código, título, bairro, capacidade, quartos, suítes, banheiros, vagas,
# piscina, pet, festa, ar, wifi, churrasqueira, distância da praia (m), diária base (R$)
HOUSES: Final[tuple[tuple[object, ...], ...]] = (
    ("MA-101", "Casa Maré Alta", "Praia da Enseada", 8, 4, 2, 3, 2,
     True, True, False, True, True, True, 120, 1450),
    ("MA-102", "Casa Brisa do Canal", "Praia da Enseada", 6, 3, 1, 2, 2,
     True, False, False, True, True, True, 300, 1100),
    ("MA-204", "Sobrado Duna Clara", "Praia do Recanto", 10, 5, 3, 4, 3,
     True, False, True, True, True, True, 80, 2300),
    ("MA-305", "Chalé Pé de Coqueiro", "Vila do Farol", 4, 2, 1, 1, 1,
     False, True, False, False, True, False, 450, 650),
)  # fmt: skip
VISITOR_PHONE: Final = f"+{td.TEST_DRIVE_PREFIX}0001"  # sub-faixa reservada ao test-drive
RULES: Final = {
    "check-in": "a partir das 14h",
    "check-out": "até as 11h",
    "caução": "R$ 800, devolvida após a vistoria",
    "pagamento": "50% na reserva e 50% na entrada",
}


def _guard() -> None:
    if os.environ.get("MARKETING_MEDIA_EPHEMERAL") != "1":
        raise SystemExit(
            "ERRO: seed só roda no banco descartável de `make marketing-media` "
            "(MARKETING_MEDIA_EPHEMERAL=1 é definido pelo orquestrador)."
        )


def _found[T](row: T | None, what: str) -> T:
    if row is None:
        raise SystemExit(f"ERRO: {what} não encontrado(a) no banco descartável")
    return row


def catalog_bytes() -> bytes:
    data = build_catalog(
        HOUSES, SEASON_YEAR, photos_base=PHOTOS_BASE, rules=RULES,
        notes="Catálogo fictício de demonstração.", blocks=[],
    )  # fmt: skip
    return build_workbook(data)


async def base(now: datetime) -> dict[str, Any]:
    settings = get_settings()
    keyring = build_keyring(settings)
    app_engine = create_async_engine(async_url(str(settings.database_url)), poolclass=NullPool)
    ops_url = str(settings.database_ops_url)
    ops_engine = create_async_engine(async_url(ops_url), poolclass=NullPool)
    app, ops = scoped_session_factory(app_engine), scoped_session_factory(ops_engine)
    secrets = {"operator": new_totp_secret(), "gestor": new_totp_secret()}
    try:
        operator_id = uuid.uuid4()
        async with global_session(app) as session:
            session.add(AppUser(
                id=operator_id, email=OPERATOR_EMAIL, display_name="Operador da demonstração",
                is_operator=True, password_hash=hash_password(PASSWORD),
                totp_secret_enc=keyring.encrypt(secrets["operator"],
                                                context=totp_context(operator_id)),
            ))  # fmt: skip
        new = await create_tenant(
            ops, app, name=TENANT_NAME, gestor_email=GESTOR_EMAIL, gestor_name="Gestora Maré Alta",
            operator_id=None, modalities=["temporada"],
        )  # fmt: skip
        async with global_session(app) as session:
            gestor = _found(await session.get(AppUser, new.gestor_id), "gestor")
            gestor.password_hash = hash_password(PASSWORD)
            gestor.totp_secret_enc = keyring.encrypt(
                secrets["gestor"], context=totp_context(gestor.id)
            )
        report = await prepare_import(
            catalog_bytes(), today=now.date(), link_checker=FakeLinkChecker()
        )
        if not report.ok:
            raise SystemExit(f"ERRO: catálogo fictício inválido: {report.errors}")
        async with tenant_session(app, new.tenant_id, user_id=new.gestor_id) as session:
            tenant = _found(await session.get(Tenant, new.tenant_id), "imobiliária")
            tenant.institutional_profile = PROFILE
            draft = await save_draft(
                session, tenant_id=new.tenant_id, user_id=new.gestor_id, report=report,
                file_name="catalogo-mare-alta-ficticio.xlsx",
            )  # fmt: skip
        return {
            "tenant_id": str(new.tenant_id), "tenant_name": TENANT_NAME,
            "snapshot_id": str(draft.id), "operator_id": str(operator_id),
            "operator_email": OPERATOR_EMAIL, "gestor_email": GESTOR_EMAIL,
            "password": PASSWORD, "totp": secrets,
            "codes": [str(h[0]) for h in HOUSES],
        }  # fmt: skip
    finally:
        await app_engine.dispose()
        await ops_engine.dispose()


async def link(tenant_id: uuid.UUID, operator_id: uuid.UUID, now: datetime) -> dict[str, Any]:
    settings = get_settings()
    engine = create_async_engine(async_url(str(settings.database_url)), poolclass=NullPool)
    sessions = scoped_session_factory(engine)
    token = new_token()
    link_settings = td.parse_settings(
        "Demonstração Maré Alta",
        td.DEFAULT_VALIDITY,
        str(td.DEFAULT_MESSAGES),
        td.Mode.CLIENTE.value,
    )
    try:
        async with tenant_session(sessions, tenant_id, user_id=operator_id) as session:
            tenant = _found(await session.get(Tenant, tenant_id), "imobiliária")
            created = await insert_link(
                session, tenant, token=token, settings=link_settings, operator_id=operator_id,
                now=now,
            )  # fmt: skip
            await audit_link_created(session, created, operator_id)
            secret = new_token()
            session.add(
                DemoVisitor(
                    tenant_id=tenant_id,
                    link_id=created.id,
                    cookie_hash=hash_token(secret),
                    phone_e164=VISITOR_PHONE,
                )
            )
            created.visits += 1
            created.last_used_at = now
            link_id = created.id
        return {"link_id": str(link_id), "cookie": cookie_value(tenant_id, secret)}
    finally:
        await engine.dispose()


def main() -> int:
    _guard()
    parser = argparse.ArgumentParser(
        description=__doc__.splitlines()[0],
        allow_abbrev=False,
    )
    parser.add_argument("--saida", type=Path, required=True, help="arquivo JSON do resultado")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser(
        "base",
        allow_abbrev=False,
    )
    link_parser = commands.add_parser(
        "link",
        allow_abbrev=False,
    )
    link_parser.add_argument("--tenant-id", type=uuid.UUID, required=True)
    link_parser.add_argument("--operator-id", type=uuid.UUID, required=True)
    args = parser.parse_args()
    now = datetime.now(UTC)
    if args.command == "base":
        result = asyncio.run(base(now))
    else:
        result = asyncio.run(link(args.tenant_id, args.operator_id, now))
    args.saida.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
