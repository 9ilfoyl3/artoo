"""XLS/XLSX 公共加载与分块逻辑。"""

from __future__ import annotations

import os
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from itertools import chain

from openpyxl.utils import get_column_letter

from app.config import Settings, get_settings
from app.pipeline.loader import BaseLoader, LoadResult, PreChunkGroup
from app.pipeline.loaders.spreadsheet_preflight import (
    PreparedSpreadsheet,
    SpreadsheetFormatError,
    SpreadsheetLimitError,
    convert_with_libreoffice,
    prepare_spreadsheet,
)
from app.pipeline.loaders.spreadsheet_reader import (
    OpenpyxlSpreadsheetReader,
    SpreadsheetCell,
    XlrdSpreadsheetReader,
)

_MAX_ROWS_PER_GROUP = 30
_PREAMBLE_SCAN_ROWS = 8


@dataclass
class _HeaderDecision:
    labels: list[str]
    header_row: int | None
    preamble: list[tuple[int, list[SpreadsheetCell]]]
    data: Iterator[tuple[int, list[SpreadsheetCell]]]
    effective_mode: str


@dataclass
class _GroupBuffer:
    labels: list[str]
    rows: list[tuple[int, list[SpreadsheetCell]]] = field(default_factory=list)
    chars: int = 0


def _is_empty_row(cells: list[SpreadsheetCell]) -> bool:
    return all(cell.kind == "empty" for cell in cells)


def _unique_label(base: str, used: set[str], counts: dict[str, int]) -> str:
    count = counts.get(base, 0) + 1
    candidate = base if count == 1 else f"{base}_{count}"
    while candidate in used:
        count += 1
        candidate = f"{base}_{count}"
    counts[base] = count
    used.add(candidate)
    return candidate


def _stable_labels(cells: list[SpreadsheetCell]) -> list[str]:
    labels: list[str] = []
    used: set[str] = set()
    counts: dict[str, int] = {}
    for index, cell in enumerate(cells, start=1):
        base = " ".join(cell.text.replace("\r", " ").replace("\n", " ").split())
        if not base:
            base = get_column_letter(index)
        labels.append(_unique_label(base, used, counts))
    return labels


def _ensure_labels(labels: list[str], width: int) -> None:
    used = set(labels)
    counts = {label: 1 for label in labels}
    while len(labels) < width:
        index = len(labels) + 1
        labels.append(_unique_label(get_column_letter(index), used, counts))


def _plausible_header(
    candidate: list[SpreadsheetCell],
    following: list[SpreadsheetCell],
) -> bool:
    non_empty = [cell for cell in candidate if cell.kind != "empty"]
    if len(non_empty) < 2:
        return False
    texts = [cell.text.strip() for cell in non_empty if cell.kind == "text"]
    if len(texts) < max(2, int(len(non_empty) * 0.75)):
        return False
    if any(cell.kind in ("bool", "error") for cell in non_empty):
        return False
    for cell in non_empty:
        if cell.kind == "date":
            return False
        if cell.kind == "number":
            is_year = (
                isinstance(cell.raw, (int, float))
                and float(cell.raw).is_integer()
                and 1900 <= int(cell.raw) <= 2100
            )
            if not is_year:
                return False
    if len(set(texts)) < max(2, int(len(texts) * 0.8)):
        return False
    return any(
        cell.kind in ("number", "date", "bool")
        for cell in following
        if cell.kind != "empty"
    )


def _select_header(
    prefix: list[tuple[int, list[SpreadsheetCell]]],
    remaining: Iterator[tuple[int, list[SpreadsheetCell]]],
    requested_mode: str,
) -> _HeaderDecision:
    if not prefix:
        return _HeaderDecision([], None, [], iter(()), "none")

    if requested_mode == "first_row":
        header = prefix[0]
        return _HeaderDecision(
            labels=_stable_labels(header[1]),
            header_row=header[0],
            preamble=[],
            data=chain(prefix[1:], remaining),
            effective_mode="first_row",
        )

    if requested_mode == "auto":
        for index, (_, candidate) in enumerate(prefix[:-1]):
            if _plausible_header(candidate, prefix[index + 1][1]):
                return _HeaderDecision(
                    labels=_stable_labels(candidate),
                    header_row=prefix[index][0],
                    preamble=prefix[:index],
                    data=chain(prefix[index + 1:], remaining),
                    effective_mode="first_row",
                )

    initial_width = max((len(cells) for _, cells in prefix), default=0)
    labels = [get_column_letter(index) for index in range(1, initial_width + 1)]
    return _HeaderDecision(
        labels=labels,
        header_row=None,
        preamble=[],
        data=chain(prefix, remaining),
        effective_mode="none",
    )


def _escape_markdown(text: str) -> str:
    return (
        text.replace("\r\n", " ")
        .replace("\n", " ")
        .replace("\r", " ")
        .replace("|", "\\|")
    )


def _row_line(cells: list[SpreadsheetCell], width: int) -> str:
    values = [_escape_markdown(cell.text) for cell in cells[:width]]
    values.extend([""] * max(0, width - len(values)))
    return "| " + " | ".join(values) + " |"


def _render_table(
    sheet_name: str,
    labels: list[str],
    rows: list[tuple[int, list[SpreadsheetCell]]],
) -> str:
    width = len(labels)
    header = "| " + " | ".join(_escape_markdown(label) for label in labels) + " |"
    separator = "| " + " | ".join(["---"] * width) + " |"
    lines = [f"[{sheet_name}]", "", header, separator]
    lines.extend(_row_line(cells, width) for _, cells in rows)
    return "\n".join(lines)


def _make_group(
    sheet_name: str,
    labels: list[str],
    rows: list[tuple[int, list[SpreadsheetCell]]],
    *,
    header_row: int | None,
    mode: str,
    section: str,
) -> PreChunkGroup:
    parent = _render_table(sheet_name, labels, rows)
    if rows:
        children = [_render_table(sheet_name, labels, [row]) for row in rows]
        metadata = [
            {
                "spreadsheet": {
                    "sheet": sheet_name,
                    "row_start": row_number,
                    "row_end": row_number,
                    "header_row": header_row,
                    "header_mode": mode,
                    "section": section,
                }
            }
            for row_number, _ in rows
        ]
    else:
        children = [parent]
        metadata = [
            {
                "spreadsheet": {
                    "sheet": sheet_name,
                    "row_start": header_row,
                    "row_end": header_row,
                    "header_row": header_row,
                    "header_mode": mode,
                    "section": section,
                }
            }
        ]
    first_row = rows[0][0] if rows else header_row
    last_row = rows[-1][0] if rows else header_row
    parent_metadata = {
        "spreadsheet": {
            "sheet": sheet_name,
            "row_start": first_row,
            "row_end": last_row,
            "header_row": header_row,
            "header_mode": mode,
            "section": section,
        }
    }
    return PreChunkGroup(
        parent_text=parent,
        child_texts=children,
        parent_metadata=parent_metadata,
        child_metadata=metadata,
    )


def _flush_group(
    groups: list[PreChunkGroup],
    current: _GroupBuffer,
    sheet_name: str,
    decision: _HeaderDecision,
    settings: Settings,
    output_chars: int,
) -> int:
    if not current.rows:
        return output_chars
    _ensure_labels(
        current.labels,
        max(len(cells) for _, cells in current.rows),
    )
    group = _make_group(
        sheet_name,
        current.labels,
        current.rows,
        header_row=decision.header_row,
        mode=decision.effective_mode,
        section="data",
    )
    output_chars += len(group.parent_text) + sum(
        len(child) for child in group.child_texts
    )
    if output_chars > settings.excel_max_output_chars:
        raise SpreadsheetLimitError(
            f"Excel 输出字符数超过限制 {settings.excel_max_output_chars}"
        )
    groups.append(group)
    current.rows.clear()
    current.chars = 0
    return output_chars


def _open_reader(prepared: PreparedSpreadsheet, settings: Settings):
    if prepared.detected_format == "xlsx":
        return OpenpyxlSpreadsheetReader(prepared.path, settings)
    return XlrdSpreadsheetReader(prepared.path, settings)


def _bounded_rows(
    rows: Iterator[tuple[int, list[SpreadsheetCell]]],
    settings: Settings,
    sheet_name: str,
) -> Iterator[tuple[int, list[SpreadsheetCell]]]:
    started = time.monotonic()
    for scanned, row in enumerate(rows, start=1):
        if scanned > settings.excel_max_rows_per_sheet:
            raise SpreadsheetLimitError(
                f"工作表 {sheet_name} 扫描行数超过限制 "
                f"{settings.excel_max_rows_per_sheet}"
            )
        if time.monotonic() - started > settings.excel_parse_timeout_seconds:
            raise SpreadsheetLimitError(
                f"工作表 {sheet_name} 解析超时 "
                f"（{settings.excel_parse_timeout_seconds} 秒）"
            )
        yield row


class ExcelLoader(BaseLoader):
    """XLS/XLSX 公共加载器。"""

    file_type: str

    def load(self, file_path: str) -> LoadResult:
        if not os.path.isfile(file_path):
            raise FileNotFoundError(f"文件不存在: {file_path}")

        settings = get_settings()
        file_size = os.path.getsize(file_path)
        loader_name = type(self).__name__
        print(
            f"[{loader_name}] 开始加载 Excel 文件: {os.path.basename(file_path)}, "
            f"大小: {file_size / 1024 / 1024:.1f}MB"
        )

        try:
            with prepare_spreadsheet(file_path, self.file_type) as prepared:
                reader = None
                try:
                    reader = _open_reader(prepared, settings)
                except Exception:
                    converted = convert_with_libreoffice(
                        prepared.path,
                        prepared.detected_format,
                        prepared.temp_dir,
                        settings,
                    )
                    if not converted:
                        raise
                    prepared.path = converted
                    prepared.detected_format = "xlsx"
                    prepared.converted = True
                    reader = _open_reader(prepared, settings)

                try:
                    result = self._build_result(
                        prepared=prepared,
                        reader=reader,
                        settings=settings,
                        file_size=file_size,
                        source_filename=os.path.basename(file_path),
                    )
                except SpreadsheetLimitError:
                    raise
                except Exception:
                    reader.close()
                    reader = None
                    if prepared.converted:
                        raise
                    converted = convert_with_libreoffice(
                        prepared.path,
                        prepared.detected_format,
                        prepared.temp_dir,
                        settings,
                    )
                    if not converted:
                        raise
                    prepared.path = converted
                    prepared.detected_format = "xlsx"
                    prepared.converted = True
                    reader = _open_reader(prepared, settings)
                    result = self._build_result(
                        prepared=prepared,
                        reader=reader,
                        settings=settings,
                        file_size=file_size,
                        source_filename=os.path.basename(file_path),
                    )
                finally:
                    if reader is not None:
                        reader.close()
        except SpreadsheetLimitError as exc:
            raise ValueError(f"Excel 文件超出处理限制: {exc}") from exc
        except SpreadsheetFormatError as exc:
            raise ValueError(
                f"无法解析 {self.file_type} 文件: {file_path}，错误: {exc}"
            ) from exc
        except Exception as exc:
            raise ValueError(
                f"无法解析 {self.file_type} 文件: {file_path}，错误: {exc}"
            ) from exc

        print(
            f"[{loader_name}] 加载完成，{result.metadata['sheet_count']} 个工作表，"
            f"共 {result.metadata['row_count']} 行数据，"
            f"内容长度: {len(result.content)} 字符"
        )
        return result

    def _build_result(
        self,
        *,
        prepared: PreparedSpreadsheet,
        reader,
        settings: Settings,
        file_size: int,
        source_filename: str,
    ) -> LoadResult:
        sheet_names = reader.sheet_names
        if len(sheet_names) > settings.excel_max_sheets:
            raise SpreadsheetLimitError(
                f"工作表数量 {len(sheet_names)} 超过限制 {settings.excel_max_sheets}"
            )

        groups: list[PreChunkGroup] = []
        processed_sheets = 0
        total_data_rows = 0
        total_preamble_rows = 0
        output_chars = 0
        header_modes: dict[str, str] = {}

        for sheet_name in sheet_names:
            row_iter = _bounded_rows(
                reader.iter_rows(sheet_name), settings, sheet_name
            )
            prefix: list[tuple[int, list[SpreadsheetCell]]] = []
            while len(prefix) < _PREAMBLE_SCAN_ROWS:
                try:
                    row_number, cells = next(row_iter)
                except StopIteration:
                    break
                if not _is_empty_row(cells):
                    prefix.append((row_number, cells))
            if not prefix:
                continue

            decision = _select_header(prefix, row_iter, settings.excel_header_mode)
            processed_sheets += 1
            header_modes[sheet_name] = decision.effective_mode

            if decision.preamble:
                preamble_labels = [
                    get_column_letter(index)
                    for index in range(
                        1,
                        max(
                            (len(cells) for _, cells in decision.preamble),
                            default=0,
                        )
                        + 1,
                    )
                ]
                preamble_group = _make_group(
                    sheet_name,
                    preamble_labels,
                    decision.preamble,
                    header_row=None,
                    mode="none",
                    section="preamble",
                )
                groups.append(preamble_group)
                total_preamble_rows += len(decision.preamble)
                output_chars += len(preamble_group.parent_text) + sum(
                    len(child) for child in preamble_group.child_texts
                )

            labels = decision.labels
            current = _GroupBuffer(labels=labels)
            sheet_rows = 0
            sheet_cells = 0
            emitted_data = False

            for row_number, cells in decision.data:
                if _is_empty_row(cells):
                    continue
                sheet_rows += 1
                sheet_cells += max(1, len(cells))
                if sheet_rows > settings.excel_max_rows_per_sheet:
                    raise SpreadsheetLimitError(
                        f"工作表 {sheet_name} 行数超过限制 "
                        f"{settings.excel_max_rows_per_sheet}"
                    )
                if sheet_cells > settings.excel_max_cells_per_sheet:
                    raise SpreadsheetLimitError(
                        f"工作表 {sheet_name} 单元格数超过限制 "
                        f"{settings.excel_max_cells_per_sheet}"
                    )
                _ensure_labels(labels, len(cells))
                current.labels = labels
                row_cost = len(_row_line(cells, len(labels))) + 1
                if current.rows and (
                    len(current.rows) >= _MAX_ROWS_PER_GROUP
                    or current.chars + row_cost > settings.excel_group_max_chars
                ):
                    output_chars = _flush_group(
                        groups,
                        current,
                        sheet_name,
                        decision,
                        settings,
                        output_chars,
                    )
                current.rows.append((row_number, cells))
                current.chars += row_cost
                emitted_data = True

            output_chars = _flush_group(
                groups,
                current,
                sheet_name,
                decision,
                settings,
                output_chars,
            )
            if not emitted_data and decision.header_row is not None:
                header_only = _make_group(
                    sheet_name,
                    decision.labels,
                    [],
                    header_row=decision.header_row,
                    mode=decision.effective_mode,
                    section="header",
                )
                groups.append(header_only)
                output_chars += len(header_only.parent_text)
                if output_chars > settings.excel_max_output_chars:
                    raise SpreadsheetLimitError(
                        f"Excel 输出字符数超过限制 {settings.excel_max_output_chars}"
                    )
            total_data_rows += sheet_rows

        content = "\n\n".join(group.parent_text for group in groups)
        metadata = {
            "filename": source_filename,
            "file_type": self.file_type,
            "detected_file_type": prepared.original_detected_format,
            "format_mismatch": prepared.format_mismatch,
            "file_size": file_size,
            "sheet_count": processed_sheets,
            "row_count": total_data_rows,
            "preamble_row_count": total_preamble_rows,
            "header_modes": header_modes,
            "xlsx_repairs": prepared.repairs,
            "converted_via_libreoffice": prepared.converted,
            "formula_without_cache_count": reader.stats.formula_without_cache,
            "merged_cells_expanded": reader.stats.merged_cells_expanded,
            "merged_ranges_skipped": reader.stats.merged_ranges_skipped,
        }
        return LoadResult(
            content=content,
            metadata=metadata,
            pre_chunked=[group.parent_text for group in groups],
            pre_chunked_groups=groups,
        )
