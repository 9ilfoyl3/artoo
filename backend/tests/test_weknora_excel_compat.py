"""从 WeKnora Excel 行为测试适配到 Artoo 的兼容测试集。

用例保持原始文件语义和边界场景，断言改为 Artoo 的 loader 与结构化 chunk
契约；实现内部函数、pandas 行为和非目标 `.et` 场景不原样移植。
"""

from __future__ import annotations

import tempfile
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest
from openpyxl import Workbook, load_workbook
from openpyxl.chart import BarChart, Reference

from app.pipeline.loaders import spreadsheet_reader
from app.pipeline.loaders.spreadsheet_preflight import repair_xlsx_package
from app.pipeline.loaders.spreadsheet_reader import format_percentage
from app.pipeline.loaders.xlsx_loader import XlsxLoader

_SML = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_SST_TYPE = (
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"
)
_SST_REL = (
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/sharedStrings"
)


def _write_workbook(path: Path, workbook: Workbook) -> str:
    workbook.save(path)
    return str(path)


def _rewrite_xlsx(path: str, mutate) -> None:
    source = Path(path)
    with zipfile.ZipFile(source) as archive:
        files = {name: archive.read(name) for name in archive.namelist()}
    mutate(files)
    with zipfile.ZipFile(source, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content)


def _validation(sqref: str) -> str:
    return (
        f'<dataValidation type="list" allowBlank="1" sqref="{sqref}">'
        '<formula1>"a,b"</formula1></dataValidation>'
    )


def _workbook_with_sheet_fragment(tmp_path, name: str, fragment: str) -> str:
    path = tmp_path / name
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["name", "qty"])
    sheet.append(["apple", 3])
    workbook.save(path)

    def mutate(files: dict[str, bytes]) -> None:
        sheet_xml = files["xl/worksheets/sheet1.xml"].decode()
        at = sheet_xml.index("<pageMargins")
        files["xl/worksheets/sheet1.xml"] = (
            sheet_xml[:at] + fragment + sheet_xml[at:]
        ).encode()

    _rewrite_xlsx(str(path), mutate)
    return str(path)


def _workbook_with_shared_strings(
    tmp_path,
    *,
    part_path: str = "xl/sharedStrings.xml",
    declared_path: str | None = None,
    shared_cells: bool = True,
) -> str:
    declared_path = declared_path or part_path
    path = tmp_path / f"shared-{abs(hash((part_path, declared_path, shared_cells)))}.xlsx"
    workbook = Workbook()
    for row in (("Name", 17), ("中文内容", 23)):
        workbook.active.append(row)
    workbook.save(path)

    def mutate(files: dict[str, bytes]) -> None:
        if shared_cells:
            sheet = ET.fromstring(files["xl/worksheets/sheet1.xml"])
            for index, cell in enumerate(
                sheet.findall(f'.//{{{_SML}}}c[@t="inlineStr"]')
            ):
                cell.set("t", "s")
                for child in list(cell):
                    cell.remove(child)
                ET.SubElement(cell, f"{{{_SML}}}v").text = str(index)
            files["xl/worksheets/sheet1.xml"] = ET.tostring(sheet, encoding="utf-8")

        shared = ET.Element(f"{{{_SML}}}sst", count="4", uniqueCount="4")
        for text in ("Name", "中文内容", "17", "23"):
            ET.SubElement(
                ET.SubElement(shared, f"{{{_SML}}}si"),
                f"{{{_SML}}}t",
            ).text = text
        files[part_path] = ET.tostring(shared, encoding="utf-8")

        content_types = files["[Content_Types].xml"].decode()
        override = (
            f'<Override PartName="/{declared_path}" ContentType="{_SST_TYPE}"/>'
        )
        files["[Content_Types].xml"] = content_types.replace(
            "</Types>", override + "</Types>"
        ).encode()

        rels = files["xl/_rels/workbook.xml.rels"].decode()
        relationship = (
            f'<Relationship Id="rIdSharedStrings" Type="{_SST_REL}" '
            f'Target="/{declared_path}"/>'
        )
        files["xl/_rels/workbook.xml.rels"] = rels.replace(
            "</Relationships>", relationship + "</Relationships>"
        ).encode()

    _rewrite_xlsx(str(path), mutate)
    return str(path)


@pytest.mark.parametrize(
    "fragment",
    [
        f'<dataValidations count="1">{_validation("C:C")}</dataValidations>',
        f'<dataValidations count="1">{_validation("1:1")}</dataValidations>',
        f'<dataValidations count="1">{_validation("A1:B2,C3")}</dataValidations>',
        f'<dataValidations count="1">{_validation("#REF!")}</dataValidations>',
        f'<dataValidations count="1">{_validation("A1:XFD1048577")}</dataValidations>',
        (
            '<scenarios sqref="A:A"><scenario name="s" count="1">'
            '<inputCells r="A1" val="1"/></scenario></scenarios>'
        ),
    ],
)
def test_unreadable_validation_and_scenario_ranges_are_repaired(tmp_path, fragment):
    path = _workbook_with_sheet_fragment(tmp_path, "range.xlsx", fragment)

    with tempfile.TemporaryDirectory() as repair_dir:
        repaired, operations = repair_xlsx_package(path, repair_dir)
        assert repaired
        assert "unreadable_range" in operations
        workbook = load_workbook(repaired, data_only=True)
        assert list(workbook.active.values) == [("name", "qty"), ("apple", 3)]
        workbook.close()

    result = XlsxLoader().load(path)
    assert "apple" in result.content


def test_readable_validation_survives_next_to_unreadable_range(tmp_path):
    fragment = (
        '<dataValidations count="2">'
        f'{_validation("C:C")}{_validation("D2:D10")}'
        "</dataValidations>"
    )
    path = _workbook_with_sheet_fragment(tmp_path, "mixed-range.xlsx", fragment)

    with tempfile.TemporaryDirectory() as repair_dir:
        repaired, _ = repair_xlsx_package(path, repair_dir)
        workbook = load_workbook(repaired)
        assert [
            str(item.sqref)
            for item in workbook.active.data_validations.dataValidation
        ] == ["D2:D10"]
        workbook.close()


def test_declared_nested_shared_strings_part_is_not_rewritten(tmp_path):
    path = _workbook_with_shared_strings(
        tmp_path,
        part_path="xl/strings/sharedStrings.xml",
    )

    with tempfile.TemporaryDirectory() as repair_dir:
        repaired, operations = repair_xlsx_package(path, repair_dir)
        assert repaired is None
        assert operations == []

    result = XlsxLoader().load(path)
    assert "中文内容" in result.content


def test_misnamed_shared_strings_part_is_repaired(tmp_path):
    path = _workbook_with_shared_strings(
        tmp_path,
        part_path="xl/SharedStrings.xml",
        declared_path="xl/sharedStrings.xml",
    )

    result = XlsxLoader().load(path)

    assert "shared_strings_path" in result.metadata["xlsx_repairs"]
    assert "中文内容" in result.content


def test_missing_shared_strings_table_needed_by_cells_is_not_discarded(tmp_path):
    path = _workbook_with_shared_strings(tmp_path, shared_cells=True)

    def mutate(files: dict[str, bytes]) -> None:
        del files["xl/sharedStrings.xml"]

    _rewrite_xlsx(path, mutate)
    with tempfile.TemporaryDirectory() as repair_dir:
        repaired, operations = repair_xlsx_package(path, repair_dir)
        assert repaired is None
        assert operations == []


def test_merged_literal_text_survives(tmp_path):
    path = tmp_path / "merged-literals.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    for column, text in (("A", "=1+2"), ("B", "#N/A")):
        cell = sheet[f"{column}1"]
        cell.value = text
        cell.data_type = "s"
        sheet.merge_cells(f"{column}1:{column}2")
    workbook.save(path)

    result = XlsxLoader().load(str(path))

    assert result.metadata["row_count"] == 2
    assert result.content.count("| =1+2 | #N/A |") == 2


def test_embedded_image_function_text_is_filtered(tmp_path):
    path = tmp_path / "image-formulas.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["Name", "Photo"])
    sheet.append(["Alice", '_xlfn.DISPIMG("ID_1",1)'])
    sheet.append(["Bob", 'DISPIMG("ID_2",1)'])
    sheet.append(["Charlie", '_xlfn.IMAGE("https://example.com/a.png")'])
    sheet.append(["Dana", 'IMAGE("https://example.com/b.png",1)'])
    sheet.append(["Eve", "real data"])
    workbook.save(path)

    result = XlsxLoader().load(str(path))

    assert "DISPIMG" not in result.content
    assert "IMAGE(" not in result.content
    assert "Alice" in result.content
    assert "real data" in result.content


def test_chartsheets_are_ignored_while_worksheets_remain_searchable(tmp_path):
    path = tmp_path / "chart.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "数据"
    sheet.append(["类别", "数值"])
    sheet.append(["一", 1])
    sheet.append(["二", 2])
    chart = BarChart()
    chart.add_data(Reference(sheet, min_col=2, min_row=1, max_row=3), titles_from_data=True)
    chart.set_categories(Reference(sheet, min_col=1, min_row=2, max_row=3))
    chart_sheet = workbook.create_chartsheet("图表")
    chart_sheet.add_chart(chart)
    workbook.save(path)

    result = XlsxLoader().load(str(path))

    assert result.metadata["sheet_count"] == 1
    assert result.metadata["header_modes"] == {"数据": "first_row"}
    assert "| 一 | 1 |" in result.content


def test_numeric_like_text_and_na_literals_are_preserved(tmp_path):
    path = tmp_path / "literals.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["00123", "NA", "None", "NULL", "n/a", 42])
    sheet.append(["00456", "N/A", "null", "NaN", "nan", 7])
    workbook.save(path)

    result = XlsxLoader().load(str(path))

    for expected in ("00123", "00456", "NA", "None", "NULL", "n/a", "N/A"):
        assert expected in result.content
    assert result.metadata["header_modes"] == {"Sheet": "none"}


@pytest.mark.parametrize(
    ("value", "number_format", "expected"),
    [
        (0.5, "0%;0.00%", "50%"),
        (-0.5, "0%;[Red]-0.00%", "-50.00%"),
        (-0.5, "0%;(0.00%)", "(50.00%)"),
        (0, "0%;0.00%;0.0%", "0.0%"),
        (12.345, "#,##0.00%", "1,234.50%"),
    ],
)
def test_percentage_format_sections_match_excel_display(
    value, number_format, expected
):
    assert format_percentage(value, number_format) == expected


@pytest.mark.parametrize(
    "number_format",
    [r"0.00\%", '0.00"%"', "[>1]0%;0.00%", '0.00%" growth"'],
)
def test_literal_or_conditional_percent_format_is_not_scaled(number_format):
    assert format_percentage(0.5, number_format) is None


def test_percentages_keep_scale_after_merged_cell_expansion(tmp_path):
    path = tmp_path / "percent-merge.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["科目", "2024", "2025"])
    sheet.append(["收入占比", 0.0833, 0.0912])
    sheet.append(["收入占比(续)", None, 0.005509433890047721])
    sheet["B2"].number_format = "0.00%"
    sheet["C2"].number_format = "0.00%"
    sheet["C3"].number_format = "0.00%"
    sheet.merge_cells("B2:B3")
    workbook.save(path)

    result = XlsxLoader().load(str(path))

    assert "| 收入占比 | 8.33% | 9.12% |" in result.content
    assert "| 收入占比(续) | 8.33% | 0.55% |" in result.content


def test_reader_closes_both_openpyxl_workbooks(tmp_path, monkeypatch):
    path = tmp_path / "close.xlsx"
    workbook = Workbook()
    workbook.active.append(["A"])
    workbook.active.append([1])
    workbook.save(path)

    real_load = spreadsheet_reader.load_workbook
    closed: list[str] = []

    def tracking_load(*args, **kwargs):
        book = real_load(*args, **kwargs)
        original_close = book.close

        def close():
            closed.append("closed")
            return original_close()

        book.close = close
        return book

    monkeypatch.setattr(spreadsheet_reader, "load_workbook", tracking_load)

    XlsxLoader().load(str(path))

    assert closed == ["closed", "closed"]
