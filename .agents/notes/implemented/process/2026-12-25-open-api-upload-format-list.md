# Agent Note: Open API upload format inventory

Status: implemented

## Problem

The Open API guide listed upload formats that differed from the server's shared
upload whitelist. `.doc` had been accepted by knowledge-base and session uploads
since the legacy Word loader landed, but the format line still omitted it. The
format inventory was maintained by hand, so documentation drifted again when
document-OCR formats were added.

Listing a format as "supported" also conflated upload admission with successful
ingestion. Some formats need a deployed parser or provider, and a 201 or 202
upload response cannot promise that asynchronous processing will succeed.

## Decision

The Open API format lists in the knowledge-base upload section, the session file
upload section, and the changelog derive their inventory from the shared
`_ALLOWED_EXTENSIONS` set in `backend/app/api/document.py`. The manual names the
extension for every accepted input and states the service prerequisite where
parsing is not built in.

Upload admission is documented separately from parseability. `.doc` uses
LibreOffice and requires `soffice`; the default backend image installs it.
OpenDocument, HTML/MHTML, EPUB, and OFD use `DocumentOCRLoader` and require a
configured document-capable OCR provider (AnyOCR today). Audio formats require
ASR. Without those prerequisites, the request still passes admission and the
asynchronous document or session-file processing fails.

## Alternatives considered

**Keep the format list duplicated in each API section.** Rejected because
hand-maintained copies already drifted from the backend whitelist; a shared
inventory and explicit prerequisite notes make future updates auditable.

**Call every accepted extension "supported" without qualification.** Rejected
because callers would interpret a successful upload as a promise that parsing
will complete, which is false for formats that depend on deployment services.

**Remove provider-dependent formats from the upload whitelist.** Rejected
because the upload contract is intentionally asynchronous and already accepts
formats that require ASR or OCR configuration; changing admission would break
existing callers and deployments.

## Consequences

Third-party integrators can discover `.doc` and the document-OCR formats from
the Open API guide and understand why an accepted upload may later fail. The
guide must be updated whenever `_ALLOWED_EXTENSIONS` changes or a format gains
or loses a parsing prerequisite.

No request fields, response fields, status codes, or upload validation change.
The documentation records the existing admission behavior and adds the
prerequisite boundary without changing runtime behavior.

## Testing

Verified the guide's format inventories against `_ALLOWED_EXTENSIONS` in
`backend/app/api/document.py`, the shared session validator in
`backend/app/api/session_upload.py`, the `SUPPORTED_TYPES` map and loader factory
in `backend/app/pipeline/loader.py`, and the provider capability in
`backend/app/pipeline/ocr/providers/anyocr.py`. Ran `git diff --check` and
checked relative Markdown links in the changed documents. No runtime tests were
required because this change edits documentation and Agent Notes only.
