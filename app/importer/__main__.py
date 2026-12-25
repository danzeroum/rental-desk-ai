"""Linha de comando da planilha.

python -m app.importer template --out planilha-modelo.xlsx
python -m app.importer sample --season 2026 --out exemplo-demo-riviera.xlsx
python -m app.importer check arquivo.xlsx [--links]
python -m app.importer vrsync-convert feed.xml|https://... --out imoveis.xlsx [--report rel.json]
python -m app.importer check-vrsync feed.xml|https://...   (só confere, não grava nada)
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import datetime
from pathlib import Path

from pydantic import ValidationError

from app.adapters.feed_fetch import FeedFetchError, HttpFeedFetcher
from app.adapters.link_checker import FakeLinkChecker, HttpLinkChecker, LinkChecker
from app.core.config import (
    IMPORTER_MAX_FEED_BYTES_CEILING,
    IMPORTER_MAX_FEED_BYTES_FLOOR,
    IMPORTER_MAX_PROPERTIES_CEILING,
    IMPORTER_MAX_PROPERTIES_FLOOR,
    TIMEZONE,
    ImporterSettings,
)
from app.importer.model import ImportReport
from app.importer.sample import build_sample
from app.importer.service import prepare_import
from app.importer.vrsync import VRSyncError
from app.importer.vrsync_service import VRSyncImport, check_feed
from app.importer.workbook import build_workbook


def _today() -> datetime:
    return datetime.now(TIMEZONE)


def _print_report(report: ImportReport) -> None:
    for issue in report.errors:
        print(f"ERRO   {issue.describe()}")
    for issue in report.warnings:
        print(f"AVISO  {issue.describe()}")
    data = report.data
    print(
        f"\n{len(data.properties)} casas, {len(data.rates)} tarifas, {len(data.blocks)} bloqueios, "
        f"{len(data.rules)} regras · {len(report.errors)} erros, {len(report.warnings)} avisos"
    )
    if report.ok:
        print(f"Planilha válida. Hash: {data.content_hash()}")


def _settings() -> ImporterSettings | None:
    try:
        return ImporterSettings()
    except ValidationError:
        print(
            f"IMPORTER_MAX_PROPERTIES ou IMPORTER_MAX_FEED_BYTES inválido: use de "
            f"{IMPORTER_MAX_PROPERTIES_FLOOR} a {IMPORTER_MAX_PROPERTIES_CEILING} imóveis e de "
            f"{IMPORTER_MAX_FEED_BYTES_FLOOR} a {IMPORTER_MAX_FEED_BYTES_CEILING} bytes.",
            file=sys.stderr,
        )
        return None


def _read_feed(source: str, max_bytes: int) -> bytes:
    """Arquivo local (tamanho conferido antes de ler) ou link (com as travas anti-SSRF)."""
    if source.lower().startswith(("http://", "https://")):
        return asyncio.run(HttpFeedFetcher(max_bytes=max_bytes).fetch(source))
    path = Path(source)
    if not path.is_file():
        raise VRSyncError(f"arquivo não encontrado: {path.name}")
    if path.stat().st_size > max_bytes:
        raise VRSyncError(f"o feed passa de {max_bytes // (1024 * 1024)} MB")
    return path.read_bytes()


def _print_feed(result: VRSyncImport) -> None:
    for issue in result.validation.errors:
        print(f"ERRO   {issue.describe()}")
    report = result.report
    for line in report.summary_lines():
        print(line)
    for line in report.avisos:
        print(f"AVISO  {line}")
    print(f"SHA-256 do XML:  {report.source_sha256}")
    print(f"SHA-256 do xlsx: {report.xlsx_sha256} (muda a cada geração: data do arquivo)")
    print(f"Hash do catálogo: {report.catalog_hash} (estável para o mesmo conteúdo)")
    print(f"Validador oficial: {len(result.validation.errors)} erros")


def _run_feed(args: argparse.Namespace, settings: ImporterSettings) -> int:
    try:
        content = _read_feed(args.source, settings.importer_max_feed_bytes)
        result = check_feed(
            content,
            today=_today().date(),
            max_properties=settings.importer_max_properties,
            max_bytes=settings.importer_max_feed_bytes,
        )
    except (VRSyncError, FeedFetchError) as exc:
        print(f"ERRO   {exc}", file=sys.stderr)
        return 1
    _print_feed(result)
    if getattr(args, "report", None):
        args.report.write_text(
            json.dumps(result.report.to_json(), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    if not result.ok:
        print("Nada gravado: corrija o feed e rode de novo.", file=sys.stderr)
        return 1
    if getattr(args, "out", None):
        args.out.write_bytes(result.xlsx)
        print(f"Planilha gravada em {args.out} (envie pelo painel; entra como rascunho)")
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.importer",
        allow_abbrev=False,
    )
    commands = parser.add_subparsers(dest="command", required=True)
    template = commands.add_parser(
        "template",
        help="gera a planilha modelo vazia",
        allow_abbrev=False,
    )
    template.add_argument("--out", type=Path, default=Path("planilha-modelo.xlsx"))
    sample = commands.add_parser(
        "sample",
        help="gera a planilha de exemplo (Demo Riviera)",
        allow_abbrev=False,
    )
    sample.add_argument("--season", type=int, default=_today().year)
    sample.add_argument("--out", type=Path, default=Path("exemplo-demo-riviera.xlsx"))
    check = commands.add_parser(
        "check",
        help="confere uma planilha preenchida",
        allow_abbrev=False,
    )
    check.add_argument("file", type=Path)
    check.add_argument("--links", action="store_true", help="confere os links de fotos (HTTP)")
    convert = commands.add_parser(
        "vrsync-convert",
        help="feed XML VRSync → planilha oficial",
        allow_abbrev=False,
    )
    convert.add_argument("source", help="arquivo .xml ou link https://")
    convert.add_argument("--out", type=Path, required=True)
    convert.add_argument("--report", type=Path, help="relatório de reconciliação em JSON")
    dry = commands.add_parser(
        "check-vrsync",
        help="confere um feed XML VRSync sem gravar",
        allow_abbrev=False,
    )
    dry.add_argument("source", help="arquivo .xml ou link https://")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "template":
        args.out.write_bytes(build_workbook())
        print(f"Planilha modelo gravada em {args.out}")
        return 0
    if args.command == "sample":
        args.out.write_bytes(build_workbook(build_sample(args.season)))
        print(f"Planilha de exemplo gravada em {args.out}")
        return 0
    settings = _settings()
    if settings is None:
        return 2
    if args.command in {"vrsync-convert", "check-vrsync"}:
        return _run_feed(args, settings)
    checker: LinkChecker = HttpLinkChecker() if args.links else FakeLinkChecker()
    report = asyncio.run(
        prepare_import(
            args.file.read_bytes(),
            today=_today().date(),
            link_checker=checker,
            max_properties=settings.importer_max_properties,
        )
    )
    _print_report(report)
    return 0 if report.ok else 1


if __name__ == "__main__":
    sys.exit(main())
