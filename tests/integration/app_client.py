"""Cliente de teste da API do app móvel (D098): login em 3 etapas, Bearer e relógio controlado."""

from __future__ import annotations

import itertools
import secrets
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.adapters.whatsapp import FakeWhatsAppGateway
from app.core.config import Settings
from app.core.crypto import Keyring
from app.core.rls import global_session, tenant_session
from app.core.security import hash_password, new_totp_secret, totp_code
from app.main import create_app
from app.models import (
    AppUser,
    Contact,
    Conversation,
    Handoff,
    Message,
    PrivacyNotice,
    Tenant,
    TenantMember,
)
from app.models.enums import Direction, MemberRole, TenantStatus
from app.web.auth import totp_context
from tests.conftest import TEST_ENCRYPTION_KEYS
from tests.factories import create_tenant, create_user, seed_tenant_data
from tests.integration.panel_client import BASE_URL, PASSWORD, Clock

# Números do simulador (nunca vão à Meta) sem repetir no processo: 3 dígitos aleatórios
# colidiam na mesma imobiliária (`uq_contact_tenant_id_phone_e164`) em suíte completa.
_PHONES: Iterator[str] = (
    # Primeiro dígito até 8: o 9 depois da faixa do simulador é a sub-faixa do test-drive (D106).
    f"+5500999990{n % 90_000:05d}"
    for n in itertools.count(secrets.randbelow(90_000))
)
LEAD_PHONES: Iterator[str] = (
    # Cliente comum (fora da faixa simulada): conversa que chama a equipe, inclusive por push.
    f"+5511900{n % 1_000_000:06d}"
    for n in itertools.count(secrets.randbelow(1_000_000))
)

Sessions = async_sessionmaker[AsyncSession]
API = "/api/v1/app"
KEYRING = Keyring.parse(TEST_ENCRYPTION_KEYS)


@dataclass
class Person:
    user_id: uuid.UUID
    email: str
    totp_secret: str | None
    name: str


@dataclass
class Team:
    tenant_id: uuid.UUID
    gestor: Person
    corretor: Person
    outro: Person
    """Segundo corretor da mesma imobiliária."""


@dataclass
class AppClient:
    http: TestClient
    clock: Clock
    gateway: FakeWhatsAppGateway
    tokens: dict[str, str] = field(default_factory=dict)

    def run(self, fn: Any, *args: Any) -> Any:
        portal = self.http.portal
        assert portal is not None
        return portal.call(fn, *args)

    def _headers(self, token: str | None) -> dict[str, str]:
        access = token if token is not None else self.tokens.get("access_token")
        return {"Authorization": f"Bearer {access}"} if access else {}

    def get(self, path: str, *, token: str | None = None, **kwargs: Any) -> Response:
        return self.http.get(f"{API}{path}", headers=self._headers(token), **kwargs)

    def post(self, path: str, body: Any = None, *, token: str | None = None) -> Response:
        return self.http.post(f"{API}{path}", json=body, headers=self._headers(token))

    def put(self, path: str, body: Any = None, *, token: str | None = None) -> Response:
        return self.http.put(f"{API}{path}", json=body, headers=self._headers(token))

    def delete(
        self, path: str, body: dict[str, Any] | None = None, *, token: str | None = None
    ) -> Response:
        return self.http.request("DELETE", f"{API}{path}", json=body, headers=self._headers(token))

    def totp(self, person: Person) -> str:
        self.clock.advance(seconds=30)  # cada código vale uma vez por passo
        assert person.totp_secret
        return totp_code(person.totp_secret, self.clock())

    def login(self, person: Person, tenant_id: uuid.UUID | None = None) -> dict[str, Any]:
        step = self.post("/auth/login", {"email": person.email, "password": PASSWORD})
        assert step.status_code == 200, step.text
        body = self.post(
            "/auth/totp", {"mfa_token": step.json()["mfa_token"], "code": self.totp(person)}
        ).json()
        if body.get("tenant_choice_required"):
            assert tenant_id is not None
            body = self.post(
                "/auth/escolher",
                {"choice_token": body["choice_token"], "tenant_id": str(tenant_id)},
            ).json()
        assert "access_token" in body, body
        self.tokens = {"access_token": body["access_token"], "refresh_token": body["refresh_token"]}
        return dict(body)


@contextmanager
def app_client(settings: Settings) -> Iterator[AppClient]:
    clock = Clock(now=datetime.now().astimezone())
    gateway = FakeWhatsAppGateway()
    with TestClient(create_app(settings), base_url=BASE_URL) as http:
        state: Any = http.app.state  # type: ignore[attr-defined]
        state.auth.clock = clock
        state.gateway = gateway
        state.handoffs.gateway = gateway
        state.visits.gateway = gateway
        state.app_api.ping_seconds = 0.2
        state.app_api.stream_seconds = 2.0
        client = AppClient(http, clock, gateway)
        client.run(state.redis.flushdb)
        yield client


async def create_person(
    app: Sessions, *, name: str = "Pessoa", operator: bool = False, totp: bool = True
) -> Person:
    user_id = uuid.uuid4()
    secret = new_totp_secret() if totp else None
    email = f"{name.split(maxsplit=1)[0].lower()}-{user_id.hex[:10]}@exemplo.com"
    async with global_session(app) as session:
        session.add(AppUser(
            id=user_id, email=email, display_name=name, is_operator=operator,
            password_hash=hash_password(PASSWORD),
            totp_secret_enc=KEYRING.encrypt(secret, context=totp_context(user_id))
            if secret else None,
        ))  # fmt: skip
    return Person(user_id, email, secret, name)


async def add_member(app: Sessions, tenant_id: uuid.UUID, person: Person, role: MemberRole) -> None:
    async with tenant_session(app, tenant_id) as session:
        session.add(TenantMember(tenant_id=tenant_id, user_id=person.user_id, role=role))


async def create_team(
    ops: Sessions, app: Sessions, status: TenantStatus = TenantStatus.ACTIVE
) -> Team:
    tenant_id = await create_tenant(ops, "Imobiliária do App", status)
    gestor = await create_person(app, name="Gestora Ana")
    corretor = await create_person(app, name="Corretor Bruno")
    outro = await create_person(app, name="Corretora Carla")
    await add_member(app, tenant_id, gestor, MemberRole.GESTOR)
    await add_member(app, tenant_id, corretor, MemberRole.CORRETOR)
    await add_member(app, tenant_id, outro, MemberRole.CORRETOR)
    return Team(tenant_id, gestor, corretor, outro)


@dataclass
class Chat:
    conversation_id: uuid.UUID
    handoff_id: uuid.UUID
    contact_id: uuid.UUID


async def create_chat(
    app: Sessions, tenant_id: uuid.UUID, *, phone: str | None = None, channel: str = "whatsapp",
    last_inbound: datetime | None = None, opted_out: datetime | None = None,
) -> Chat:  # fmt: skip
    """Conversa com uma mensagem do cliente e uma passagem aberta. Telefone do simulador por
    padrão (nada sai para a Meta; status `simulated`)."""
    phone = phone or next(_PHONES)
    async with tenant_session(app, tenant_id) as session:
        notice = PrivacyNotice(
            tenant_id=tenant_id, version=uuid.uuid4().int % 10**6 + 2, content="Aviso",
            content_hash=uuid.uuid4().hex * 2,
        )  # fmt: skip
        contact = Contact(
            tenant_id=tenant_id, phone_e164=phone, channel=channel, profile_name="Cliente Teste",
            opted_out_at=opted_out,
        )  # fmt: skip
        session.add_all([notice, contact])
        await session.flush()
        conversation = Conversation(
            tenant_id=tenant_id, contact_id=contact.id, privacy_notice_id=notice.id
        )
        session.add(conversation)
        await session.flush()
        session.add(Message(
            tenant_id=tenant_id, conversation_id=conversation.id, direction=Direction.INBOUND,
            kind="text", body="Quero falar com alguém", external_timestamp=last_inbound,
        ))  # fmt: skip
        handoff = Handoff(
            tenant_id=tenant_id, conversation_id=conversation.id, reason="human",
            summary={"pedido": {"guests": 4}},
        )  # fmt: skip
        session.add(handoff)
        await session.flush()
        return Chat(conversation.id, handoff.id, contact.id)


async def seed_catalog(ops: Sessions, app: Sessions, tenant_id: uuid.UUID) -> None:
    """Planilha aprovada com a CASA01 (diária a partir de R$ 1.500) e um bloqueio no Réveillon.
    Usa uma pessoa à parte (a semente a torna gestora) e deixa uma passagem a mais no tenant."""
    ids = await seed_tenant_data(app, tenant_id, await create_user(app))
    async with tenant_session(app, tenant_id) as session:  # resumo no formato do pipeline
        await session.execute(update(Handoff).values(summary={"pedido": {"guests": 12}}))
    async with ops() as session, session.begin():
        await session.execute(
            update(Tenant)
            .where(Tenant.id == tenant_id)
            .values(active_snapshot_id=ids["snapshot_id"])
        )
