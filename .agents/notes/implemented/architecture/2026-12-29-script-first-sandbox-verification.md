# Agent Note: Script-first sandbox verification and bounded output evidence

Status: implemented

## Problem

Models can generate a plausible-looking file and then verify their own structural
assumptions instead of observing the real result. A staged DOCX incident
reported four pages after counting malformed page-break elements, while the
rendered file had three pages and split copies across page boundaries. The
sandbox also truncated large command output without retaining the full log, so
important evidence could disappear, and forwarded each output line as a
separate progress event.

## Decision

The sandbox is the complete execution environment, not a collection of
format-specific validation tools. The derived `artoo-aio` image adds LibreOffice
Writer/Calc/Draw/Impress with its native GTK UI, the `python3-uno` bindings,
and Noto CJK fonts while retaining pinned `python-docx`, PyMuPDF,
`openpyxl`, and `python-pptx`. Models may write ordinary scripts that use those
capabilities directly.

The official AIO base already provides a virtual display, window tools, and
ImageMagick screenshot capture. A script can therefore open the native
application and capture its visible pages. It can alternatively connect to a
LibreOffice UNO listener and query the loaded document model, paragraph and
table content, view cursor/page position, and rendered layout state. Exporting
PDF, PNG, or another representation is optional when a check needs that
representation; it is not a mandatory preview step.

The system prompt applies to every generated or modified file or artifact, not
only Office documents. It requires verification in the real execution
environment before delivery, based on observed behavior, execution results, or
rendered/inspected output rather than source-only counting or a self-reported
success summary. It asks the model to prefer the native application's preview
or model/API when that exposes the needed state, without adding an export or
conversion step merely to inspect it. A single script or command creates or
changes the result, validates it, and prints a concise outcome. Verbose
intermediate logs stay in workspace files. If the current model can inspect
image inputs and the environment can produce screenshots or rendered previews,
the prompt allows visual inspection; otherwise it directs the model to the
strongest available programmatic check. `present_files` remains responsible
only for publishing session outputs and is not turned into a content validator.

`SandboxBashTool` keeps a bounded head/tail view for the model. When combined
stdout/stderr exceeds the model view limit, it writes the complete output to
`.artoo/logs/bash/<utc>-<call-id>.log` in the session work directory through the
sandbox-manager work-file endpoint, appends the readable path to the tool
result, and returns the same `full_output_path` in result metadata. A failed
spill does not alter the command exit code; the result carries
`full_output_error` instead. Logs stay outside `outputs`, survive container
recycling with the workspace, and can be inspected by a later `bash` call.

Live stdout/stderr progress is buffered independently per stream and emitted
after 250 ms or 2,000 pending characters, with an unconditional final flush.
Each emitted chunk remains capped at 4,000 characters. Coalescing applies only
to `tool_progress`; the full persisted log and final model-facing result are
unchanged.

This extends the execution surface defined in
[User-scoped AIO sandbox and artifact delivery](2026-12-25-user-scoped-aio-sandbox.md).

## Alternatives considered

**Add a dedicated document-rendering validator tool.** Rejected because it
would add a format-specific model API, duplicate capabilities already present
in the sandbox, and encourage the model to treat a platform-provided verdict as
the only validation workflow. A general script can use the same real renderer
and interpreter for DOCX, spreadsheets, slides, code, and future artifact types.

**Make `present_files` execute a verification policy before publishing.**
Rejected because publication owns identity, storage, and delivery semantics,
while acceptable checks depend on the user's request and artifact domain. A
hard gate would need a second schema for every artifact type. The prompt owns
the requested quality workflow; publication remains predictable.

**Rely on prompt guidance without changing the image.** Rejected because a
model cannot render or inspect a real deliverable when the corresponding tools
are absent, and runtime package installation makes execution depend on network
availability and mutable versions.

**Make PDF the canonical preview format.** Rejected because conversion adds a
second artifact and processing step when the native application can already
show the document or expose its model and layout state. PDF or raster export
remains a useful option for a particular check, but the sandbox does not force
it as the observation medium.

**Return the entire command output to the model.** Rejected because verbose
XML, compiler, or renderer output consumes context and still does not preserve
evidence beyond the request. A bounded view plus a stable workspace path keeps
the ordinary context small while retaining full output on demand.

## Consequences

The model-facing `bash` contract gains `truncated`, `full_output_path`, and
`full_output_error`; existing callers that read only stdout/stderr and exit
semantics remain compatible. Full logs consume workspace disk and are not
publishable artifacts unless a later step explicitly copies them into
`outputs`.

The derived sandbox image is larger because it contains Office components.
This cost is paid at image build/pull time rather than per task, and production
still pins the base and derived image digests.

Verification remains a model workflow selected through prompt guidance, not a
proof enforced by the backend. The prompt improves the observable evidence
available to the model, but a model can still choose a weak check or misreport
its conclusion. Visual inspection is conditional on the model and tool loop
actually exposing image inputs; the prompt does not claim that capability when
it is absent.

## Testing

Backend tests cover bounded output retention, full-output spill to the session
workspace, spill-failure metadata, and coalescing many streamed chunks into at
most two progress events. Prompt regression tests assert the generic
generate/modify verification rule, real-environment requirement, conditional
visual inspection, and publication guard. Sandbox-manager tests cover the
work-file endpoint, persistence under `work`, and traversal rejection.

The derived image was built and run with real LibreOffice 7.3.7,
`python3-uno`, and 98 Chinese font entries. In the base virtual display, a
generated DOCX opened in a LibreOffice window and was captured as a 1280×1024
PNG screenshot. A second UNO API check loaded a three-page DOCX and reported
three pages, five paragraph/text elements, and its text content without
creating an intermediate PDF.
