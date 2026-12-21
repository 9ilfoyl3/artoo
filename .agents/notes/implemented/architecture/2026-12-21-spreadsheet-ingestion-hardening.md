# Agent Note: Spreadsheet ingestion hardening

Status: implemented

## Problem

Production XLS and XLSX files come from different Excel and WPS versions and
often contain nonstandard OOXML packaging, merged cells, display-formatted
percentages, formulas without cached results, ambiguous headers, or large
sparse dimensions. The original Excel loader selected a parser by extension,
materialized every row before chunking, always consumed the first row as a
header, and produced parent chunks without row-level children or source
locations.

## Decision

Excel ingestion uses a dedicated preflight and streaming pipeline. File content
selects the real XLS/XLSX container. OLE magic is checked before ZIP signatures
because WPS `.xls` files can contain an embedded theme ZIP. XLSX archives are
checked for entry count,
directory size, declared size, compression method, and actual expanded size
before openpyxl reads them; the ZIP end directory is located from the file
tail, including files larger than the 64 KiB search window. Common packaging
defects are repaired into a
temporary copy: misplaced shared strings, phantom shared-string references,
invalid validation ranges, and malformed style fills.
Archive defaults retain WeKnora's 8192 entries, 4 MiB central directory,
256 MiB total expanded data, and 128 MiB converted output. Artoo raises the
per-entry default to 128 MiB because it streams worksheets instead of
materializing the whole sheet, while the total expanded-data limit remains
unchanged. Validation checks both declared sizes and actual decompression,
probing one byte beyond each declared entry size. Before openpyxl streams rows,
a streaming OOXML scan derives the last
row and column that actually contain a value, formula, inline string, or merged
range. Style-only rows outside that effective range are not visited, which
handles files formatted across an entire Excel column.

Native readers stream rows. `openpyxl` uses `read_only` mode and `xlrd` reads
legacy BIFF. Both normalize text, numbers, dates, booleans, errors, and common
percentage display formats. Merged ranges are resolved into effective cell
values with per-range and per-sheet expansion budgets. WPS `DISPIMG` and Office
`IMAGE` function text is excluded from indexed content. Formulas are never
executed; missing cached values are counted in document metadata.
`xlrd` is imported only when the legacy reader is opened, so an XLSX upload
does not fail when the optional legacy dependency is missing in a worker
environment.

Header handling defaults to conservative `auto`: a row is consumed as a header
only when it has strong structural evidence. Non-year numbers and dates prevent
a row from being treated as a header, so mixed-type data rows remain intact.
Uncertain first rows remain data with stable `A/B/C` labels.
`EXCEL_HEADER_MODE` can force `first_row` or `none`. Explicit headers are made
unique, blank labels fall back to column letters, and rows before a detected
header remain searchable as preamble chunks.

Excel output is a list of `PreChunkGroup` values. Each parent contains a header
and contiguous rows; each child contains the same header and one row. Children
carry sheet name, row number, header row, header mode, and section. The
knowledge-base persistence path stores this under chunk metadata
`spreadsheet`. Session chunks continue to store parent and child content only.
The generic absolute-size guard propagates source metadata when it splits a
child; when it re-splits a parent, derived children retain that parent's sheet
and row-range locator.

The loader enforces configurable budgets for sheets, scanned rows, cells,
per-cell characters, merged expansion, output characters, archive expansion,
and elapsed row iteration. Exceeding a budget fails the document explicitly.
Native parser failures may use a temporary LibreOffice conversion only when
the input is still recognizable as XLS/XLSX. `.et` remains outside the upload
allowlist and converter contract.

CSV keeps its existing `pre_chunked` path. Other document types continue to use
their existing loader and chunker paths.

## Alternatives considered

**Read each sheet into pandas and process a DataFrame.** Rejected because it
materializes the full sheet and adds type-coercion and memory behavior that
conflicts with Artoo's streaming and storage-safety goals.

**Convert every workbook to XLSX with LibreOffice.** Rejected because normal
files should not pay subprocess latency or depend on a spreadsheet engine.
LibreOffice is limited to a temporary fallback for nonstandard XLS/XLSX input.

**Load the full openpyxl workbook to discover merged cells and styles.**
Rejected because it defeats read-only streaming. Merge ranges are read directly
from OOXML while rows remain streamed.

**Replace the shared `TableChunker` and route CSV through the new structure.**
Rejected because CSV already has stable loader and retrieval behavior, and the
spreadsheet change does not need to alter that contract.

## Consequences

XLS and XLSX output becomes more reliable for real exported workbooks and gains
row-level retrieval chunks and spreadsheet locations. Existing `.xlsx`
documents can produce different text, parent/child mapping, and metadata, so
deployments that rely on old first-row header behavior should set
`EXCEL_HEADER_MODE=first_row` and rebuild indexes when appropriate.

Formula values depend on caches written by the producing application. The
loader does not calculate formulas. Workbook styling is not preserved in
indexed text. Large or hostile workbooks fail through explicit budget errors
instead of being truncated.

The backend image installs `libreoffice-calc` for the XLS/XLSX fallback.
Disabling `EXCEL_LIBREOFFICE_FALLBACK_ENABLED` keeps native XLS/XLSX parsing
available without conversion.
Workers that process native `.xls` files must install `xlrd`; otherwise the
loader reports that dependency gap explicitly or uses the enabled LibreOffice
fallback. XLSX remains available with `openpyxl` alone.

CSV, PDF, Word, PowerPoint, image, and audio pipelines retain their existing
chunking contracts.

## Testing

`backend/tests/test_excel_loaders.py` covers a real BIFF workbook with merged
cells, percentages, dates, booleans, and multiple rows; XLSX parent/child
mapping and row metadata; conservative header detection; duplicate and empty
header labels; percentage display; formula-cache warnings; three XLSX packaging
repairs; content-over-extension detection; ZIP and row budgets; corrupt input;
LibreOffice fallback limits; and CSV compatibility.

`backend/tests/test_weknora_excel_compat.py` ports the relevant WeKnora Excel
behavior cases: unreadable validation and scenario ranges, shared-string path
variants, merged literal values, WPS image functions, chartsheets, type and
literal preservation, percentage format sections, merged percentage scale, and
workbook lifetime. `.et` is intentionally outside this compatibility target.
The loader tests also block `xlrd` imports to verify that XLSX succeeds without
it and that native XLS failure is explicit when fallback is disabled.
Regression cases cover a large XLSX whose ZIP end directory is beyond the
first 64 KiB and a WPS-style OLE XLS containing an embedded ZIP signature.
Another regression adds style-only rows beyond the used range to verify that
effective dimensions and row budgets use real content rather than the inflated
worksheet dimension.
Archive tests pin the retained WeKnora bounds and 128 MiB streaming entry
default, and verify that a ZIP central directory underreporting an entry size
is rejected.

Existing empty-document, session-upload, and document-loader tests continue to
run against their unchanged paths.
