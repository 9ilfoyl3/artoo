# Agent Note: User-scoped AIO sandbox and artifact delivery

Status: implemented

## Problem

Artoo can retrieve evidence and write an answer, but it cannot execute file work,
produce Office deliverables, or keep a durable download handle for the result.
Local execution inside the API process would couple model-generated commands to
the control plane and break the existing per-user session isolation.

## Decision

Artoo keeps its existing FastAPI/ReAct runtime and adds an optional user-scoped
AIO execution surface. `sandbox-manager` owns the Docker daemon, creates one
container per `(tenant_id, subject_id)`, mounts only that owner's workspace, and
routes each execution to a session-specific `work/uploads/outputs` directory.
Idle containers are reclaimed while workspaces remain on the host volume.
`bash` starts in `work`; final deliverables are written to the sibling
`../outputs` directory and presented to the API-root-relative `outputs/<name>`
path. A `work/outputs` directory is not a delivery directory: tool descriptions
call out the distinction and a missing presentation path returns an error that
states both the required write location and publication path.

The Agent exposes one workspace capability, `bash`, and one delivery capability,
`present_files`. `bash` streams stdout/stderr through the existing
`tool_progress` SSE lifecycle and persists execution events. `present_files`
accepts only the current session's `outputs` directory, writes bytes to
MinIO/S3, and creates immutable `Artifact`/`ArtifactVersion` rows. The frontend
downloads through an authenticated API request and renders an artifact card.

The derived `artoo-aio` image adds pinned `python-docx`, Noto CJK font
coverage, and LibreOffice Writer/Calc/Draw/Impress with its GTK UI and UNO
bindings to the official AIO base so scripts can preview and inspect generated
deliverables in the sandbox's existing virtual display.
An Agent request warms the owner container asynchronously before the first
model round, with an owner-level lock shared by `warm` and `exec`. The first
`bash` therefore normally runs against an already started container.

## Prompt and loop hardening

The system prompt is assembled as ordered, independently replaceable sections
(`preamble`, `rules`, `evidence`, `execution`, optional tool guidance,
knowledge bases, tools, skills, web search, runtime, and user customization),
following Pi's sectioned prompt layout. Evidence and sandbox instructions are
generated from the tools actually registered: `read_attachment` is mentioned
only when the current message has an attachment, and sandbox guidance appears
only when `bash` or `present_files` is available. A short execution-discipline
section tells the model to plan once, avoid re-litigating established tool
facts, and keep reasoning focused on the next action instead of repeating
conclusions. The prompt remains domain-neutral rather than embedding legal,
drafting, or other specialized workflows. When a formal document is requested,
the sandbox guidance prefers an editable DOCX generated with `python-docx`
unless the user explicitly asks for TXT, Markdown, PDF, or another format, and
requires real-environment verification before `present_files`. The generic
verification contract, output spill behavior, and progress coalescing are
specified in
[Script-first sandbox verification and bounded output evidence](2026-12-29-script-first-sandbox-verification.md).
Image-capable tool result transport and its configuration boundary are
specified in
[Tool-result image input for vision-capable models](2026-12-29-tool-result-image-input.md).

When a provider returns `finish_reason=length`, truncated tool calls are never
executed; each receives a failed tool result so the model can re-issue a
smaller call. A truncated plain-text answer gets at most one bounded
continuation when another loop iteration is available. If output is still
truncated, or no content was produced, the engine emits `LLM_OUTPUT_LIMIT`,
ends the turn with `finish_reason=length`, preserves any partial prefix, and
marks the result degraded. The model configuration is not changed: an explicit
`max_output_tokens` still wins, while an unset value falls back to a bounded
default `max_tokens` on the request so providers return `length` instead of
streaming reasoning indefinitely.

## Alternatives considered

**Kubernetes sandbox controller plus gVisor.** This gives stronger isolation
and scheduling, but adds a cluster control plane, runtime installation and
operational cost beyond the current single-host Compose deployment. The
`SandboxRuntime` seam keeps this as a later adapter.

**Treat the full AIO all-in-one stack as a security boundary.** AIO is the
product image and tool carrier, not a hardened isolation guarantee. The first
version keeps user boundaries in the owner-scoped container and workspace mount;
prompt instructions are not a security boundary.

**Expose many file and Office tools.** A large tool surface would duplicate
shell, file and Office behavior already present in the AIO image. `bash` keeps
the model-facing interface small while skills and Office commands live in the
sandbox; `present_files` remains explicit because publishing changes ownership,
storage and retention semantics.

## Consequences

The existing retrieval/chat path remains unchanged because `SANDBOX_ENABLED`
defaults to false. Enabling sandbox adds a `sandbox-manager` process with access
to the Docker socket, an official AIO container per active owner, one workspace
per session, and an authenticated artifact API. Container loss is recoverable
from the persisted owner mapping and workspace, while the final artifact stays
available after the container is recycled.

The manager does not provide kernel isolation, multi-host scheduling, or a
complete interactive terminal. User-facing server-side Office preview rendering
is deferred; the sandbox contains native application preview and API
capabilities for agent verification, while publication and download remain the
delivery path.

Sandbox tools are registered as infrastructure capabilities when
`SANDBOX_ENABLED=true`, independent of a preset's retrieval-tool whitelist. If
the flag is false, neither tool is registered and the prompt does not advertise
them; the runtime log records the effective flag and tool list for diagnosis.

## Testing

The implemented surface is verified with `sandbox-manager/tests` and the backend
sandbox/Ollama/Agent-loop tests. A real environment E2E used the official AIO
image, real Ollama model, real PostgreSQL/MinIO, real sandbox-manager, and real
frontend: `bash` generated a DOCX in the AIO container, `present_files` published
it, the download API and browser download returned the same SHA-256, and the
frontend displayed the artifact card. Deleting the AIO container and re-running
`bash` recreated the container while preserving the session workspace.

A three-trial real Docker benchmark measured median first-`bash` latency of
1458 ms on a cold official AIO image, 528 ms on the derived image without
prewarm, and 203 ms on the prewarmed derived image. Warm creation itself took a
median of 310 ms and is performed in the background while the LLM is running.

Prompt-section and `length` regression tests cover partial continuation,
truncated-tool rejection, explicit output-limit termination, and the final
iteration budget. A real local chat request through the running backend
confirmed that `bash` and `present_files` are registered when the flag is
enabled, executed `bash` against the session workspace, and published a file
through `present_files`.
