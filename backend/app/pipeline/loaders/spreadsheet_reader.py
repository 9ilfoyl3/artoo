"""XLS/XLSX 流式读取与单元格语义归一化。"""

from __future__ import annotations

import posixpath
import re
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date, datetime, time
from decimal import ROUND_HALF_UP, Decimal, localcontext
from typing import Any
from xml.etree import ElementTree as ET
from xml.parsers import expat

from openpyxl import load_workbook
from openpyxl.utils.cell import range_boundaries

from app.config import Settings
from app.pipeline.loaders.spreadsheet_preflight import SpreadsheetLimitError


@dataclass(frozen=True)
class SpreadsheetCell:
    raw: Any
    text: str
    kind: str


@dataclass(frozen=True)
class CellRange:
    min_row: int
    min_col: int
    max_row: int
    max_col: int

    @property
    def area(self) -> int:
        return (self.max_row - self.min_row + 1) * (self.max_col - self.min_col + 1)


@dataclass
class ReaderStats:
    formula_without_cache: int = 0
    merged_cells_expanded: int = 0
    merged_ranges_skipped: int = 0


@dataclass
class SheetMetadata:
    max_row: int = 0
    max_col: int = 0
    merge_ranges: list[CellRange] = field(default_factory=list)


_EMPTY_CELL = SpreadsheetCell(None, "", "empty")
_PERCENT_PATTERN = re.compile(
    r"(?P<sign>-?)(?P<open>\()?(?P<group>#,##)?0"
    r"(?:\.(?P<decimals>0+))?%(?P<close>\))?"
)
_FORMAT_COLOR = re.compile(
    r"\[(?:Black|Blue|Cyan|Green|Magenta|Red|White|Yellow|Color[0-9]+)\]",
    re.IGNORECASE,
)
_IMAGE_FUNCTION_RE = re.compile(
    r"^=?(_xlfn\.)?(DISPIMG|IMAGE)\(", re.IGNORECASE
)


def _format_number(value: float | Decimal) -> str:
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, Decimal):
        return str(value)
    if value.is_integer():
        return str(int(value))
    return str(value)


def _percentage_number(value: Any, decimals: int, grouping: str = "") -> str:
    with localcontext() as context:
        context.rounding = ROUND_HALF_UP
        context.prec = max(28, len(str(value)) + decimals + 4)
        amount = Decimal(str(value)) * 100
        return f"{amount:{grouping}.{decimals}f}"


def format_percentage(value: Any, number_format: str) -> str | None:
    """物化常见百分比显示格式；无法确定时保留原始数值。"""
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        return None
    if not number_format or "%" not in number_format:
        return None
    cleaned = _FORMAT_COLOR.sub("", number_format)
    if any(char in cleaned for char in ('"', "\\", "_", "*", "[", "]")):
        return None
    sections = cleaned.split(";")
    if len(sections) > 4:
        return None
    section_index = 1 if value < 0 and len(sections) >= 2 else 0
    if value == 0 and len(sections) >= 3:
        section_index = 2
    match = _PERCENT_PATTERN.fullmatch(sections[section_index].strip())
    if not match or bool(match["open"]) != bool(match["close"]):
        return None
    decimals = len(match["decimals"] or "")
    amount = abs(value) if section_index == 1 else value
    grouping = "," if match["group"] else ""
    try:
        number = _percentage_number(amount, decimals, grouping)
    except (TypeError, ValueError, OverflowError):
        return None
    return f"{match['sign']}{match['open'] or ''}{number}%{match['close'] or ''}"


def _check_cell_length(text: str, settings: Settings) -> str:
    if len(text) > settings.excel_max_cell_chars:
        raise SpreadsheetLimitError(
            f"Excel 单元格字符数 {len(text)} 超过限制 {settings.excel_max_cell_chars}"
        )
    return text


def _is_image_function_text(value: object) -> bool:
    return isinstance(value, str) and _IMAGE_FUNCTION_RE.match(value) is not None


def _normalize_xlsx_cell(cell, settings: Settings) -> SpreadsheetCell:
    value = cell.value
    if value is None:
        return _EMPTY_CELL
    number_format = str(getattr(cell, "number_format", "") or "")
    if isinstance(value, bool):
        return SpreadsheetCell(value, _check_cell_length(str(value), settings), "bool")
    if isinstance(value, datetime):
        if value.time() == time.min:
            text = value.strftime("%Y-%m-%d")
        else:
            text = value.strftime("%Y-%m-%d %H:%M:%S")
        return SpreadsheetCell(value, text, "date")
    if isinstance(value, date):
        return SpreadsheetCell(value, value.isoformat(), "date")
    if isinstance(value, time):
        return SpreadsheetCell(value, value.strftime("%H:%M:%S"), "date")
    if isinstance(value, (int, float, Decimal)):
        percent = format_percentage(value, number_format)
        text = percent if percent is not None else _format_number(value)
        return SpreadsheetCell(value, _check_cell_length(text, settings), "number")
    if isinstance(value, str) and value in {
        "#NULL!", "#DIV/0!", "#VALUE!", "#REF!", "#NAME?", "#NUM!", "#N/A"
    }:
        return SpreadsheetCell(value, value, "error")
    if _is_image_function_text(value):
        return _EMPTY_CELL
    text = str(value)
    return SpreadsheetCell(value, _check_cell_length(text, settings), "text")


def _xlrd_number_format(workbook: Any, cell: Any) -> str:
    if not getattr(workbook, "formatting_info", False):
        return ""
    try:
        xf = workbook.xf_list[cell.xf_index]
        return str(workbook.format_map[xf.format_key].format_str or "")
    except (AttributeError, IndexError, KeyError):
        return ""


def _normalize_xlrd_cell(
    xlrd_module: Any,
    workbook: Any,
    cell: Any,
    settings: Settings,
) -> SpreadsheetCell:
    if cell.ctype in (xlrd_module.XL_CELL_EMPTY, xlrd_module.XL_CELL_BLANK):
        return _EMPTY_CELL
    if cell.ctype == xlrd_module.XL_CELL_TEXT:
        if _is_image_function_text(cell.value):
            return _EMPTY_CELL
        text = str(cell.value)
        return SpreadsheetCell(cell.value, _check_cell_length(text, settings), "text")
    if cell.ctype == xlrd_module.XL_CELL_BOOLEAN:
        return SpreadsheetCell(bool(cell.value), str(bool(cell.value)), "bool")
    if cell.ctype == xlrd_module.XL_CELL_ERROR:
        text = xlrd_module.error_text_from_code.get(cell.value, "#ERROR")
        return SpreadsheetCell(cell.value, text, "error")
    if cell.ctype == xlrd_module.XL_CELL_DATE:
        try:
            value = xlrd_module.xldate_as_datetime(cell.value, workbook.datemode)
        except (OverflowError, ValueError):
            return SpreadsheetCell(cell.value, _format_number(cell.value), "number")
        text = (
            value.strftime("%Y-%m-%d")
            if value.time() == time.min
            else value.strftime("%Y-%m-%d %H:%M:%S")
        )
        return SpreadsheetCell(value, text, "date")
    if cell.ctype == xlrd_module.XL_CELL_NUMBER:
        number_format = _xlrd_number_format(workbook, cell)
        percent = format_percentage(cell.value, number_format)
        text = percent if percent is not None else _format_number(cell.value)
        return SpreadsheetCell(cell.value, _check_cell_length(text, settings), "number")
    text = str(cell.value)
    return SpreadsheetCell(cell.value, _check_cell_length(text, settings), "text")


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _sheet_xml_targets(archive: zipfile.ZipFile) -> dict[str, str]:
    names = {name.replace("\\", "/"): name for name in archive.namelist()}
    workbook_name = names.get("xl/workbook.xml")
    rels_name = names.get("xl/_rels/workbook.xml.rels")
    if not workbook_name or not rels_name:
        return {}

    relationships: dict[str, str] = {}
    for _, element in ET.iterparse(archive.open(rels_name), events=("end",)):
        if _local_name(element.tag) == "Relationship":
            rel_id = element.attrib.get("Id")
            target = element.attrib.get("Target")
            if rel_id and target:
                relationships[rel_id] = target
        element.clear()

    targets: dict[str, str] = {}
    for _, element in ET.iterparse(archive.open(workbook_name), events=("end",)):
        if _local_name(element.tag) == "sheet":
            name = element.attrib.get("name", "")
            rel_id = next(
                (
                    value
                    for key, value in element.attrib.items()
                    if _local_name(key) == "id"
                ),
                None,
            )
            target = relationships.get(rel_id or "")
            if not name or not target:
                continue
            normalized = (
                target.lstrip("/")
                if target.startswith("/")
                else posixpath.normpath(posixpath.join("xl", target))
            )
            targets[name] = names.get(normalized, normalized)
        element.clear()
    return targets


def _cell_reference_coordinates(ref: str) -> tuple[int, int]:
    col = 0
    row = 0
    for char in ref:
        if "A" <= char.upper() <= "Z":
            col = col * 26 + ord(char.upper()) - ord("A") + 1
        elif char.isdigit():
            row = row * 10 + ord(char) - ord("0")
    return row, col


def _scan_sheet_xml(stream) -> SheetMetadata:
    metadata = SheetMetadata()
    current_row = 0
    current_col = 0

    def start_element(name: str, attrs: dict[str, str]) -> None:
        nonlocal current_row, current_col
        local = name.rsplit(":", 1)[-1]
        if local == "c":
            current_row, current_col = _cell_reference_coordinates(
                attrs.get("r", "")
            )
        elif local in ("v", "is", "f"):
            metadata.max_row = max(metadata.max_row, current_row)
            metadata.max_col = max(metadata.max_col, current_col)
        elif local == "mergeCell":
            ref = attrs.get("ref")
            if ref:
                try:
                    min_col, min_row, max_col, max_row = range_boundaries(ref)
                    metadata.merge_ranges.append(
                        CellRange(min_row, min_col, max_row, max_col)
                    )
                except (TypeError, ValueError):
                    pass

    parser = expat.ParserCreate()
    parser.StartElementHandler = start_element
    while chunk := stream.read(1024 * 1024):
        parser.Parse(chunk, False)
    parser.Parse(b"", True)
    for merge_range in metadata.merge_ranges:
        metadata.max_row = max(metadata.max_row, merge_range.max_row)
        metadata.max_col = max(metadata.max_col, merge_range.max_col)
    return metadata


def extract_xlsx_sheet_metadata(file_path: str) -> dict[str, SheetMetadata]:
    """流式读取有效数据范围和合并区域，跳过整列格式造成的空样式行。"""
    result: dict[str, SheetMetadata] = {}
    with zipfile.ZipFile(file_path) as archive:
        targets = _sheet_xml_targets(archive)
        for sheet_name, target in targets.items():
            try:
                stream = archive.open(target)
            except KeyError:
                continue
            with stream:
                result[sheet_name] = _scan_sheet_xml(stream)
    return result


class _MergeExpander:
    def __init__(
        self, ranges: list[CellRange], settings: Settings, stats: ReaderStats
    ):
        self._settings = settings
        self._stats = stats
        self._ordered = sorted(ranges, key=lambda item: (item.min_row, item.min_col))
        self._next = 0
        self._active: list[CellRange] = []
        self._masters: dict[tuple[int, int], SpreadsheetCell] = {}
        self._skipped: set[CellRange] = set()
        self._expanded = 0

    def apply(
        self, row_number: int, cells: list[SpreadsheetCell]
    ) -> list[SpreadsheetCell]:
        while (
            self._next < len(self._ordered)
            and self._ordered[self._next].min_row <= row_number
        ):
            candidate = self._ordered[self._next]
            self._next += 1
            if candidate.area > self._settings.excel_max_merged_cells:
                self._skipped.add(candidate)
                self._stats.merged_ranges_skipped += 1
            else:
                self._active.append(candidate)
        self._active = [
            item for item in self._active if item.max_row >= row_number
        ]

        for item in self._active:
            if item.min_row == row_number and item.min_col - 1 < len(cells):
                self._masters[(item.min_row, item.min_col)] = cells[item.min_col - 1]

        for item in self._active:
            if item in self._skipped:
                continue
            master = self._masters.get((item.min_row, item.min_col))
            if master is None:
                continue
            needed = max(len(cells), item.max_col)
            if needed > len(cells):
                cells.extend([_EMPTY_CELL] * (needed - len(cells)))
            missing_columns = [
                col
                for col in range(item.min_col, item.max_col + 1)
                if not (
                    row_number == item.min_row
                    and col == item.min_col
                )
                and cells[col - 1].kind == "empty"
            ]
            if self._expanded + len(missing_columns) > self._settings.excel_max_merged_cells:
                self._skipped.add(item)
                self._stats.merged_ranges_skipped += 1
                continue
            additional = 0
            for col in missing_columns:
                cells[col - 1] = master
                additional += 1
            self._expanded += additional
            self._stats.merged_cells_expanded += additional
        return cells


class OpenpyxlSpreadsheetReader:
    """使用 read_only 模式流式读取 XLSX。"""

    def __init__(self, file_path: str, settings: Settings):
        self._settings = settings
        self._value_workbook = load_workbook(
            file_path, read_only=True, data_only=True
        )
        try:
            self._formula_workbook = load_workbook(
                file_path, read_only=True, data_only=False
            )
        except Exception:
            self._value_workbook.close()
            raise
        self._sheet_metadata = extract_xlsx_sheet_metadata(file_path)
        self.stats = ReaderStats()
        self.sheet_names = list(self._value_workbook.sheetnames)

    def close(self) -> None:
        self._value_workbook.close()
        self._formula_workbook.close()

    def iter_rows(self, sheet_name: str) -> Iterator[tuple[int, list[SpreadsheetCell]]]:
        value_sheet = self._value_workbook[sheet_name]
        formula_sheet = self._formula_workbook[sheet_name]
        metadata = self._sheet_metadata.get(sheet_name, SheetMetadata())
        max_row = metadata.max_row or None
        max_col = metadata.max_col or None
        expander = _MergeExpander(
            metadata.merge_ranges,
            self._settings,
            self.stats,
        )
        value_rows = value_sheet.iter_rows(max_row=max_row, max_col=max_col)
        formula_rows = formula_sheet.iter_rows(max_row=max_row, max_col=max_col)
        for row_number, (value_row, formula_row) in enumerate(
            zip(value_rows, formula_rows), start=1
        ):
            cells: list[SpreadsheetCell] = []
            for value_cell, formula_cell in zip(value_row, formula_row):
                formula = formula_cell.value
                if (
                    isinstance(formula, str)
                    and formula.startswith("=")
                    and (value_cell.value is None or value_cell.value == "")
                ):
                    self.stats.formula_without_cache += 1
                cells.append(_normalize_xlsx_cell(value_cell, self._settings))
            yield row_number, expander.apply(row_number, cells)


class XlrdSpreadsheetReader:
    """使用 xlrd 读取 BIFF XLS，并按行流式产出。"""

    def __init__(self, file_path: str, settings: Settings):
        self._settings = settings
        try:
            import xlrd
        except ModuleNotFoundError as exc:
            raise RuntimeError(
                "旧版 .xls 解析需要 xlrd；请安装后端依赖或启用 LibreOffice 回退"
            ) from exc
        self._xlrd = xlrd
        self._workbook = xlrd.open_workbook(
            file_path, on_demand=True, formatting_info=True
        )
        self.stats = ReaderStats()
        self.sheet_names = list(self._workbook.sheet_names())

    def close(self) -> None:
        self._workbook.release_resources()

    def iter_rows(self, sheet_name: str) -> Iterator[tuple[int, list[SpreadsheetCell]]]:
        sheet = self._workbook.sheet_by_name(sheet_name)
        ranges = [
            CellRange(rlo + 1, clo + 1, rhi, chi)
            for rlo, rhi, clo, chi in sheet.merged_cells
        ]
        expander = _MergeExpander(ranges, self._settings, self.stats)
        for row_index in range(sheet.nrows):
            cells = [
                _normalize_xlrd_cell(
                    self._xlrd, self._workbook, cell, self._settings
                )
                for cell in sheet.row(row_index)
            ]
            yield row_index + 1, expander.apply(row_index + 1, cells)
