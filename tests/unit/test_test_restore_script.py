"""scripts/test-restore.sh (D121) com um `docker` falso: isolamento e limpeza no trap EXIT."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "test-restore.sh"

FAKE_DOCKER = r"""#!/usr/bin/env bash
echo "$*" >> "${FAKE_LOG}"
args="$*"
case "${args}" in
  *restore-backup*)
    echo "Restaurando rentaldesk-20261218T030000.dump.gpg em rentaldesk_restore"
    exit "${FAKE_RESTORE_RC:-0}" ;;
  *"alembic current"*|*"alembic heads"*) echo "0099 (head)" ;;
  *to_regclass*) t="${args##*public.}"; echo "${t%%\')*}" ;;
  *verify-audit-chain*) echo '{"ok": true, "broken_links": []}' ;;
esac
exit 0
"""


def _run(tmp_path: Path, **env: str) -> tuple[subprocess.CompletedProcess[str], str]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    docker = bin_dir / "docker"
    docker.write_text(FAKE_DOCKER)
    docker.chmod(0o755)
    env_file = tmp_path / ".env"
    env_file.write_text(
        "SMTP_SENDER=Assistente Certo <nao-responda@x.com>\n"
        "BACKUP_PASSPHRASE=frase-do-teste   # comentário\nIMAGE_NAME=rd\nAPP_VERSION=v9\n"
    )
    log = tmp_path / "docker.log"
    full_env = {
        "PATH": f"{bin_dir}:{os.environ['PATH']}", "FAKE_LOG": str(log),
        "ENV_FILE": str(env_file), **env,
    }  # fmt: skip
    bash = shutil.which("bash") or "/bin/bash"
    result = subprocess.run(  # noqa: S603 - script do próprio repositório
        [bash, str(SCRIPT)], env=full_env, capture_output=True, text=True, check=False
    )
    return result, log.read_text() if log.exists() else ""


@pytest.mark.skipif(shutil.which("bash") is None, reason="sem bash")
def test_success_is_isolated_and_cleans_up(tmp_path: Path) -> None:
    result, calls = _run(tmp_path)
    assert result.returncode == 0, result.stderr
    assert "RTO observado" in result.stdout and "RPO observado" in result.stdout
    assert "network create --internal rd-test-restore-" in calls
    assert ":/backups:ro" in calls  # volume de backups só leitura
    assert "-e BACKUP_PASSPHRASE " in calls and "frase-do-teste" not in calls  # fora do `ps`
    assert "restore-backup latest --swap" in calls
    assert "rd-backup:v9" in calls and "rd:v9 alembic current" in calls
    assert "verify-audit-chain --json" in calls
    # Nada do compose nem do banco em uso: só o descartável desta execução.
    assert "compose" not in calls and "@postgres:5432" not in calls
    for cleanup in ("rm -f -v rd-test-restore-", "network rm rd-test-restore-"):
        assert cleanup in calls


@pytest.mark.skipif(shutil.which("bash") is None, reason="sem bash")
def test_failed_restore_still_destroys_the_disposable_database(tmp_path: Path) -> None:
    result, calls = _run(tmp_path, FAKE_RESTORE_RC="1")
    assert result.returncode != 0
    assert "alembic" not in calls  # parou na restauração
    assert "rm -f -v rd-test-restore-" in calls and "network rm rd-test-restore-" in calls
    assert "ambiente descartável destruído" in result.stderr


def test_missing_env_file_fails_before_touching_docker(tmp_path: Path) -> None:
    result, calls = _run(tmp_path, ENV_FILE=str(tmp_path / "nao-existe"))
    assert result.returncode == 1 and "não encontrado" in result.stderr
    assert calls == ""
