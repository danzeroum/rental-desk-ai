"""Fidelidade de celular do test-drive (D107), conferida num navegador de verdade.

Desenha a tela do visitante (modos Cliente e Apresentação) com os templates do produto e uma
conversa de exemplo cheia de armadilhas (XSS, links, negrito, itálico) e abre no Chromium do
Playwright emulando o iPhone 13 e o iPhone SE. Confere:

- a área da conversa ocupa pelo menos 80% da altura visível;
- o modo Cliente não tem sugestões nem botões além de Enviar e Recomeçar;
- só links https viram <a>, sempre com target=_blank e rel="noopener noreferrer", e nenhum
  <script>, <img> ou <svg> sai do texto;
- o `webchat.js` do site, com as mesmas armadilhas, só cria nós DOM com as mesmas regras.

Uso: `uv run python scripts/verificar_celular.py [--saida DIR]`. Precisa do Node com o
Playwright instalado (`require('playwright')`). Sai com código 1 se alguma conferência falhar.
Grava `celular.json` e as capturas de tela na pasta de saída.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.domain import test_drive as td  # noqa: E402
from app.web.common import templates  # noqa: E402
from app.web.routes_demo import whatsapp_text  # noqa: E402,F401 - registra o filtro
from app.workers.live_simulator import ChatMessage, SimulatorState  # noqa: E402
from app.workers.test_drive import TestDriveView, Visit  # noqa: E402

MIN_RATIO = 0.80
DEVICES = ("iPhone 13", "iPhone SE")
TRAPS = (
    "Oi! Quero uma casa para *6 pessoas* de _27/12_ a 02/01.",
    "Veja https://imobiliaria.com.br/casa?id=1&f=2. E também (https://outra.com.br/x)!",
    "javascript:alert(1) data:text/html,<script>alert(1)</script> http://inseguro.com.br",
    '<img src=x onerror=alert(1)> *"><svg onload=alert(1)>* "aspas" e \'simples\'',
    "<script>alert('x')</script>",
)


def _page(mode: td.Mode) -> str:
    texts = [*TRAPS, *(f"Mensagem {i} para encher a conversa." for i in range(8))]
    state = SimulatorState("Imobiliária Exemplo", None, {"phone": "+0"})
    state.messages = [ChatMessage(i % 2 == 0, t, "10:0" + str(i % 10)) for i, t in enumerate(texts)]
    visit = Visit(
        uuid.uuid4(), "Imobiliária Exemplo", uuid.uuid4(), mode, "+0", td.Quota(10, 200),
        False, datetime.now(UTC) + timedelta(hours=4),
    )  # fmt: skip
    view = TestDriveView(state, td.Quota(10, 200), handed_off=False, warning=None)
    context = {
        "visit": visit, "view": view, "error": None, "oob": False, "csrf": "x",
        "handoff_notice": td.HANDOFF_NOTICE, "suggestions": td.SUGGESTIONS,
    }  # fmt: skip
    return templates.env.get_template("demo/chat.html").render(context)


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__.splitlines()[0],
        allow_abbrev=False,
    )
    parser.add_argument("--saida", type=Path, default=None, help="pasta do relatório")
    args = parser.parse_args()
    if shutil.which("node") is None:
        print("ERRO: precisa do Node com o Playwright (require('playwright')).", file=sys.stderr)
        return 2
    out = args.saida or Path(tempfile.mkdtemp(prefix="celular-"))
    out.mkdir(parents=True, exist_ok=True)
    pages = {mode.value: _page(mode) for mode in td.Mode}
    spec = {
        "pages": pages, "devices": list(DEVICES), "min_ratio": MIN_RATIO,
        "static": str(ROOT / "app" / "web" / "static"), "out": str(out), "traps": list(TRAPS),
    }  # fmt: skip
    spec_file = out / "spec.json"
    spec_file.write_text(json.dumps(spec), encoding="utf-8")
    runner = ROOT / "scripts" / "verificar_celular.cjs"
    done = subprocess.run(["node", str(runner), str(spec_file)], check=False)  # noqa: S603,S607
    report: dict[str, Any] = json.loads((out / "celular.json").read_text(encoding="utf-8"))
    for line in report["linhas"]:
        print(line)
    print(f"relatório: {out / 'celular.json'}")
    return 0 if done.returncode == 0 and report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
