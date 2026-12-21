"""`scripts/publicar_landing.sh`: travas de entrada, destino protegido e portão anti-marcador.

Roda o script de verdade (bash) contra pastas temporárias. Domínios em `.invalid` (RFC 2606) e
telefones de faixa fictícia: nada real entra no repositório.
"""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "publicar_landing.sh"
BASH = shutil.which("bash") or "/bin/bash"
SITE = ROOT / "marketing" / "site"
ORIGIN = "https://landing.teste-local.invalid"
APP = "https://app.teste-local.invalid"
PHONE = "5511900000000"
MARKERS = ("SEU-SUBDOMINIO", "SEU-APP", "example.com", "5500000000000")
INDEXABLE = ("index.html", "seguranca.html", "guia.html", "dados-do-site.html")

pytestmark = pytest.mark.skipif(shutil.which("perl") is None, reason="o script usa perl")


def _run(dest: Path | str, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
    base = {
        "PATH": os.environ["PATH"], "HOME": os.environ.get("HOME", "/root"),
        "TMPDIR": tempfile.gettempdir(),
        "SITE_ORIGIN": ORIGIN, "APP_ORIGIN": APP, "WHATSAPP_NUMBER": PHONE, "ALLOW_INDEX": "false",
        "DEST_DIR": str(dest),
    }  # fmt: skip
    return subprocess.run(  # noqa: S603 - script do repositório, sem shell
        [BASH, str(SCRIPT), *args], env={**base, **env}, capture_output=True, text=True,
        check=False, timeout=60,
    )  # fmt: skip


def _text_files(dest: Path) -> dict[str, str]:
    return {
        str(p.relative_to(dest)): p.read_text(encoding="utf-8")
        for p in dest.rglob("*")
        if p.is_file() and p.suffix in {".html", ".js", ".xml", ".txt", ".css", ".svg"}
    }


def test_publishes_without_any_marker_and_normalizes_trailing_slash(tmp_path: Path) -> None:
    dest = tmp_path / "www" / "site"
    result = _run(dest, SITE_ORIGIN=f"{ORIGIN}//")
    assert result.returncode == 0, result.stderr
    files = _text_files(dest)
    for name, content in files.items():
        for marker in MARKERS:
            assert marker not in content, (name, marker)
    html = files["index.html"]
    assert 'href="seguranca.html"' in html
    assert f'<link rel="canonical" href="{ORIGIN}/">' in html
    assert f'"url": "{ORIGIN}/"' in html  # JSON-LD
    assert f"{ORIGIN}//" not in html and f"{ORIGIN}//" not in files["sitemap.xml"]
    assert f"<loc>{ORIGIN}/</loc>" in files["sitemap.xml"]
    assert f'const WHATSAPP_NUMBER = "{PHONE}";' in files["config.js"]
    assert f'const SITE_ORIGIN = "{ORIGIN}";' in files["config.js"]
    assert (dest / "assets" / "demo-2026-12" / "demo-pratica.mp4").stat().st_size > 0


def test_allow_index_false_keeps_noindex_and_disallows(tmp_path: Path) -> None:
    dest = tmp_path / "site"
    assert _run(dest, ALLOW_INDEX="false").returncode == 0
    for name in (*INDEXABLE, "exemplo.html"):
        assert 'content="noindex, nofollow"' in (dest / name).read_text(encoding="utf-8"), name
    assert (dest / "robots.txt").read_text() == "User-agent: *\nDisallow: /\n"


def test_security_page_gets_origin_in_canonical_and_social_tags(tmp_path: Path) -> None:
    dest = tmp_path / "site"
    assert _run(dest).returncode == 0
    html = (dest / "seguranca.html").read_text(encoding="utf-8")
    page = f"{ORIGIN}/seguranca.html"
    assert f'<link rel="canonical" href="{page}">' in html
    assert f'<meta property="og:url" content="{page}">' in html
    assert f'<meta property="og:image" content="{ORIGIN}/assets/og-card-v4.jpg">' in html
    assert f"https://wa.me/{PHONE}" in html
    assert f"<loc>{page}</loc>" in (dest / "sitemap.xml").read_text(encoding="utf-8")
    assert (dest / "assets" / "demo-2026-12" / "dossie-lgpd-exemplo.pdf").stat().st_size > 0


def test_allow_index_true_removes_noindex_and_points_to_sitemap(tmp_path: Path) -> None:
    dest = tmp_path / "site"
    result = _run(dest, "--indexar", "true")
    assert result.returncode == 0, result.stderr
    for name in INDEXABLE:
        html = (dest / name).read_text(encoding="utf-8")
        assert "noindex" not in html and "REMOVER NO LANÇAMENTO" not in html, name
    assert (dest / "robots.txt").read_text() == (
        f"User-agent: *\nAllow: /\n\nSitemap: {ORIGIN}/sitemap.xml\n"
    )
    # A demonstração nunca é indexada, nem com ALLOW_INDEX=true (D140).
    exemplo = (dest / "exemplo.html").read_text(encoding="utf-8")
    assert 'content="noindex, nofollow"' in exemplo and "NOINDEX FIXO" in exemplo


def test_app_origin_fills_product_links(tmp_path: Path) -> None:
    dest = tmp_path / "site"
    assert _run(dest, APP_ORIGIN=f"{APP}/").returncode == 0
    html = (dest / "dados-do-site.html").read_text(encoding="utf-8")
    assert f'href="{APP}/termos"' in html and f'href="{APP}/politica-de-privacidade"' in html
    assert '<a class="botao botao-pequeno" data-cta="demo"' in html


@pytest.mark.parametrize(
    "app", ["", "http://app.teste-local.invalid", "https://SEU-APP.example.com", "https://a/b"]
)
def test_rejects_invalid_app_origin(tmp_path: Path, app: str) -> None:
    result = _run(tmp_path / "site", APP_ORIGIN=app)
    assert result.returncode == 2 and "APP_ORIGIN" in result.stderr
    assert not (tmp_path / "site").exists()


def test_noindex_left_on_an_indexable_page_fails_before_copying(tmp_path: Path) -> None:
    src = tmp_path / "origem"
    shutil.copytree(SITE, src)
    # noindex sem a marca "REMOVER NO LANÇAMENTO" nem "NOINDEX FIXO": tem de barrar a cópia.
    (src / "extra.html").write_text('<meta name="robots" content="noindex">')
    dest = tmp_path / "site"
    result = _run(dest, "--indexar", "true", LANDING_SRC=str(src))
    assert result.returncode == 4 and "extra.html" in result.stderr
    assert not dest.exists()


@pytest.mark.parametrize(
    "phone",
    ["5500000000000", "550011999998888", "5511", "11999998888", "+5511900000000",
     "55 11 90000 0000", "5501900000000", "abc"],
)  # fmt: skip
def test_rejects_invalid_whatsapp_number(tmp_path: Path, phone: str) -> None:
    result = _run(tmp_path / "site", WHATSAPP_NUMBER=phone)
    assert result.returncode == 2 and "WHATSAPP_NUMBER" in result.stderr
    assert not (tmp_path / "site").exists()


@pytest.mark.parametrize("phone", ["551130000000", "5511900000000"])
def test_accepts_12_and_13_digit_numbers(tmp_path: Path, phone: str) -> None:
    assert _run(tmp_path / "site", WHATSAPP_NUMBER=phone).returncode == 0


@pytest.mark.parametrize(
    "origin",
    ["http://landing.teste-local.invalid", "landing.teste-local.invalid", "",
     "https://SEU-SUBDOMINIO.example.com", "https://landing.teste-local.invalid/caminho",
     "https://localhost", "https://a b.invalid"],
)  # fmt: skip
def test_rejects_invalid_origin(tmp_path: Path, origin: str) -> None:
    result = _run(tmp_path / "site", SITE_ORIGIN=origin)
    assert result.returncode == 2 and "SITE_ORIGIN" in result.stderr


@pytest.mark.parametrize("dest", ["", "/", "/opt", "/opt/btv", "/opt/btv/", "/srv", "/etc"])
def test_refuses_dangerous_destinations(dest: str) -> None:
    result = _run(dest)
    assert result.returncode == 3 and "DEST_DIR" in result.stderr


def test_refuses_home_and_the_repository(tmp_path: Path) -> None:
    home = tmp_path / "casa"
    home.mkdir()
    assert _run(home, HOME=str(home)).returncode == 3
    assert _run(ROOT / "marketing" / "publicado").returncode == 3


def test_refuses_non_empty_destination_without_sync(tmp_path: Path) -> None:
    dest = tmp_path / "site"
    dest.mkdir()
    (dest / "antigo.html").write_text("versão anterior")
    result = _run(dest)
    assert result.returncode == 3 and "--sync" in result.stderr
    assert [p.name for p in dest.iterdir()] == ["antigo.html"]


@pytest.mark.parametrize("without_rsync", ["", "1"])
def test_sync_mirrors_and_removes_stale_files(tmp_path: Path, without_rsync: str) -> None:
    dest = tmp_path / "site"
    dest.mkdir()
    (dest / "antigo.html").write_text("versão anterior")
    result = _run(dest, "--sync", PUBLICAR_SEM_RSYNC=without_rsync)
    assert result.returncode == 0, result.stderr
    assert not (dest / "antigo.html").exists() and (dest / "index.html").exists()
    assert _run(dest, ALLOW_SYNC="true").returncode == 0  # a variável vale como a opção


def test_dry_run_writes_nothing(tmp_path: Path) -> None:
    dest = tmp_path / "site"
    result = _run(dest, "--dry-run", "--indexar", "true")
    assert result.returncode == 0, result.stderr
    assert "SIMULAÇÃO" in result.stdout and "./robots.txt" in result.stdout
    assert not dest.exists()


def test_leftover_marker_fails_before_copying(tmp_path: Path) -> None:
    src = tmp_path / "origem"
    shutil.copytree(SITE, src)
    # Fora do formato `https://<marcador>` que o script troca: tem de sobrar e barrar a cópia.
    (src / "extra.html").write_text("<p>contato em SEU-SUBDOMINIO.example.com</p>")
    dest = tmp_path / "site"
    result = _run(dest, LANDING_SRC=str(src))
    assert result.returncode == 4 and "extra.html" in result.stderr
    assert not dest.exists()


@pytest.mark.parametrize(
    "name", ["anexo.pdf", "anexo.mp4", "anexo.webp", "anexo.png", "fonts/anexo.woff2"]
)
def test_marker_gate_ignores_binary_assets(tmp_path: Path, name: str) -> None:
    src = tmp_path / "origem"
    shutil.copytree(SITE, src)
    payload = b"%binario SEU-SUBDOMINIO.example.com 5500000000000\n"
    (src / "assets" / name).write_bytes(payload)
    dest = tmp_path / "site"
    result = _run(dest, LANDING_SRC=str(src))
    assert result.returncode == 0, result.stderr
    assert (dest / "assets" / name).read_bytes() == payload  # binário copiado intacto


def test_local_fonts_are_published_intact_and_readable(tmp_path: Path) -> None:
    fonts = sorted((SITE / "assets" / "fonts").glob("*.woff2"))
    assert len(fonts) >= 8  # Newsreader 3, DM Sans 3, Plex Mono 2 (baixar_fontes_landing.sh)
    dest = tmp_path / "site"
    result = _run(dest)
    assert result.returncode == 0, result.stderr
    for font in fonts:
        published = dest / "assets" / "fonts" / font.name
        assert published.read_bytes() == font.read_bytes(), font.name
        assert published.stat().st_mode & stat.S_IROTH, font.name
    assert (dest / "assets" / "fonts").stat().st_mode & stat.S_IXOTH
    licenses = {p.name for p in (dest / "assets" / "fonts").glob("OFL-*.txt")}
    assert licenses == {"OFL-newsreader.txt", "OFL-dm-sans.txt", "OFL-ibm-plex-mono.txt"}


def test_bundle_is_world_readable(tmp_path: Path) -> None:
    dest = tmp_path / "site"
    assert _run(dest).returncode == 0
    for path in [dest, *dest.rglob("*")]:
        mode = path.stat().st_mode
        assert mode & stat.S_IROTH, path
        if path.is_dir():
            assert mode & stat.S_IXOTH, path


def test_temporary_bundle_is_removed(tmp_path: Path) -> None:
    work = tmp_path / "tmp"
    work.mkdir()
    assert _run(tmp_path / "site", TMPDIR=str(work)).returncode == 0
    assert _run(tmp_path / "outro", WHATSAPP_NUMBER="0", TMPDIR=str(work)).returncode == 2
    assert list(work.iterdir()) == []


# --- Rodapé institucional (RAZAO_SOCIAL, CNPJ, REGIAO_ATUACAO) ------------------------------
# Valores de teste fictícios: razão social inventada e CNPJ só de zeros, nada real no repositório.
FAKE_COMPANY = 'Maré & Filhos Tecnologia / "Ficção" <Ltda>'
FAKE_CNPJ = "00.000.000/0000-00"
FAKE_REGION = "Litoral Norte · São Paulo"
PAGES = ("index.html", "seguranca.html")


def _empresa(html: str) -> str:
    start = html.index('<p class="rodape-empresa">')
    return html[start : html.index("</p>", start)]


def test_institutional_line_is_filled_and_escaped(tmp_path: Path) -> None:
    dest = tmp_path / "site"
    env = {"RAZAO_SOCIAL": FAKE_COMPANY, "CNPJ": FAKE_CNPJ, "REGIAO_ATUACAO": FAKE_REGION}
    result = _run(dest, **env)
    assert result.returncode == 0, result.stderr
    for name in PAGES:
        html = (dest / name).read_text(encoding="utf-8")
        line = _empresa(html)
        assert "Maré &amp; Filhos Tecnologia / &quot;Ficção&quot; &lt;Ltda&gt;" in line
        assert f'<span class="rodape-cnpj">CNPJ {FAKE_CNPJ}</span>' in line
        assert f"<span>{FAKE_REGION}</span>" in line
        assert "{{" not in html and "INSTITUCIONAL_" not in html
        assert "data-institucional" not in html
        assert '<p class="rodape-empresa" hidden>' not in html


def test_institutional_line_is_removed_without_variables(tmp_path: Path) -> None:
    dest = tmp_path / "site"
    assert _run(dest).returncode == 0
    for name in PAGES:
        html = (dest / name).read_text(encoding="utf-8")
        assert "rodape-empresa" not in html and "INSTITUCIONAL_" not in html, name
        assert "{{" not in html and "}}" not in html, name
        assert "Tecnologia de atendimento para imobiliárias" in html  # linha fixa continua


def test_partial_institutional_line_keeps_only_given_fields(tmp_path: Path) -> None:
    dest = tmp_path / "site"
    assert _run(dest, CNPJ="00000000000000", RAZAO_SOCIAL="").returncode == 0
    line = _empresa((dest / "index.html").read_text(encoding="utf-8"))
    # O separador " · " vem do CSS (span + span::before): sem span vazio, não sobra ponto solto.
    assert line == '<p class="rodape-empresa"><span class="rodape-cnpj">CNPJ 00000000000000</span>'


@pytest.mark.parametrize(
    ("var", "value"),
    [("CNPJ", "123"), ("CNPJ", "00.000.000/0000-0x"), ("RAZAO_SOCIAL", "linha\nquebrada"),
     ("REGIAO_ATUACAO", "{{CNPJ}}"), ("RAZAO_SOCIAL", "x" * 121)],
)  # fmt: skip
def test_rejects_invalid_institutional_values(tmp_path: Path, var: str, value: str) -> None:
    result = _run(tmp_path / "site", **{var: value})
    assert result.returncode == 2 and var in result.stderr
    assert not (tmp_path / "site").exists()


def test_leftover_brace_marker_fails_before_copying(tmp_path: Path) -> None:
    src = tmp_path / "origem"
    shutil.copytree(SITE, src)
    (src / "extra.html").write_text("<p>{{TELEFONE_FIXO}}</p>")
    dest = tmp_path / "site"
    result = _run(dest, LANDING_SRC=str(src), RAZAO_SOCIAL="Empresa Fictícia")
    assert result.returncode == 4 and "extra.html" in result.stderr
    assert not dest.exists()
