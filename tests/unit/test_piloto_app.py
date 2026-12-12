"""`make check-piloto`, camada do app móvel (D099): variáveis sem valor na saída, Caddyfile do
SSE, rota `/auth/me` no envelope e push."""

from __future__ import annotations

import json
from pathlib import Path

import httpx2
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from app import piloto
from app.core.config import PushProvider
from app.piloto_app import ME_PATH, check_app_env, check_app_route, check_caddyfile, check_push
from app.piloto_base import Level
from tests.conftest import make_settings

CADDYFILE = Path(__file__).resolve().parents[2] / "deploy" / "Caddyfile"
SECRET = "valor-secreto-que-nao-pode-aparecer-na-saida"


def test_env_reports_presence_only() -> None:
    env = {"APP_JWT_SECRET": SECRET, "APP_JWT_ISSUER": "rental-desk-ai", "PUSH_PROVIDER": "fake"}
    (check,) = check_app_env(env)
    assert check.level is Level.OK
    assert SECRET not in check.detail
    (missing,) = check_app_env({**env, "APP_JWT_SECRET": " ", "PUSH_PROVIDER": ""})
    assert missing.level is Level.FAIL
    assert "APP_JWT_SECRET" in missing.detail
    assert "PUSH_PROVIDER" in missing.detail
    assert SECRET not in missing.detail


def test_repository_caddyfile_passes() -> None:
    checks = check_caddyfile(CADDYFILE.read_text(encoding="utf-8"))
    assert [c.level for c in checks] == [Level.OK, Level.OK, Level.OK], checks
    assert "/painel/stream" in checks[1].detail  # SSE do painel (D100)


def test_stream_without_flush_fails() -> None:
    content = CADDYFILE.read_text(encoding="utf-8").replace(
        "flush_interval -1", "# flush_interval -1"
    )
    app, panel, _ = check_caddyfile(content)
    assert app.level is Level.FAIL and panel.level is Level.FAIL
    assert "flush_interval -1" in app.detail


def test_panel_stream_needs_its_own_flush() -> None:
    """O painel (D100) não herda o `flush_interval` da rota do app."""
    content = CADDYFILE.read_text(encoding="utf-8").replace("handle /painel/stream", "handle /x")
    app, panel, _ = check_caddyfile(content)
    assert app.level is Level.OK
    assert panel.level is Level.FAIL
    assert "handle /painel/stream" in panel.detail


def test_missing_stream_route_fails() -> None:
    flush, panel, _ = check_caddyfile("example.com {\n\treverse_proxy app:8000\n}\n")
    assert flush.level is Level.FAIL and panel.level is Level.FAIL
    assert "handle /api/v1/app/stream" in flush.detail


def test_flush_elsewhere_does_not_count() -> None:
    content = """example.com {
\thandle /api/v1/app/stream {
\t\treverse_proxy app:8000
\t}
\thandle {
\t\treverse_proxy app:8000 {
\t\t\tflush_interval -1
\t\t}
\t}
}
"""
    flush, _, _ = check_caddyfile(content)
    assert flush.level is Level.FAIL


def test_compression_of_the_stream_warns() -> None:
    content = CADDYFILE.read_text(encoding="utf-8").replace(
        "encode @compress zstd gzip", "encode zstd gzip"
    )
    *_, compress = check_caddyfile(content)
    assert compress.level is Level.WARN


def test_compression_of_the_panel_stream_warns() -> None:
    content = CADDYFILE.read_text(encoding="utf-8").replace(
        "not path /api/v1/app/stream /painel/stream", "not path /api/v1/app/stream"
    )
    *_, compress = check_caddyfile(content)
    assert compress.level is Level.WARN


def test_caddy_command_reads_a_file(capsys: pytest.CaptureFixture[str]) -> None:
    assert piloto.main(["caddy", str(CADDYFILE)]) == 0
    assert "Caddy SSE" in capsys.readouterr().out


def _client(status: int, body: object | None) -> httpx2.AsyncClient:
    def reply(request: httpx2.Request) -> httpx2.Response:
        assert request.url.path == ME_PATH
        assert "authorization" not in request.headers
        if body is None:
            return httpx2.Response(status, text="Bad Gateway")
        return httpx2.Response(status, json=body)

    return httpx2.AsyncClient(transport=httpx2.MockTransport(reply))


async def test_route_in_the_envelope_passes() -> None:
    body = {"error": {"code": "UNAUTHENTICATED", "message": "Entre de novo."}}
    check = await check_app_route("http://app:8000/", _client(401, body))
    assert check.level is Level.OK


@pytest.mark.parametrize(
    ("status", "body"),
    [(200, {"user": {}}), (401, {"detail": "Not authenticated"}), (502, None)],
)
async def test_route_outside_the_contract_fails(status: int, body: object | None) -> None:
    check = await check_app_route("http://app:8000", _client(status, body))
    assert check.level is Level.FAIL


async def test_route_unreachable_fails() -> None:
    def down(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("recusado", request=request)

    client = httpx2.AsyncClient(transport=httpx2.MockTransport(down))
    check = await check_app_route("http://app:8000", client)
    assert check.level is Level.FAIL
    assert "ConnectError" in check.detail


async def test_push_fake_warns_and_fcm_checks_the_file(tmp_path: Path) -> None:
    assert (await check_push(make_settings())).level is Level.WARN
    missing = make_settings(
        push_provider=PushProvider.FCM, fcm_project_id="p",
        fcm_credentials_file=str(tmp_path / "x.json"),
    )  # fmt: skip
    assert (await check_push(missing)).level is Level.FAIL
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()  # fmt: skip
    path = tmp_path / "fcm.json"
    path.write_text(json.dumps({"client_email": "a@b", "private_key": pem}), encoding="utf-8")
    good = make_settings(
        push_provider=PushProvider.FCM, fcm_project_id="p", fcm_credentials_file=str(path)
    )
    check = await check_push(good)
    assert check.level is Level.OK
    assert "BEGIN" not in check.detail
