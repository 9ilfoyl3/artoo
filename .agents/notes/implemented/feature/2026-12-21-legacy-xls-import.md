# Agent Note: Legacy XLS spreadsheet import

Status: implemented

## Problem

Legacy Excel workbooks commonly use the binary `.xls` format, but Artoo's
upload whitelist and loader factory admitted only `.xlsx`. Users therefore
could not import common spreadsheets even though the downstream chunking and
retrieval pipeline already operates on sheet-aware Markdown tables.

## Decision

Artoo treats `.xls` as a first-class spreadsheet format across knowledge-base
and session uploads, browser file pickers, the loader factory, raw-file MIME
handling, and spreadsheet ingestion.

`XlsLoader` is the `.xls` entry point. The shared preflight detects the actual
container, selects `xlrd` or `openpyxl`, and uses LibreOffice only as a bounded
fallback for a nonstandard workbook. Both formats emit sheet-aware Markdown,
parent/child chunks, and spreadsheet metadata. Header handling, repair,
resource limits, and fallback rules are owned by the linked architecture note.

The later ingestion-hardening decision is recorded in
[Spreadsheet ingestion hardening](../architecture/2026-12-21-spreadsheet-ingestion-hardening.md).

## Alternatives considered

**Convert XLS to XLSX with LibreOffice before loading.** Rejected because it
adds a subprocess, temporary files, latency, and a spreadsheet engine
dependency to every legacy upload. Direct reading keeps the loader synchronous
and self-contained.

**Read XLS with the existing openpyxl loader.** Rejected because openpyxl does
not parse the legacy binary BIFF container.

**Use pandas as the spreadsheet abstraction.** Rejected because it still
delegates XLS reading to `xlrd` while adding dataframe semantics and an extra
abstraction around a small amount of row iteration.

## Consequences

Users can upload and index `.xls` files through the same knowledge-base and
session paths as `.xlsx`, with consistent table chunking and retrieval shape.
The original workbook remains the stored source. A temporary converted copy
may be created for parsing when a bounded fallback is needed.

`xlrd` returns stored cell values rather than recalculating formulas. Workbook
styling is not preserved in indexed text, and password-protected or corrupt
files fail through the normal document parsing error path. The backend image
must include `xlrd`, declared in `backend/requirements.txt`.

## Testing

`backend/tests/test_excel_loaders.py` covers a real BIFF workbook containing
merged cells, percentages, dates, booleans, and multiple data rows;
case-insensitive loader selection; corrupt-file handling; content-over-extension
selection; and an XLSX regression through the shared Excel loader. The session
upload API test also verifies that case-insensitive `.xls` extension validation
accepts the format.
