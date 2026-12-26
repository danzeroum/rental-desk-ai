"""Relogio de conformidade (Alerta 4): checa vencimentos da evidência PSE e da triagem.

Roda como camada de verificacao do repositorio:

- `docs/pse/evidence-bundle.json` -> bloco `producer.authorization.expires`;
- `docs/pse/triagem.yaml`         -> prazos dos aceites (`prazo_revisao`, `revisar_ate`).

Zero dependencias externas (so stdlib), zero `float`, zero PII: os itens publicados carregam
origem/campo/data em formato interno do repositorio e dias restantes inteiros. Um item entra
em alerta quando restam `<= ALERTA_JANELA_DIAS` (inclusive itens vencidos, com dias negativos).

Uso:
    python scripts/compliance_clock.py --repo-root . --out resultado.json [--create-issues]

Com `--create-issues` (ambiente GitHub Actions, com `gh` autenticado e permissao `issues: write`)
cada item critico vira/atualiza UMA issue por semana ISO (deduplicacao por titulo exato + label).
Sem a flag, e puramente leitura — seguro para rodar na maquina local e em testes.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import re
import subprocess
from contextlib import suppress
from datetime import date
from typing import Any

ALERTA_JANELA_DIAS = 7
LABEL_ISSUE = "compliance-clock"
DATA_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
CHAVES_JSON = ("expires", "prazo_revisao", "review_due_at")
CHAVES_YAML = ("prazo_revisao", "revisar_ate")


def extrair_datas_json(objeto: object, caminho: str) -> list[tuple[str, str]]:
    """Percorre um JSON ate folhas e devolve (caminho, data) para chaves de interesse."""
    achados: list[tuple[str, str]] = []
    if isinstance(objeto, dict):
        for chave, valor in objeto.items():
            novo_caminho = f"{caminho}/{chave}"
            if chave in CHAVES_JSON and isinstance(valor, str) and DATA_RE.fullmatch(valor):
                achados.append((novo_caminho, valor))
            achados.extend(extrair_datas_json(valor, novo_caminho))
    elif isinstance(objeto, list):
        for indice, item in enumerate(objeto):
            achados.extend(extrair_datas_json(item, f"{caminho}[{indice}]"))
    return achados


def escanear_triagem(texto: str) -> list[tuple[str, str]]:
    """Lê linhas `prazo_revisao: ...` / `revisar_ate: ...` amarradas ao `check` mais proximo.

    Sem parser YAML completo (so stdlib): a estrutura versionada usa blocos `- check: X`
    seguidos do respectivo prazo; se nenhum check tiver sido visto, usa o identificador
    geral do item (`item:`) como contexto.
    """
    achados: list[tuple[str, str]] = []
    atual_check: str | None = None
    atual_item: str | None = None
    for linha in texto.splitlines():
        limpa = linha.strip()
        if limpa.startswith("#"):
            continue
        if limpa.startswith("- check:"):
            atual_check = limpa[len("- check:") :].strip().strip("'\"")
            atual_item = None
        elif limpa.startswith("- item:"):
            atual_item = limpa[len("- item:") :].strip().strip("'\"")
        for chave in CHAVES_YAML:
            prefixo = f"{chave}:"
            if limpa.startswith(prefixo):
                valor = limpa[len(prefixo) :].strip().strip("'\"").split()[0]
                if DATA_RE.fullmatch(valor):
                    marcador = atual_check or atual_item or "(sem identificador)"
                    achados.append((f"{marcador}/{chave}", valor))
    return achados


def montar_resultado(hoje: date, itens: list[dict[str, Any]]) -> dict[str, Any]:
    """Monta o resumo Zero-PII/zero-float: contagens inteiras e itens ordenados por urgencia."""
    criticos = [i for i in itens if bool(i.get("alerta"))]
    criticos.sort(key=lambda i: (int(i["dias_restantes"]), str(i["origem"])))
    itens_ord = sorted(itens, key=lambda i: (int(i["dias_restantes"]), str(i["origem"])))
    return {
        "hoje": hoje.isoformat(),
        "itens": len(itens_ord),
        "criticos": len(criticos),
        "resultado": itens_ord,
    }


def linha_resumo(resultado: dict[str, Any]) -> str:
    """Linha humana (stdout): cada item com seu estado e dias restantes inteiros."""
    linhas: list[str] = []
    for item in resultado["resultado"]:
        tag = "ALERTA" if item["alerta"] else "ok     "
        linhas.append(f"{tag} {item['data']} dias={item['dias_restantes']} {item['campo']}")
    criticos = resultado["criticos"]
    limite = ALERTA_JANELA_DIAS
    if criticos == 0:
        linhas.append(f"CONCLUSAO: nada vencendo em <= {limite} dias.")
    else:
        linhas.append(f"CONCLUSAO: ha {criticos} item(ns) vencendo em <= {limite} dias.")
    return "\n".join(linhas)


def titulo_issue(origem: str, campo: str, data_limite: str, hoje: date) -> str:
    """Titulo deterministico por item+semana ISO: a chave de deduplicacao 1x/semana/item."""
    semana = hoje.strftime("%G-W%V")
    return f"[{LABEL_ISSUE}] {origem} :: {campo} vence em {data_limite} ({semana})"


def corpo_issue(item: dict[str, Any]) -> str:
    """Corpo da issue sem segredos nem PII: origem, campo, data e dias restantes."""
    return (
        "Item de conformidade próximo do vencimento.\n\n"
        f"- Origem: `{item['origem']}`\n"
        f"- Campo: `{item['campo']}`\n"
        f"- Data limite: {item['data']}\n"
        f"- Dias restantes: {item['dias_restantes']}\n\n"
        "Atualizado pelo relógio de conformidade (scripts/compliance_clock.py).\n"
    )


def _run_gh(cmd: list[str], *, check: bool, timeout: int) -> str:
    """Invoca o CLI gh do proprio runner (argumentos constantes do repositorio)."""
    proc = subprocess.run(  # noqa: S603 -- CLI do runner local; argumento constante
        cmd, capture_output=True, text=True, check=check, timeout=timeout
    )
    return proc.stdout


def garantir_label() -> None:
    """Cria o label uma vez; falha silenciosa (fail-open)."""
    with suppress(subprocess.SubprocessError, OSError):
        _run_gh(
            [
                "gh",
                "label",
                "create",
                LABEL_ISSUE,
                "--description",
                "Relogio de conformidade (vencimentos PSE/triagem)",
                "--color",
                "e99695",
            ],
            check=False,
            timeout=30,
        )


def publicar_issues(resultados: list[dict[str, Any]], hoje: date) -> None:
    """Abre/atualiza UMA issue por item critico desta semana ISO (dedupe por titulo exato)."""
    existentes = _run_gh(
        ["gh", "issue", "list", "--state", "open", "--label", LABEL_ISSUE, "--json", "title"],
        check=True,
        timeout=60,
    )
    titulos_abertos = set(json.loads(existentes))
    for item in resultados:
        titulo = titulo_issue(str(item["origem"]), str(item["campo"]), str(item["data"]), hoje)
        if titulo in titulos_abertos:
            continue
        _run_gh(
            [
                "gh",
                "issue",
                "create",
                "--title",
                titulo,
                "--body",
                corpo_issue(item),
                "--label",
                LABEL_ISSUE,
            ],
            check=False,
            timeout=60,
        )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Relogio de conformidade (Alerta 4).")
    ap.add_argument("--repo-root", required=True, help="Raiz do repositorio.")
    ap.add_argument("--out", required=True, help="Caminho do resultado JSON.")
    ap.add_argument(
        "--create-issues",
        action="store_true",
        help="Abrir/atualizar issues via gh (exige GH_TOKEN com issues: write).",
    )
    args = ap.parse_args(argv)

    raiz = pathlib.Path(args.repo_root)
    if not raiz.is_dir():
        ap.error("--repo-root precisa ser um diretório existente")
    hoje = date.today()  # noqa: DTZ011 -- dia civil do runner (cron semanal)

    itens: list[dict[str, Any]] = []
    bundle = raiz / "docs/pse/evidence-bundle.json"
    if bundle.exists():
        dados = json.loads(bundle.read_text(encoding="utf-8"))
        for caminho, valor in extrair_datas_json(dados, "docs/pse/evidence-bundle.json"):
            itens.append(_item(bundle.as_posix(), caminho, valor, hoje))
    else:
        print("AVISO: docs/pse/evidence-bundle.json ausente — ignorado.")

    triagem = raiz / "docs/pse/triagem.yaml"
    if triagem.exists():
        for caminho, valor in escanear_triagem(triagem.read_text(encoding="utf-8")):
            itens.append(_item(triagem.as_posix(), caminho, valor, hoje))
    else:
        print("AVISO: docs/pse/triagem.yaml ausente — ignorado.")

    resultado = montar_resultado(hoje, itens)
    pathlib.Path(args.out).write_text(
        json.dumps(resultado, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(linha_resumo(resultado))

    if args.create_issues and resultado["criticos"]:
        try:
            garantir_label()
            publicar_issues(resultado["resultado"], hoje)
        except (subprocess.SubprocessError, OSError, ValueError) as exc:
            print(f"AVISO: falha ao publicar issues ({type(exc).__name__}) — segue fail-open.")

    if resultado["criticos"]:
        print("SUGESTAO: renovar a evidência antes do vencimento (docs/pse/).\n")
    return 0


def _item(origem: str, campo: str, valor: str, hoje: date) -> dict[str, Any]:
    d = date.fromisoformat(valor)
    dias = (d - hoje).days
    return {
        "origem": origem,
        "campo": campo,
        "data": valor,
        "dias_restantes": dias,
        "alerta": dias <= ALERTA_JANELA_DIAS,
    }


if __name__ == "__main__":
    raise SystemExit(main())
