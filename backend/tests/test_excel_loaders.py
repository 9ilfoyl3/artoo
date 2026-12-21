"""Excel 表格解析、兼容性与边界测试。"""

from __future__ import annotations

import base64
import io
import random
import re
import struct
import subprocess
import sys
import zipfile
import zlib
from pathlib import Path
from types import SimpleNamespace

import pytest
from openpyxl import Workbook

from app.config import get_settings
from app.pipeline.chunker import enforce_size_limits
from app.pipeline.chunker_router import ChunkerRouter
from app.pipeline.loader import SUPPORTED_TYPES, get_loader
from app.pipeline.loaders import excel_loader, spreadsheet_preflight
from app.pipeline.loaders.csv_loader import CsvLoader
from app.pipeline.loaders.spreadsheet_preflight import (
    SpreadsheetLimitError,
    convert_with_libreoffice,
    detect_spreadsheet_format,
    validate_xlsx_archive,
)
from app.pipeline.loaders.xls_loader import XlsLoader
from app.pipeline.loaders.xlsx_loader import XlsxLoader
from app.pipeline.pipeline import build_structured_pre_chunks

_XLS_MAGIC_FOR_TEST = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"

# xlwt 生成的 BIFF8 .xls：标题合并、百分比、纵向合并值及多行数据。
_SAMPLE_XLS = zlib.decompress(
    base64.b64decode(
        "eNrtWF1IVEEU/ub+ubvouruppIGJkJlpEb30ordC82nNrOiHojQXLUNlqYd+KNN8iqKIwMIXwX4f7OehHyrJtx4C"
        "o4QgCDTxqaeooEC9nTl7r626gQslJfdc5pw5Z+Z898ycmbmz+3owONxzP2cEM6gMKiYtL4w4m6DidZQAqN2yZNWR"
        "HiqWS/8VeT2USEPH07RXKTKHMt8jUHBPGyAOfKSyB62oammO5M0jbeQYaoWMoZS4QDdZ/MjmqELMDzBfxPwu93zG"
        "fD1bzjMvpb7DYjcGzaqidfYq3qnkc5sfEvcR+7xnyxpk4qVcxacvilhfHRuiB2sPL5SGXC0VvaBMV0aaI1Gpp+M6"
        "fMAuopJwuKS8fBgZtAp68c3KA7462/1FnmufX7sA2b9Pt6f8xu6hFCayeym5M+2XFQ1og7Wfd1UnUrFXky2KwJVV"
        "28dRwWe8LNSe0tjVReJm1cA2Eq2RwUskhprObSYxFlnaQGL1tsKjJIyaEydJ/GjvbhAQtxp9EoQPl8C0wyWNN10q"
        "8Xqkcz3IWy9Agxi//flNuK7a3MeWNv6gxD47y2TQsHBGepCzn1sYlJY2UMQeK5m3M+oSrucwz6A+JAuqM+3Kpg7u"
        "c5ZbC+g9a5nemsvj6oVU7/y05XFu56i5gup9lSPHM/remT3Ip+mpJ3/5dKBYFItrVyU9MR0p7CPqA/PsWceVRwnY"
        "sVv2tzUdE3IfEgWZ98PPYw/aj8Y+SgIfhX3kLMU0Z0ZjmkKaOqWpjORoGmm6HY2eAFlnZJm151hMmrC1EM20HEnf"
        "kETUFQ+1aRyDRDJmIPXT3Bn2uCSOwTg+xtnKOA+mcAzGiUWkJohIZRyZ91OK1CSSnCeVVoRKIwohN+tQ+MuFUTPW"
        "rhL6DUKX2GpcjFoCbI2xPXaU2qwo70xFqdlRjnGW9WmXJA1lSggPZQLoQ/SLfHDJJZdccskll1z6J0jwPR98sdLs"
        "y7RhX63l/zoTVCbdv0kWLNWghZ4j9BuxAs0koziW1PrJgi4cLDFHH+f/Qkk76O1RNKGO42hKev3SBVzEj2fOjoE/"
        "t4WSff9kMnH+5ff/BKWN/HA="
    )
)


def _write_xls(tmp_path, name: str = "legacy.xls") -> str:
    path = tmp_path / name
    path.write_bytes(_SAMPLE_XLS)
    return str(path)


def _write_xlsx(
    tmp_path,
    rows: list[list[object]],
    *,
    name: str = "sample.xlsx",
    title: str = "订单",
) -> str:
    path = tmp_path / name
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = title
    for row in rows:
        sheet.append(row)
    workbook.save(path)
    return str(path)


def _settings(**updates):
    return get_settings().model_copy(update=updates)


def _mutate_xlsx(path: str, mutate) -> None:
    source = Path(path)
    with zipfile.ZipFile(source) as archive:
        files = {name: archive.read(name) for name in archive.namelist()}
    mutate(files)
    with zipfile.ZipFile(source, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content)


def test_xls_is_supported_and_routed_to_table_chunker():
    assert "xls" in SUPPORTED_TYPES
    assert "et" not in SUPPORTED_TYPES
    assert isinstance(get_loader("xls"), XlsLoader)
    assert isinstance(get_loader(".XLS"), XlsLoader)
    assert ChunkerRouter.select("xls", "") == "table"


def test_xls_loader_reads_real_workbook_with_merges_and_percentages(tmp_path):
    result = get_loader("xls").load(_write_xls(tmp_path))

    assert result.metadata["filename"] == "legacy.xls"
    assert result.metadata["file_type"] == "xls"
    assert result.metadata["detected_file_type"] == "xls"
    assert result.metadata["sheet_count"] == 1
    assert result.metadata["row_count"] == 4
    assert result.metadata["preamble_row_count"] == 1
    assert result.metadata["header_modes"] == {"销售": "first_row"}
    assert result.metadata["merged_cells_expanded"] == 5
    assert "| 苹果 | 3 | 61.12% |" in result.content
    assert "| 苹果 | 3 | 61.12% | 2026-12-21 | True |" in result.content
    assert result.content.count("| 分类 |") == 2
    assert len(result.pre_chunked_groups) == 2
    assert all(group.child_texts for group in result.pre_chunked_groups)


def test_xlsx_loader_emits_parent_child_groups_and_row_metadata(tmp_path):
    path = _write_xlsx(tmp_path, [["产品", "数量"], ["苹果", 3], ["梨", 2]])

    result = XlsxLoader().load(path)
    chunk_result, metadata_extras = build_structured_pre_chunks(
        result.pre_chunked_groups or []
    )

    assert isinstance(get_loader("xlsx"), XlsxLoader)
    assert result.metadata["row_count"] == 2
    assert len(chunk_result.parent_chunks) == 1
    assert len(chunk_result.child_chunks) == 2
    assert chunk_result.parent_child_map == {0: [0, 1]}
    assert metadata_extras[0]["spreadsheet"]["sheet"] == "订单"
    assert metadata_extras[0]["spreadsheet"]["row_start"] == 2
    assert metadata_extras[1]["spreadsheet"]["row_start"] == 3
    assert chunk_result.child_chunks[0].endswith("| 苹果 | 3 |")


def test_size_guard_keeps_spreadsheet_metadata_aligned_after_splits(tmp_path):
    path = _write_xlsx(
        tmp_path,
        [["名称", "说明"], ["项目", "很长的说明" * 20]],
    )
    result = XlsxLoader().load(path)
    chunk_result, _ = build_structured_pre_chunks(result.pre_chunked_groups or [])

    bounded = enforce_size_limits(
        chunk_result,
        parent_size=40,
        child_size=30,
        overlap=5,
    )

    assert len(bounded.child_metadata) == len(bounded.child_chunks)
    assert bounded.child_metadata
    assert all(
        metadata["spreadsheet"]["sheet"] == "订单"
        for metadata in bounded.child_metadata
    )


def test_auto_header_mode_keeps_headerless_first_row_as_data(tmp_path):
    path = _write_xlsx(tmp_path, [[1, 2], [3, 4]], title="无表头")

    result = XlsxLoader().load(path)

    assert result.metadata["header_modes"] == {"无表头": "none"}
    assert result.metadata["row_count"] == 2
    assert "| 1 | 2 |" in result.content
    assert "| 3 | 4 |" in result.content


def test_auto_header_mode_preserves_title_preamble(tmp_path):
    path = tmp_path / "titles.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "人员"
    sheet["A1"] = "年度人员清单"
    sheet.merge_cells("A1:C1")
    sheet.append([])
    sheet.append(["姓名", "年龄", None])
    sheet.append(["Alice", 30, "深圳"])
    workbook.save(path)

    result = XlsxLoader().load(str(path))

    assert result.metadata["preamble_row_count"] == 1
    assert "| 姓名 | 年龄 | C |" in result.content
    assert "| Alice | 30 | 深圳 |" in result.content


def test_first_row_header_mode_sanitizes_duplicate_and_empty_labels(
    tmp_path, monkeypatch
):
    path = _write_xlsx(
        tmp_path,
        [["姓名", "姓名", None], ["Alice", "Alias", "深圳"]],
        title="人员",
    )
    monkeypatch.setattr(
        excel_loader,
        "get_settings",
        lambda: _settings(excel_header_mode="first_row"),
    )

    result = XlsxLoader().load(path)

    assert "| 姓名 | 姓名_2 | C |" in result.content
    assert "| Alice | Alias | 深圳 |" in result.content


def test_percentage_display_and_missing_formula_cache_are_reported(tmp_path):
    path = tmp_path / "formula.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["产品", "比例", "结果"])
    sheet.append(["苹果", 0.6112, "=B2*100"])
    sheet["B2"].number_format = "0.00%"
    workbook.save(path)

    result = XlsxLoader().load(str(path))

    assert "| 苹果 | 61.12% |  |" in result.content
    assert result.metadata["formula_without_cache_count"] == 1


def test_xlsx_packaging_repairs_are_applied_before_openpyxl(tmp_path):
    path = _write_xlsx(tmp_path, [["产品", "数量"], ["苹果", 3]])

    def mutate(files: dict[str, bytes]) -> None:
        content_types = files["[Content_Types].xml"].decode()
        content_types = content_types.replace(
            "</Types>",
            '<Override PartName="/xl/sharedStrings.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.'
            'spreadsheetml.sharedStrings+xml"/></Types>',
        )
        files["[Content_Types].xml"] = content_types.encode()

        rels = files["xl/_rels/workbook.xml.rels"].decode()
        rels = rels.replace(
            "</Relationships>",
            '<Relationship Id="rId999" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/'
            'relationships/sharedStrings" Target="sharedStrings.xml"/>'
            "</Relationships>",
        )
        files["xl/_rels/workbook.xml.rels"] = rels.encode()

        sheet = files["xl/worksheets/sheet1.xml"].decode()
        sheet = sheet.replace(
            "</worksheet>",
            '<dataValidations count="1"><dataValidation type="list" sqref="C:C">'
            '<formula1>"a,b"</formula1></dataValidation></dataValidations>'
            "</worksheet>",
        )
        files["xl/worksheets/sheet1.xml"] = sheet.encode()

        styles = files["xl/styles.xml"].decode()
        styles = re.sub(
            r"<fill>.*?</fill>", "<fill/>", styles, count=1, flags=re.DOTALL
        )
        files["xl/styles.xml"] = styles.encode()

    _mutate_xlsx(path, mutate)

    result = XlsxLoader().load(path)

    assert {
        "phantom_shared_strings_reference",
        "unreadable_range",
        "malformed_style_fill",
    }.issubset(set(result.metadata["xlsx_repairs"]))
    assert "苹果" in result.content


def test_xlsx_shared_strings_part_with_wrong_path_is_renamed(tmp_path):
    path = _write_xlsx(tmp_path, [["产品", "数量"], ["苹果", 3]])

    def mutate(files: dict[str, bytes]) -> None:
        files["xl/SharedStrings.XML"] = (
            b'<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            b'count="0" uniqueCount="0"/>'
        )
        content_types = files["[Content_Types].xml"].decode().replace(
            "</Types>",
            '<Override PartName="/xl/sharedStrings.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.'
            'spreadsheetml.sharedStrings+xml"/></Types>',
        )
        files["[Content_Types].xml"] = content_types.encode()
        rels = files["xl/_rels/workbook.xml.rels"].decode().replace(
            "</Relationships>",
            '<Relationship Id="rId999" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/'
            'relationships/sharedStrings" Target="sharedStrings.xml"/>'
            "</Relationships>",
        )
        files["xl/_rels/workbook.xml.rels"] = rels.encode()

    _mutate_xlsx(path, mutate)

    result = XlsxLoader().load(path)

    assert "shared_strings_path" in result.metadata["xlsx_repairs"]
    assert "苹果" in result.content


def test_content_format_overrides_extension(tmp_path):
    xlsx_as_xls = _write_xlsx(tmp_path, [["名称", "数量"], ["A", 1]], name="fake.xls")
    xls_as_xlsx = _write_xls(tmp_path, name="fake.xlsx")

    xlsx_result = XlsLoader().load(xlsx_as_xls)
    xls_result = XlsxLoader().load(xls_as_xlsx)

    assert xlsx_result.metadata["detected_file_type"] == "xlsx"
    assert xlsx_result.metadata["format_mismatch"] is True
    assert xls_result.metadata["detected_file_type"] == "xls"
    assert xls_result.metadata["format_mismatch"] is True
    assert "A" in xlsx_result.content
    assert "苹果" in xls_result.content


def test_ole_magic_wins_over_embedded_zip_signature(tmp_path):
    embedded = io.BytesIO()
    with zipfile.ZipFile(embedded, "w") as archive:
        archive.writestr("theme/theme1.xml", "<theme/>")
    path = tmp_path / "wps-with-embedded-zip.xls"
    path.write_bytes(_XLS_MAGIC_FOR_TEST + b"\0" * 512 + embedded.getvalue())

    assert detect_spreadsheet_format(str(path)) == "xls"


def test_xlsx_loads_when_xlrd_is_unavailable(tmp_path, monkeypatch):
    path = _write_xlsx(tmp_path, [["名称", "数量"], ["A", 1]])
    monkeypatch.setitem(sys.modules, "xlrd", None)

    result = XlsxLoader().load(path)

    assert result.metadata["detected_file_type"] == "xlsx"
    assert "A" in result.content


def test_xls_missing_xlrd_has_clear_error_without_fallback(
    tmp_path, monkeypatch
):
    path = _write_xls(tmp_path)
    monkeypatch.setitem(sys.modules, "xlrd", None)
    monkeypatch.setattr(
        excel_loader,
        "get_settings",
        lambda: _settings(excel_libreoffice_fallback_enabled=False),
    )

    with pytest.raises(ValueError, match="旧版 \\.xls 解析需要 xlrd"):
        XlsLoader().load(path)


def test_xlsx_archive_limits_reject_excessive_entries(tmp_path):
    path = _write_xlsx(tmp_path, [["A"], [1]])
    limits = SimpleNamespace(
        excel_zip_max_entries=1,
        excel_zip_max_directory_bytes=4 * 1024 * 1024,
        excel_zip_max_entry_bytes=64 * 1024 * 1024,
        excel_zip_max_total_bytes=256 * 1024 * 1024,
    )

    with pytest.raises(SpreadsheetLimitError, match="ZIP 目录"):
        validate_xlsx_archive(path, limits)


def test_archive_defaults_keep_weknora_bounds_with_streaming_entry_limit():
    settings = get_settings()

    assert settings.excel_zip_max_entries == 8192
    assert settings.excel_zip_max_directory_bytes == 4 << 20
    assert settings.excel_zip_max_entry_bytes == 128 << 20
    assert settings.excel_zip_max_total_bytes == 256 << 20
    assert settings.excel_libreoffice_max_output_bytes == 128 << 20


def test_xlsx_archive_rejects_underreported_entry_size(tmp_path):
    path = tmp_path / "underreported.zip"
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("payload", b"a" * 16)
    data = bytearray(path.read_bytes())
    central = data.index(b"PK\x01\x02")
    struct.pack_into("<I", data, central + 24, 15)
    path.write_bytes(data)

    with pytest.raises(
        (SpreadsheetLimitError, spreadsheet_preflight.SpreadsheetFormatError)
    ):
        validate_xlsx_archive(str(path))


def test_large_xlsx_zip_directory_is_read_from_file_tail(tmp_path):
    path = _write_xlsx(tmp_path, [["名称", "数量"], ["A", 1]])
    incompressible = random.Random(20261221).randbytes(100_000)
    _mutate_xlsx(path, lambda files: files.__setitem__("custom/blob.bin", incompressible))
    assert Path(path).stat().st_size > 65558

    result = XlsxLoader().load(path)

    assert result.metadata["detected_file_type"] == "xlsx"
    assert "A" in result.content


def test_style_only_rows_beyond_used_range_are_skipped(tmp_path, monkeypatch):
    path = _write_xlsx(tmp_path, [["名称", "数量"], ["A", 1]])

    def mutate(files: dict[str, bytes]) -> None:
        sheet = files["xl/worksheets/sheet1.xml"].decode()
        sheet = re.sub(
            r'<dimension ref="[^"]+"/>',
            '<dimension ref="A1:Z100"/>',
            sheet,
            count=1,
        )
        style_rows = "".join(
            f'<row r="{row}" spans="1:26"><c r="A{row}" s="0"/></row>'
            for row in range(3, 101)
        )
        sheet = sheet.replace("</sheetData>", style_rows + "</sheetData>")
        files["xl/worksheets/sheet1.xml"] = sheet.encode()

    _mutate_xlsx(path, mutate)
    monkeypatch.setattr(
        excel_loader,
        "get_settings",
        lambda: _settings(excel_max_rows_per_sheet=10),
    )

    result = XlsxLoader().load(path)

    assert result.metadata["row_count"] == 1
    assert "| A | 1 |" in result.content


def test_row_budget_returns_clear_processing_error(tmp_path, monkeypatch):
    path = _write_xlsx(tmp_path, [["名称", "数量"], ["A", 1], ["B", 2]])
    monkeypatch.setattr(
        excel_loader,
        "get_settings",
        lambda: _settings(excel_max_rows_per_sheet=1),
    )

    with pytest.raises(ValueError, match="超出处理限制"):
        XlsxLoader().load(path)


def test_corrupt_file_returns_parse_error(tmp_path):
    path = tmp_path / "broken.xls"
    path.write_bytes(b"not an excel workbook")

    with pytest.raises(ValueError, match="无法解析 xls 文件"):
        XlsLoader().load(str(path))


def test_libreoffice_fallback_rejects_et_and_can_normalize_xls(
    tmp_path, monkeypatch
):
    settings = _settings(
        excel_libreoffice_fallback_enabled=True,
        excel_libreoffice_timeout_seconds=10,
    )
    monkeypatch.setattr(
        spreadsheet_preflight,
        "_find_soffice",
        lambda: "/usr/bin/soffice",
    )
    assert (
        convert_with_libreoffice(
            _write_xls(tmp_path),
            "et",
            str(tmp_path),
            settings,
        )
        is None
    )

    xlsx_bytes = Path(
        _write_xlsx(tmp_path, [["名称", "数量"], ["A", 1]], name="converted.xlsx")
    ).read_bytes()

    def fake_run(command, timeout, env):
        output_dir = Path(command[command.index("--outdir") + 1])
        output_dir.mkdir(parents=True, exist_ok=True)
        (output_dir / "source.xlsx").write_bytes(xlsx_bytes)
        return subprocess.CompletedProcess(command, 0, b"", b"")

    monkeypatch.setattr(spreadsheet_preflight, "_run_office_command", fake_run)
    converted = convert_with_libreoffice(
        _write_xls(tmp_path),
        "xls",
        str(tmp_path),
        settings,
    )
    assert converted and converted.endswith(".xlsx")


def test_loader_uses_converted_workbook_after_native_parse_failure(
    tmp_path, monkeypatch
):
    original = _write_xlsx(tmp_path, [["名称", "数量"], ["原始", 1]], name="original.xlsx")
    converted = _write_xlsx(
        tmp_path, [["名称", "数量"], ["转换结果", 2]], name="converted.xlsx"
    )
    real_open = excel_loader._open_reader
    attempts = 0

    def flaky_open(prepared, settings):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise ValueError("nonstandard workbook")
        return real_open(prepared, settings)

    monkeypatch.setattr(excel_loader, "_open_reader", flaky_open)
    monkeypatch.setattr(
        excel_loader,
        "convert_with_libreoffice",
        lambda *args, **kwargs: converted,
    )

    result = XlsxLoader().load(original)

    assert result.metadata["converted_via_libreoffice"] is True
    assert "转换结果" in result.content
    assert "原始" not in result.content


def test_csv_loader_keeps_legacy_pre_chunked_path(tmp_path):
    path = tmp_path / "sample.csv"
    path.write_text("name,score\nAlice,10\nBob,20\n", encoding="utf-8")

    result = CsvLoader().load(str(path))

    assert result.metadata["file_type"] == "csv"
    assert result.pre_chunked
    assert result.pre_chunked_groups is None
    assert ChunkerRouter.select("csv", "") == "table"
