"""Conferência antes do piloto (D090), partes sem banco: marca antiga, ativos da marca v3,
contraste dos tokens, avisos de configuração e o relatório."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from app import piloto
from app.piloto import Level
from tests.conftest import make_settings, production_settings

SVG = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1 1"><path d="M0 0h1v1z"/></svg>'


def test_the_repository_passes_the_static_checks() -> None:
    """O que vai para o piloto: sem marca antiga, ativos íntegros e contraste AA."""
    checks = piloto.static_checks()
    assert [c.level for c in checks] == [Level.OK] * 3, checks


@pytest.mark.parametrize(
    "line",
    [
        "<title>Balcão Certo</title>",
        "subject = '[Rental Desk] alerta'",
        "operado pela plataforma rental desk",
        "<footer>assistentecerto.com · um produto BuildToValue</footer>",
    ],
)
def test_old_brand_is_found_with_file_and_line(tmp_path: Path, line: str) -> None:
    app = tmp_path / "app"
    (app / "web").mkdir(parents=True)
    (app / "web" / "pagina.html").write_text(f"<p>ok</p>\n{line}\n", encoding="utf-8")
    (check,) = piloto.check_old_brand(app)
    assert check.level is Level.FAIL
    assert check.detail == "app/web/pagina.html:2"


def test_technical_name_is_not_the_old_brand(tmp_path: Path) -> None:
    """`rental-desk-ai` é o nome do repositório, da imagem e do banco: não chega ao cliente."""
    (tmp_path / "db.py").write_text('application_name = "rental-desk-ai"\n', encoding="utf-8")
    (check,) = piloto.check_old_brand(tmp_path)
    assert check.level is Level.OK


def _marca(tmp_path: Path) -> Path:
    copy = tmp_path / "marca"
    shutil.copytree(piloto.MARCA, copy)
    return copy


@pytest.mark.parametrize(
    ("name", "content", "why"),
    [
        ("simbolo-claro.svg", SVG.replace("<path", "<style>p{}</style><path"), "embutido"),
        ("simbolo-escuro.svg", SVG.replace("<path", '<path style="fill:red"'), "embutido"),
        ("logo-horizontal-claro.svg", "<svg><path></svg>", "malformado"),
        ("og-image.png", "<html>erro 404</html>", "não é PNG"),
        ("favicon.ico", "", "ausente ou vazio"),
    ],
)
def test_broken_brand_asset_fails(tmp_path: Path, name: str, content: str, why: str) -> None:
    marca = _marca(tmp_path)
    (marca / name).write_text(content, encoding="utf-8")
    (check,) = piloto.check_marca(marca)
    assert check.level is Level.FAIL
    assert name in check.detail and why in check.detail


def test_missing_brand_asset_fails(tmp_path: Path) -> None:
    marca = _marca(tmp_path)
    (marca / "apple-touch-icon.png").unlink()
    (check,) = piloto.check_marca(marca)
    assert check.level is Level.FAIL and "apple-touch-icon.png" in check.detail


def test_contrast_pins_the_strong_border_and_reports_the_failing_pair() -> None:
    css = piloto.PAINEL_CSS.read_text(encoding="utf-8")
    (good,) = piloto.check_contrast(css)
    assert good.level is Level.OK
    (changed,) = piloto.check_contrast(
        css.replace("--borda-forte: #83867d", "--borda-forte: #8c8f86")
    )
    assert changed.level is Level.FAIL
    assert "claro: --borda-forte devia ser #83867d" in changed.detail
    assert (
        "claro: --borda-forte sobre --superficie-2" in changed.detail
    )  # o valor do pacote reprova


def test_development_settings_warn_but_do_not_fail() -> None:
    checks = {c.name: c for c in piloto.check_settings(make_settings())}
    assert checks["ENV"].level is Level.WARN
    assert checks["WHATSAPP_ECHO_MUTE"].level is Level.WARN
    assert checks["Google Agenda"].level is Level.WARN
    assert all(c.level is not Level.FAIL for c in checks.values())


def test_production_with_echo_mute_and_google_has_no_warning() -> None:
    settings = production_settings(
        whatsapp_echo_mute=True, google_oauth_client_id="id", google_oauth_client_secret="s"
    )
    assert all(c.level is Level.OK for c in piloto.check_settings(settings))


def test_invalid_environment_fails_with_the_reason(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("DATABASE_URL", "REDIS_URL", "DATA_ENCRYPTION_KEYS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("SECRET_KEY", "s" * 40)
    settings, (check,) = piloto.load_settings()
    assert settings is None and check.level is Level.FAIL
    assert "DATABASE_URL: Field required" in check.detail
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@db:5432/x")
    monkeypatch.setenv("REDIS_URL", "redis://redis:6379/0")
    monkeypatch.setenv("DATA_ENCRYPTION_KEYS", "k1:" + "A" * 43 + "=")
    monkeypatch.setenv("SECRET_KEY", "curta")
    _, (check,) = piloto.load_settings()
    assert "SECRET_KEY precisa ter pelo menos" in check.detail


def test_migrations_compare_applied_and_head() -> None:
    assert piloto.compare_migrations({"0022"}, {"0022"}).level is Level.OK
    behind = piloto.compare_migrations({"0021"}, {"0022"})
    assert behind.level is Level.FAIL and "make migrate" in behind.detail


def test_code_has_a_single_migration_head() -> None:
    assert len(piloto.migration_heads()) == 1


def test_report_exits_one_only_on_failure() -> None:
    text, code = piloto.report([piloto.ok("a", "x"), piloto.warn("bb", "y")])
    assert code == 0 and "AVISO  bb  y" in text and "0 falha(s), 1 aviso(s)." in text
    _, code = piloto.report([piloto.fail("a", "x")])
    assert code == 1


def test_static_command_runs_without_database(capsys: pytest.CaptureFixture[str]) -> None:
    assert piloto.main(["estatico"]) == 0
    assert "contraste WCAG AA" in capsys.readouterr().out
