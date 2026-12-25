# Agent Note: AnyOCR MinerU v1 provider

Status: implemented

## Problem

The OCR provider registry already supported a self-hosted MinerU endpoint, but
that adapter spoke the older synchronous `/file_parse` contract. AnyOCR exposes
the MinerU 4.0.12 public API, whose task lifecycle is asynchronous and uses
quality tiers, page ranges, and file-backed result artifacts. Treating it as
another legacy MinerU endpoint loses contract errors and can silently use the
wrong quality tier.

## Decision

Add a distinct `anyocr` OCR provider, registered through the existing provider
registry, that targets the AnyOCR `/v1` base URL. The legacy `mineru` provider
must remain unchanged for existing deployments.

The adapter uses the single-file Tasks flow from the public contract:
`POST /v1/tasks` with multipart `files`, explicit `output_formats=markdown`,
poll `GET /v1/tasks/{task_id}` until a terminal state, then call
`GET /v1/tasks/{task_id}/result?response_format=json`. It accepts inline
Markdown from `content`, and when that is empty downloads the referenced
`output_files.markdown.file_id` through the public Files API. Cross-origin
download redirects are followed without forwarding Artoo's bearer token.
Partial task results are treated as valid when the selected file completed;
failed and canceled tasks raise an explicit OCR error.

AnyOCR is declared as a whole-document, page-aligned provider rather than a
per-image OCR engine. PDF page selections are encoded as the contract's
`page_range` query parameter instead of being rendered and submitted as
independent jobs. When the active provider is page-aligned, the pipeline sends
the original source once and maps the returned Markdown onto matching page
slots. The provider also declares native-document inputs (`txt`, `csv`,
Office/OpenDocument, HTML/MHTML, EPUB, and OFD) so those files can reach the
capability through the existing loader and upload contracts.

Provider configuration stays inside the existing `extra_config` JSON. Supported
keys are `tier` (`flash`, `basic`, `balanced`, `standard`), `ocr_mode`
(`auto`, `txt`, `ocr`), and the polling interval. The configured tier is sent
verbatim and is never downgraded by Artoo; no VLM endpoint or provider fields
are added to the public Artoo request surface. Invalid configuration is
rejected while creating or updating an OCR config.

## Alternatives considered

**Extend the existing `mineru` provider to detect v1 versus legacy endpoints.**
Rejected because protocol detection would hide configuration mistakes and
would couple two incompatible API lifecycles into one provider.

**Always download the ZIP artifact and parse it locally.**
Rejected because Artoo only needs Markdown for indexing, and the Tasks result
contract exposes Markdown directly. ZIP extraction would add unnecessary
duplicate parsing and artifact handling.

**Request only the server default tier and ignore tier configuration.**
Rejected because deployments expose different tiers, and silently changing a
caller's requested quality would make failures and output differences hard to
diagnose.

## Consequences

The existing OCR service UI lists AnyOCR automatically through the provider
registry and supports the service base URL, API key, and timeout. Optional
`tier`, `ocr_mode`, and polling settings are stored in `extra_config` through
the OCR configuration API. Existing MinerU, PaddleOCR, and VL configurations
keep their current behavior.

Artoo now depends on the v1 task polling and result-file semantics of AnyOCR.
Task creation is not retried or treated as idempotent, and polling is bounded by
the configured service timeout. A task that times out is reported as a failed
OCR call; it is not assumed to have been canceled server-side.

## Testing

`backend/tests/test_anyocr_provider.py` verifies the multipart task request and
query parameters, queued-to-completed polling, inline Markdown, Markdown file
download fallback, explicit failed-task errors, tier/mode config validation,
page-range forwarding, and provider registration.
