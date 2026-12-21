"""Excel 文件预检、XLSX 修复与受限 LibreOffice 回退。"""

from __future__ import annotations

import os
import re
import shutil
import signal
import struct
import subprocess
import tempfile
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from copy import copy
from dataclasses import dataclass
from pathlib import Path

from app.config import Settings, get_settings


class SpreadsheetFormatError(ValueError):
    """文件内容不是可识别的 XLS/XLSX 容器。"""


class SpreadsheetLimitError(ValueError):
    """Excel 结构或展开内容超过安全预算。"""


@dataclass
class PreparedSpreadsheet:
    """预检后的工作簿路径及处理记录。"""

    path: str
    detected_format: str
    original_detected_format: str
    requested_format: str
    temp_dir: str
    repairs: list[str]
    converted: bool = False

    @property
    def format_mismatch(self) -> bool:
        return self.original_detected_format != self.requested_format


_XLS_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_SST_PATH = "xl/sharedStrings.xml"
_SST_CONTENT_TYPE = (
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"
)
_SST_OVERRIDE_RE = re.compile(
    r'<Override[^>]*PartName="[^"]*sharedStrings\.xml"[^>]*/>', re.IGNORECASE
)
_SST_REL_RE = re.compile(
    r'<Relationship[^>]*Type="[^"]*sharedStrings"[^>]*/>', re.IGNORECASE
)
_SQREF_ELEMENT_RE = re.compile(
    r"<(?P<tag>(?:\w+:)?(?:dataValidation|scenarios))\b"
    r"[^>]*?(?:/>|>.*?</(?P=tag)>)",
    re.DOTALL,
)
_SQREF_ATTR_RE = re.compile(r'\bsqref="([^"]*)"')
_FILLS_BLOCK_RE = re.compile(rb"<fills\b[^>]*>.*?</fills>", re.DOTALL)
_FILL_ELEMENT_RE = re.compile(
    rb"<fill\s*/>|<fill\s*>.*?</fill\s*>", re.DOTALL | re.IGNORECASE
)
_WELL_FORMED_FILL_RE = re.compile(
    rb"<fill\s*>\s*<(?:patternFill|gradientFill)[\s/>]"
)
_REPLACEMENT_FILL = b'<fill><patternFill patternType="none"/></fill>'


def detect_spreadsheet_format(file_path: str) -> str | None:
    """按内容识别 XLS/XLSX；扩展名不参与选择。"""
    with open(file_path, "rb") as handle:
        magic = handle.read(8)
    if magic == _XLS_MAGIC:
        return "xls"

    if zipfile.is_zipfile(file_path):
        try:
            with zipfile.ZipFile(file_path) as archive:
                names = {name.replace("\\", "/").lower() for name in archive.namelist()}
        except (OSError, zipfile.BadZipFile):
            return None
        if "[content_types].xml" in names and "xl/workbook.xml" in names:
            return "xlsx"
        return None

    # xlrd 也识别部分不带 OLE 容器的旧 BIFF，不凭扩展名猜测。
    try:
        import xlrd

        inspected = xlrd.inspect_format(path=file_path)
    except Exception:  # noqa: BLE001 - corrupt input or optional engine may be unavailable
        inspected = None
    if inspected == "xls":
        return "xls"
    return None


def _validate_zip_directory(file_path: str, settings: Settings) -> int:
    size = os.path.getsize(file_path)
    with open(file_path, "rb") as handle:
        handle.seek(max(0, size - (65536 + 22)))
        tail = handle.read()
    end = tail.rfind(b"PK\x05\x06")
    if end < 0 or len(tail) - end < 22:
        raise SpreadsheetFormatError("XLSX ZIP 目录缺失或被截断")
    disk, start, on_disk, count, directory_size = struct.unpack_from(
        "<4HI", tail, end + 4
    )
    if (
        disk
        or start
        or on_disk != count
        or count > settings.excel_zip_max_entries
        or directory_size > settings.excel_zip_max_directory_bytes
        or (end >= 20 and tail[end - 20:end - 16] == b"PK\x06\x07")
    ):
        raise SpreadsheetLimitError("XLSX ZIP 目录过大、分卷或使用不支持的 ZIP64")
    return count


def validate_xlsx_archive(file_path: str, settings: Settings | None = None) -> None:
    """限制 XLSX 条目数量、声明大小和真实展开大小。"""
    settings = settings or get_settings()
    expected_count = _validate_zip_directory(file_path, settings)
    try:
        archive = zipfile.ZipFile(file_path)
    except (OSError, zipfile.BadZipFile) as exc:
        raise SpreadsheetFormatError(f"无法打开 XLSX 压缩包: {exc}") from exc

    with archive:
        entries = archive.infolist()
        if (
            len(entries) != expected_count
            or len(entries) > settings.excel_zip_max_entries
        ):
            raise SpreadsheetLimitError("XLSX 条目数不一致或超过限制")
        declared_total = sum(entry.file_size for entry in entries)
        if declared_total > settings.excel_zip_max_total_bytes:
            raise SpreadsheetLimitError("XLSX 声明展开大小超过限制")
        if any(
            entry.file_size > settings.excel_zip_max_entry_bytes
            or entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
            for entry in entries
        ):
            raise SpreadsheetLimitError("XLSX 条目过大或使用了不支持的压缩方式")

        actual_total = 0
        for entry in entries:
            probe = copy(entry)
            probe.file_size += 1
            actual = 0
            try:
                with archive.open(probe) as stream:
                    while chunk := stream.read(65536):
                        actual += len(chunk)
                        actual_total += len(chunk)
                        if (
                            actual > entry.file_size
                            or actual > settings.excel_zip_max_entry_bytes
                            or actual_total > settings.excel_zip_max_total_bytes
                        ):
                            raise SpreadsheetLimitError("XLSX 实际展开大小超过限制")
            except (OSError, RuntimeError, zipfile.BadZipFile) as exc:
                raise SpreadsheetFormatError(f"XLSX 条目读取失败: {exc}") from exc
            if actual != entry.file_size:
                raise SpreadsheetFormatError("XLSX 条目声明大小与实际大小不一致")


def _normalized_names(archive: zipfile.ZipFile) -> dict[str, str]:
    return {
        info.filename.replace("\\", "/").lower(): info.filename
        for info in archive.infolist()
    }


def _read_text(archive: zipfile.ZipFile, name: str) -> str:
    return archive.read(name).decode("utf-8", errors="replace")


def _package_references_shared_strings(
    archive: zipfile.ZipFile, names: dict[str, str]
) -> bool:
    content_types = names.get("[content_types].xml")
    if content_types and "sharedstrings.xml" in _read_text(archive, content_types).lower():
        return True
    rels = names.get("xl/_rels/workbook.xml.rels")
    return bool(rels and "sharedstrings" in _read_text(archive, rels).lower())


def _worksheets_use_shared_strings(
    archive: zipfile.ZipFile, names: dict[str, str]
) -> bool:
    for normalized, actual in names.items():
        if (
            normalized.startswith("xl/worksheets/")
            and normalized.endswith(".xml")
            and re.search(r'\bt="s"', _read_text(archive, actual))
        ):
            return True
    return False


def _declares_canonical_shared_strings(
    archive: zipfile.ZipFile, names: dict[str, str]
) -> bool:
    content_types = names.get("[content_types].xml")
    if content_types:
        text = _read_text(archive, content_types).lower()
        if 'partname="/xl/sharedstrings.xml"' in text:
            return True
    rels = names.get("xl/_rels/workbook.xml.rels")
    if rels:
        text = _read_text(archive, rels).lower()
        if 'target="sharedstrings.xml"' in text or 'target="/xl/sharedstrings.xml"' in text:
            return True
    return False


def _sqref_unreadable(element: str) -> bool:
    match = _SQREF_ATTR_RE.search(element)
    if match is None:
        return False
    from openpyxl.worksheet.cell_range import MultiCellRange

    try:
        MultiCellRange(match.group(1))
    except Exception:  # noqa: BLE001 - mirrors openpyxl's range converter
        return True
    return False


def _rewrite_zip(
    source: str,
    destination: str,
    *,
    replacements: dict[str, bytes],
    renames: dict[str, str],
    removals: set[str],
) -> None:
    with zipfile.ZipFile(source) as zin, zipfile.ZipFile(
        destination, "w", compression=zipfile.ZIP_DEFLATED
    ) as zout:
        for info in zin.infolist():
            normalized = info.filename.replace("\\", "/")
            if normalized in removals:
                continue
            target = renames.get(normalized, normalized)
            target_info = zipfile.ZipInfo(
                target, date_time=info.date_time
            )
            target_info.compress_type = info.compress_type
            target_info.external_attr = info.external_attr
            target_info.create_system = info.create_system
            if normalized in replacements:
                zout.writestr(target_info, replacements[normalized])
                continue
            with zin.open(info) as src, zout.open(target_info, "w") as dst:
                shutil.copyfileobj(src, dst, length=1024 * 1024)


def repair_xlsx_package(
    file_path: str, temp_dir: str
) -> tuple[str | None, list[str]]:
    """修复常见的非标准 XLSX 打包问题；无需修复时返回 None。"""
    replacements: dict[str, bytes] = {}
    renames: dict[str, str] = {}
    removals: set[str] = set()
    repairs: list[str] = []

    with zipfile.ZipFile(file_path) as archive:
        names = _normalized_names(archive)
        shared_strings_entry = next(
            (
                (normalized, actual)
                for normalized, actual in names.items()
                if normalized.endswith("sharedstrings.xml")
            ),
            None,
        )
        if (
            shared_strings_entry
            and shared_strings_entry[1].replace("\\", "/") != _SST_PATH
            and _declares_canonical_shared_strings(archive, names)
        ):
            renames[shared_strings_entry[0]] = _SST_PATH
            repairs.append("shared_strings_path")
        elif (
            shared_strings_entry is None
            and _package_references_shared_strings(archive, names)
            and not _worksheets_use_shared_strings(archive, names)
        ):
            content_types = names.get("[content_types].xml")
            if content_types:
                replacements[content_types] = _SST_OVERRIDE_RE.sub(
                    "", _read_text(archive, content_types)
                ).encode("utf-8")
            rels = names.get("xl/_rels/workbook.xml.rels")
            if rels:
                replacements[rels] = _SST_REL_RE.sub(
                    "", _read_text(archive, rels)
                ).encode("utf-8")
            repairs.append("phantom_shared_strings_reference")

        for normalized, actual in names.items():
            if not (
                normalized.startswith("xl/worksheets/")
                and normalized.endswith(".xml")
            ):
                continue
            xml = _read_text(archive, actual)
            updated = _SQREF_ELEMENT_RE.sub(
                lambda match: "" if _sqref_unreadable(match.group(0)) else match.group(0),
                xml,
            )
            if updated != xml:
                replacements[actual] = updated.encode("utf-8")
                repairs.append("unreadable_range")

        styles = names.get("xl/styles.xml")
        if styles:
            raw = archive.read(styles)
            block = _FILLS_BLOCK_RE.search(raw)
            if block:
                fixed_count = 0

                def fix_fill(match: re.Match[bytes]) -> bytes:
                    nonlocal fixed_count
                    if _WELL_FORMED_FILL_RE.match(match.group(0)):
                        return match.group(0)
                    fixed_count += 1
                    return _REPLACEMENT_FILL

                patched_block = _FILL_ELEMENT_RE.sub(fix_fill, block.group(0))
                if fixed_count:
                    replacements[styles] = (
                        raw[:block.start()] + patched_block + raw[block.end():]
                    )
                    repairs.append("malformed_style_fill")

    if not repairs:
        return None, []

    repaired_path = os.path.join(temp_dir, "repaired.xlsx")
    _rewrite_zip(
        file_path,
        repaired_path,
        replacements=replacements,
        renames=renames,
        removals=removals,
    )
    validate_xlsx_archive(repaired_path)
    return repaired_path, sorted(set(repairs))


def _find_soffice() -> str | None:
    configured = os.environ.get("LIBREOFFICE_PATH")
    if configured and os.path.isfile(configured):
        return configured
    found = shutil.which("soffice")
    if found:
        return found
    for candidate in (
        "/usr/bin/soffice",
        "/usr/lib/libreoffice/program/soffice",
        "/opt/libreoffice/program/soffice",
        "/Applications/LibreOffice.app/Contents/MacOS/soffice",
    ):
        if os.path.isfile(candidate):
            return candidate
    return None


def _run_office_command(
    command: list[str], timeout: int, env: dict[str, str]
) -> subprocess.CompletedProcess:
    process = subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        start_new_session=True,
    )
    try:
        stdout, stderr = process.communicate(timeout=timeout)
        return subprocess.CompletedProcess(command, process.returncode, stdout, stderr)
    except subprocess.TimeoutExpired as exc:
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except OSError:
            pass
        try:
            process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except OSError:
                pass
            process.wait(timeout=1)
        if process.stdout:
            process.stdout.close()
        if process.stderr:
            process.stderr.close()
        raise SpreadsheetFormatError(
            f"LibreOffice Excel 转换超时（{timeout} 秒）"
        ) from exc


def convert_with_libreoffice(
    file_path: str,
    detected_format: str,
    temp_dir: str,
    settings: Settings | None = None,
) -> str | None:
    """仅对标准 xls/xlsx 容器做受限回退转换，不接收 `.et`。"""
    settings = settings or get_settings()
    if not settings.excel_libreoffice_fallback_enabled:
        return None
    if detected_format not in ("xls", "xlsx"):
        return None
    soffice = _find_soffice()
    if not soffice:
        return None

    work_dir = tempfile.mkdtemp(prefix="convert-", dir=temp_dir)
    profile_dir = tempfile.mkdtemp(prefix="profile-", dir=temp_dir)
    source = os.path.join(work_dir, f"source.{detected_format}")
    shutil.copyfile(file_path, source)
    output_dir = os.path.join(work_dir, "out")
    os.makedirs(output_dir)
    env = {
        key: os.environ[key]
        for key in ("PATH", "LANG", "LC_ALL", "TZ", "OPENSSL_armcap")
        if key in os.environ
    }
    env.update(
        HOME=profile_dir,
        TMPDIR=profile_dir,
        XDG_CACHE_HOME=profile_dir,
        XDG_CONFIG_HOME=profile_dir,
    )
    command = [
        soffice,
        "--headless",
        f"-env:UserInstallation={Path(profile_dir).as_uri()}",
        "--convert-to",
        "xlsx",
        "--outdir",
        output_dir,
        source,
    ]
    try:
        result = _run_office_command(
            command,
            settings.excel_libreoffice_timeout_seconds,
            env,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    candidates = sorted(Path(output_dir).glob("*.xlsx"))
    if not candidates:
        return None
    converted = str(candidates[0])
    if os.path.getsize(converted) > settings.excel_libreoffice_max_output_bytes:
        raise SpreadsheetLimitError("LibreOffice 转换产物超过大小限制")
    validate_xlsx_archive(converted, settings)
    return converted


@contextmanager
def prepare_spreadsheet(
    file_path: str, requested_format: str
) -> Iterator[PreparedSpreadsheet]:
    """识别真实格式、校验压缩包并在必要时生成临时修复副本。"""
    settings = get_settings()
    requested = requested_format.lower().strip(".")
    if requested not in ("xls", "xlsx"):
        raise SpreadsheetFormatError(f"不支持的 Excel 扩展名: {requested}")

    detected = detect_spreadsheet_format(file_path)
    if detected is None:
        raise SpreadsheetFormatError("无法识别文件内容，可能已损坏、加密或并非 Excel")

    with tempfile.TemporaryDirectory(prefix="artoo-excel-") as temp_dir:
        prepared = PreparedSpreadsheet(
            path=file_path,
            detected_format=detected,
            original_detected_format=detected,
            requested_format=requested,
            temp_dir=temp_dir,
            repairs=[],
        )
        if detected == "xlsx":
            validate_xlsx_archive(file_path, settings)
            repaired, repairs = repair_xlsx_package(file_path, temp_dir)
            if repaired:
                prepared.path = repaired
                prepared.repairs = repairs
        yield prepared
