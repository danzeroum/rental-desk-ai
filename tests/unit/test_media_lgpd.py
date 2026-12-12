"""D101: imagem no chat. Tipo pelos magic bytes, limite de 5 MB e nenhum metadado no arquivo
gravado (EXIF com GPS e câmera, XMP, ICC, texto do PNG)."""

from __future__ import annotations

import io
import uuid
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from PIL import Image, PngImagePlugin

from app.adapters.media_storage import LocalMediaStorage, MediaStorageError, storage_key
from app.domain import catalog, media
from app.domain.media import MediaRejectedError

GPS_IFD = 0x8825
MAKE, MODEL, ORIENTATION, DATETIME = 0x010F, 0x0110, 0x0112, 0x0132
TODAY = date(2026, 11, 21)


def _exif(**extra: int) -> Image.Exif:
    exif = Image.Exif()
    exif[MAKE] = "CameraEspia"
    exif[MODEL] = "Modelo X"
    exif[DATETIME] = "2026:12:01 10:00:00"
    for key, value in extra.items():
        exif[int(key.removeprefix("t"))] = value
    exif.get_ifd(GPS_IFD).update({1: "S", 2: (23.0, 33.0, 1.0), 3: "W", 4: (46.0, 37.0, 59.0)})
    return exif


def _photo(fmt: str = "JPEG", size: tuple[int, int] = (64, 32), **save: object) -> bytes:
    image = Image.new("RGB", size, (200, 30, 30))
    buffer = io.BytesIO()
    image.save(buffer, format=fmt, **save)
    return buffer.getvalue()


def _metadata(content: bytes) -> tuple[Image.Exif, dict[Any, object]]:
    with Image.open(io.BytesIO(content)) as image:
        image.load()
        return image.getexif(), dict(image.info)


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        (b"\xff\xd8\xff\xe0rest", "image/jpeg"),
        (b"\x89PNG\r\n\x1a\nrest", "image/png"),
        (b"RIFF\x00\x00\x00\x00WEBPVP8 ", "image/webp"),
        (b"GIF89a", None),
        (b"<html><script>alert(1)</script>", None),
        (b"%PDF-1.7", None),
        (b"RIFF\x00\x00\x00\x00WAVE", None),
        (b"", None),
    ],
)
def test_sniff_uses_magic_bytes_only(content: bytes, expected: str | None) -> None:
    assert media.sniff(content) == expected


@pytest.mark.parametrize(
    "fake",
    [
        b"<html><body><script>alert('x')</script></body></html>",
        b"#!/bin/sh\nrm -rf /\n",
        b"just some text pretending to be foto.jpg",
    ],
)
def test_fake_jpg_with_text_html_or_script_is_refused(fake: bytes) -> None:
    with pytest.raises(MediaRejectedError) as caught:
        media.sanitize(fake)
    assert (caught.value.status, caught.value.code) == (415, "MEDIA_UNSUPPORTED_TYPE")


def test_jpeg_magic_with_garbage_body_is_refused() -> None:
    with pytest.raises(MediaRejectedError) as caught:
        media.sanitize(b"\xff\xd8\xff\xe0" + b"<script>alert(1)</script>" * 20)
    assert caught.value.status == 415


def test_size_limit_is_exactly_5_mb() -> None:
    assert media.check_upload(b"\xff\xd8\xff" + b"\x00" * (media.MAX_BYTES - 3)) == "image/jpeg"
    with pytest.raises(MediaRejectedError) as caught:
        media.check_upload(b"\xff\xd8\xff" + b"\x00" * (media.MAX_BYTES - 2))
    assert (caught.value.status, caught.value.code) == (413, "MEDIA_TOO_LARGE")


def test_empty_file_is_a_validation_error() -> None:
    with pytest.raises(MediaRejectedError) as caught:
        media.sanitize(b"")
    assert caught.value.status == 422


def test_jpeg_loses_exif_gps_and_camera_but_keeps_orientation() -> None:
    exif = _exif(t274=6)  # 6 = girar 90°: a foto 64x32 deitada vira 32x64 em pé
    original = _photo("JPEG", exif=exif.tobytes(), icc_profile=b"perfil-icc-falso")
    before, _ = _metadata(original)
    assert before[MAKE] == "CameraEspia" and before.get_ifd(GPS_IFD)
    clean = media.sanitize(original)
    after, info = _metadata(clean.content)
    assert dict(after) == {} and not after.get_ifd(GPS_IFD)
    assert "exif" not in info and "icc_profile" not in info and "xmp" not in info
    assert (clean.width, clean.height) == (32, 64)
    assert b"CameraEspi" not in clean.content and b"Modelo X" not in clean.content
    assert clean.mime_type == "image/jpeg" and clean.extension == "jpg"
    assert clean.size_bytes == len(clean.content) and len(clean.sha256) == 64


def test_png_loses_text_chunks_and_exif() -> None:
    info = PngImagePlugin.PngInfo()
    info.add_text("Location", "Rua Secreta, 123")
    info.add_text("Author", "Dono do imóvel")
    original = _photo("PNG", pnginfo=info, exif=_exif().tobytes())
    clean = media.sanitize(original)
    after, meta = _metadata(clean.content)
    assert dict(after) == {}
    assert "Location" not in meta and "Author" not in meta and "exif" not in meta
    assert b"Rua Secreta" not in clean.content and clean.mime_type == "image/png"


def test_webp_loses_exif_and_xmp() -> None:
    original = _photo("WEBP", exif=_exif().tobytes(), xmp=b"<x:xmpmeta>GPS</x:xmpmeta>")
    assert b"xmpmeta" in original
    clean = media.sanitize(original)
    after, meta = _metadata(clean.content)
    assert dict(after) == {} and "xmp" not in meta and b"xmpmeta" not in clean.content
    assert clean.mime_type == "image/webp"


def test_transparent_png_keeps_alpha() -> None:
    image = Image.new("RGBA", (8, 8), (0, 0, 0, 0))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    clean = media.sanitize(buffer.getvalue())
    with Image.open(io.BytesIO(clean.content)) as reopened:
        pixel = reopened.getpixel((0, 0))
        assert reopened.mode == "RGBA" and isinstance(pixel, tuple) and pixel[3] == 0


def test_decompression_bomb_is_refused() -> None:
    bomb = _photo("PNG", size=(8000, 6000))  # 48 MP de uma cor só: arquivo pequeno
    assert len(bomb) < media.MAX_BYTES
    with pytest.raises(MediaRejectedError) as caught:
        media.sanitize(bomb)
    assert caught.value.status == 415


def test_caption_limit_and_retention_math() -> None:
    assert media.caption_problem(None) is None
    assert media.caption_problem("x" * media.MAX_CAPTION) is None
    assert media.caption_problem("x" * (media.MAX_CAPTION + 1))
    now = datetime(2026, 12, 12, 12, tzinfo=UTC)
    assert media.expires_at(now, 90) == now + timedelta(days=90)
    assert media.PURGED_NOTICE == "Imagem removida pela política de retenção"


# --- Armazenamento local ---------------------------------------------------------------------


async def test_local_storage_segregates_by_tenant_and_round_trips(tmp_path: Path) -> None:
    store = LocalMediaStorage(tmp_path)
    tenant_a, tenant_b, media_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    key = storage_key(tenant_a, media_id, "jpg")
    assert key == f"{tenant_a}/{media_id}.jpg"
    await store.save(tenant_a, key, b"conteudo")
    assert await store.load(tenant_a, key) == b"conteudo"
    assert (tmp_path / str(tenant_a) / f"{media_id}.jpg").stat().st_mode & 0o077 == 0
    with pytest.raises(MediaStorageError):
        await store.load(tenant_b, key)  # chave de outra imobiliária
    assert await store.delete(tenant_a, key) is True
    assert await store.delete(tenant_a, key) is False
    with pytest.raises(MediaStorageError):
        await store.load(tenant_a, key)


@pytest.mark.parametrize(
    "key",
    ["../../etc/passwd", "/etc/passwd", "{t}/../x.jpg", "{t}/sub/x.jpg", "{t}/x.exe", "{t}/.jpg"],
)
async def test_local_storage_refuses_path_traversal(tmp_path: Path, key: str) -> None:
    tenant = uuid.uuid4()
    store = LocalMediaStorage(tmp_path)
    with pytest.raises(MediaStorageError):
        await store.save(tenant, key.format(t=tenant), b"x")


# --- Endereço do imóvel na planilha (D101) ------------------------------------------------------


def _drop_columns(content: bytes, *names: str) -> bytes:
    """Planilha de antes do D101: a aba de imóveis sem as colunas novas."""
    from openpyxl import load_workbook  # noqa: PLC0415 - só nestes testes

    wb = load_workbook(io.BytesIO(content))
    ws = wb["Imoveis"]
    found = [cell.column for cell in ws[1] if str(cell.value or "").lower() in names]
    for index in sorted((int(i or 0) for i in found), reverse=True):
        ws.delete_cols(index)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _analyze(content: bytes) -> Any:
    from app.importer.analyze import analyze_workbook  # noqa: PLC0415

    return analyze_workbook(content, today=TODAY)


def test_old_spreadsheet_without_address_imports_with_the_same_hash() -> None:
    from app.importer.sample import build_sample  # noqa: PLC0415
    from app.importer.workbook import build_workbook  # noqa: PLC0415

    sample = build_sample(2026)
    old = _analyze(_drop_columns(build_workbook(sample), "endereco", "cep"))
    assert old.ok, [i.describe() for i in old.errors]
    assert all(p.address is None and p.postal_code is None for p in old.data.properties)
    assert old.data.catalog_hash() == sample.catalog_hash()  # nada a reaprovar (RF27)
    assert all("address" not in p for p in old.data.canonical()["properties"])


def test_address_and_cep_are_read_normalized_and_change_the_hash() -> None:
    from dataclasses import replace  # noqa: PLC0415

    from app.importer.sample import build_sample  # noqa: PLC0415
    from app.importer.workbook import build_workbook  # noqa: PLC0415

    sample = build_sample(2026)
    first = replace(sample.properties[0], address="Rua das Flores, 123", postal_code="11680-000")
    with_address = replace(sample, properties=[first, *sample.properties[1:]])
    report = _analyze(build_workbook(with_address))
    assert report.ok, [i.describe() for i in report.errors]
    read = next(p for p in report.data.properties if p.code == first.code)
    assert read.address == "Rua das Flores, 123" and read.postal_code == "11680-000"
    assert report.data.catalog_hash() != sample.catalog_hash()
    assert catalog.maps_query(read) == f"Rua das Flores, 123, {read.neighborhood}, 11680-000"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("11680000", "11680-000"), ("11680-000", "11680-000"), (" 11.680-000 ", "11680-000")],
)
def test_postal_code_normalizes(raw: str, expected: str) -> None:
    assert catalog.postal_code(raw) == expected


@pytest.mark.parametrize("raw", ["1168000", "116800001", "CEP 11680", "abcde-fgh"])
def test_invalid_postal_code_is_an_error_on_the_cep_column(raw: str) -> None:
    from tests.unit.importer.test_validate import house, run  # noqa: PLC0415

    report = run(imoveis=[house(cep=raw)])
    assert not report.ok
    assert any(i.column == "cep" for i in report.errors), [i.describe() for i in report.errors]


def test_maps_query_falls_back_without_address() -> None:
    from dataclasses import replace  # noqa: PLC0415

    from app.importer.sample import build_sample  # noqa: PLC0415

    prop = replace(build_sample(2026).properties[0], address=None, postal_code=None)
    assert catalog.maps_query(prop) == f"{prop.title}, {prop.neighborhood}"
