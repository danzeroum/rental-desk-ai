"""Runtime de teste: servidor FastAPI real local, ambiente sintético e CLI."""

# ruff: noqa: S603 -- este modulo lanca processos locais do proprio pacote (venv de teste)

from __future__ import annotations

import contextlib
import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx2

REPO = Path(__file__).resolve().parents[3]
ARTIFACTS = REPO / "relatorios" / "e2e"

TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql://rentaldesk_app:app_pw@localhost:55432/rentaldesk_test"
)
TEST_DATABASE_MIGRATION_URL = os.environ.get(
    "TEST_DATABASE_MIGRATION_URL",
    "postgresql://rentaldesk_owner:owner_pw@localhost:55432/rentaldesk_test",
)
TEST_DATABASE_OPS_URL = os.environ.get(
    "TEST_DATABASE_OPS_URL", "postgresql://rentaldesk_ops:ops_pw@localhost:55432/rentaldesk_test"
)
TEST_REDIS_URL = os.environ.get("TEST_REDIS_URL", "redis://localhost:56379/15")

PASSWORD = "girassol azul na varanda"  # senha sintética padrão dos testes do repositório
OPERATOR_EMAIL = "operador.e2e@exemplo.com"
GESTOR_EMAIL = "gestor.e2e@exemplo.com"


def ensure_artifacts() -> Path:
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    return ARTIFACTS


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def app_env(base_url: str, extra: dict[str, str] | None = None) -> dict[str, str]:
    """Ambiente do servidor/processos de teste (mesmos valores sintéticos dos testes)."""
    env = {
        "ENV": "test",
        "SECRET_KEY": "x" * 48,
        "DATA_ENCRYPTION_KEYS": "k1:QUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUE=",
        "WHATSAPP_APP_SECRET": "segredo-do-app-de-teste",
        "WHATSAPP_VERIFY_TOKEN": "token-de-verificacao",
        "DATABASE_URL": TEST_DATABASE_URL,
        "DATABASE_OPS_URL": TEST_DATABASE_OPS_URL,
        "REDIS_URL": TEST_REDIS_URL,
        "PUBLIC_BASE_URL": base_url,
        "ERASURE_LEDGER_PATH": str(ARTIFACTS / "erasures.jsonl"),
        "MEDIA_STORAGE_DIR": str(ARTIFACTS / "media"),
        "APP_API_RATE_PER_MINUTE": "0",
        "LOG_LEVEL": "INFO",
    }
    env.update(extra or {})
    return env


class ServerProcess:
    """Servidor FastAPI real (uvicorn) em subprocesso, pronto para o navegador."""

    def __init__(self, port: int, env: dict[str, str]) -> None:
        self.port = port
        self.env = env
        self.log_path = ARTIFACTS / "server.log"
        self.process: subprocess.Popen[bytes] | None = None

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start(self, timeout: float = 90.0) -> None:
        ensure_artifacts()
        log = self.log_path.open("ab")
        cmd = [
            sys.executable,
            "-m",
            "uvicorn",
            "tests.e2e.server_app:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(self.port),
            "--log-level",
            "info",
        ]
        self.process = subprocess.Popen(
            cmd,
            cwd=str(REPO),
            stdout=log,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
            env={**os.environ, **self.env},
        )
        deadline = time.time() + timeout
        last_error = ""
        while time.time() < deadline:
            if self.process.poll() is not None:
                break
            try:
                response = httpx2.get(f"{self.base_url}/health/live", timeout=2.0)
                if response.status_code == 200:
                    log.close()
                    return
            except Exception as exc:
                last_error = str(exc)
            time.sleep(0.5)
        code = self.process.returncode
        self.stop()
        raise RuntimeError(
            f"servidor não subiu (exit {code}); último erro: {last_error}\n"
            f"--- últimas linhas do log ---\n{self._tail_log()}"
        )

    def _tail_log(self, lines: int = 60) -> str:
        if not self.log_path.exists():
            return "(sem log)"
        text = self.log_path.read_text(encoding="utf-8", errors="replace")
        return "\n".join(text.splitlines()[-lines:])

    def stop(self) -> None:
        if self.process is None:
            return
        with contextlib.suppress(ProcessLookupError):
            os.killpg(os.getpgid(self.process.pid), signal.SIGTERM)
        try:
            self.process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(os.getpgid(self.process.pid), signal.SIGKILL)
            self.process.wait(timeout=5)
        self.process = None


def run_cli(
    args: list[str], *, env: dict[str, str] | None = None, timeout: float = 90.0
) -> subprocess.CompletedProcess[str]:
    """Roda `python -m app.cli ...` no mesmo venv/ambiente dos testes."""
    return subprocess.run(
        [sys.executable, "-m", "app.cli", *args],
        cwd=str(REPO),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
        env={**os.environ, **(env or {})},
    )


def run_importer(
    args: list[str], *, env: dict[str, str] | None = None, timeout: float = 90.0
) -> subprocess.CompletedProcess[str]:
    """Roda `python -m app.importer ...` (planilha/feed)."""
    return subprocess.run(
        [sys.executable, "-m", "app.importer", *args],
        cwd=str(REPO),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
        env={**os.environ, **(env or {})},
    )


def run_cli_local_feed(
    args: list[str], *, env: dict[str, str] | None = None, timeout: float = 120.0
) -> subprocess.CompletedProcess[str]:
    """CLI com o interceptador de feeds locais ativo (via tests.e2e.support.cli_feed).

    Roda o MESMO codigo de producao do comando; apenas o transporte do feed e fake,
    contido neste processo dedicado de teste.
    """
    return subprocess.run(
        [sys.executable, "-m", "tests.e2e.support.cli_feed", *args],
        cwd=str(REPO),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
        env={**os.environ, **(env or {})},
    )
