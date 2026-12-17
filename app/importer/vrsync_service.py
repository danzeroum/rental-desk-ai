"""Feed VRSync pela rota única da planilha (D118): conversão → `.xlsx` oficial em memória →
mesma leitura e validação do envio de arquivo. Sem banco; quem grava o rascunho é o chamador
(`save_draft`), como no envio de planilha."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import date

from app.adapters.link_checker import LinkChecker
from app.core.config import IMPORTER_MAX_FEED_BYTES_DEFAULT, IMPORTER_MAX_PROPERTIES_DEFAULT
from app.importer.analyze import analyze_workbook
from app.importer.model import ImportReport
from app.importer.service import prepare_import
from app.importer.vrsync import VRSyncConversion, VRSyncReport, convert_feed
from app.importer.workbook import build_workbook


@dataclass
class VRSyncImport:
    conversion: VRSyncConversion
    xlsx: bytes
    validation: ImportReport
    """Relatório do validador oficial sobre o `.xlsx` gerado (mais as exclusões como aviso)."""

    @property
    def report(self) -> VRSyncReport:
        return self.conversion.report

    @property
    def ok(self) -> bool:
        return self.validation.ok and self.report.reconciles


def _workbook(conversion: VRSyncConversion) -> bytes:
    xlsx = build_workbook(conversion.data)
    conversion.report.xlsx_sha256 = hashlib.sha256(xlsx).hexdigest()
    return xlsx


def _with_exclusions(conversion: VRSyncConversion, validation: ImportReport) -> ImportReport:
    validation.issues.extend(conversion.report.as_warnings())
    return validation


def check_feed(
    content: bytes,
    *,
    today: date,
    max_properties: int = IMPORTER_MAX_PROPERTIES_DEFAULT,
    max_bytes: int = IMPORTER_MAX_FEED_BYTES_DEFAULT,
) -> VRSyncImport:
    """Conversão + validador oficial, sem conferir links nem gravar nada (linha de comando)."""
    conversion = convert_feed(content, max_properties=max_properties, max_bytes=max_bytes)
    xlsx = _workbook(conversion)
    validation = analyze_workbook(xlsx, today=today, max_properties=max_properties)
    return VRSyncImport(conversion, xlsx, _with_exclusions(conversion, validation))


async def prepare_feed_import(
    content: bytes,
    *,
    today: date,
    link_checker: LinkChecker,
    max_properties: int = IMPORTER_MAX_PROPERTIES_DEFAULT,
    max_bytes: int = IMPORTER_MAX_FEED_BYTES_DEFAULT,
) -> VRSyncImport:
    """Como o envio de planilha no painel: `prepare_import` sobre o `.xlsx` gerado (validação
    e conferência dos links de fotos), pronto para `save_draft`."""
    conversion = convert_feed(content, max_properties=max_properties, max_bytes=max_bytes)
    xlsx = _workbook(conversion)
    validation = await prepare_import(
        xlsx, today=today, link_checker=link_checker, max_properties=max_properties
    )
    return VRSyncImport(conversion, xlsx, _with_exclusions(conversion, validation))
