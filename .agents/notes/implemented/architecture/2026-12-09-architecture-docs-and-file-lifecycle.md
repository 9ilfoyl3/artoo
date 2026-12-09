# Agent Note: Architecture documentation and file lifecycle baseline

Status: implemented

## Problem

Artoo's current architecture knowledge was split across README summaries, code
comments, change-specific `.kiro/specs`, and Agent Notes. The root README also
linked to `ARCHITECTURE.md` and `ARCHITECTURE_EN.md`, but neither file existed.
After the per-KB fair ingestion scheduler landed, there was no single current
document describing the file lifecycle from admission through queueing,
processing, retry, side effects, and deletion. Maintainers had to infer which
design statements were shipped behavior and which were proposals.

## Decision

Add a bilingual current architecture entry point:

- `ARCHITECTURE.md`
- `ARCHITECTURE_EN.md`

The entry point owns the current system map, runtime topology, layer
boundaries, data ownership, consistency rules, known limitations, and document
authority rules. It links to the Open API, deployment manuals, Agent Notes, and
change workspaces.

Add a separate bilingual lifecycle design:

- `docs/architecture/file-processing-lifecycle.zh.md`
- `docs/architecture/file-processing-lifecycle.en.md`

The lifecycle document owns formal document and session attachment admission,
state machines, formal fast and slow lanes, per-KB and per-session fair
scheduling, session and tenant in-flight caps, the dedicated Session Worker
process, lease and PEL recovery, DLQ behavior, Worker execution, processing
stages, progress, retry/cancel/delete, summary and graph side lanes,
cross-store consistency, capacity limits, observability, and testing
boundaries.

Treat `.kiro/specs` as change workspaces and historical design input, not as the
sole authority for current runtime behavior. Shipped behavior is established by
code together with the current architecture documents and implemented Agent
Notes. Update the README and README_EN documentation tables to point at the new
documents.

## Alternatives considered

**Keep `.kiro/specs` as the primary architecture documentation.** Rejected
because those files are tied to individual changes, include proposal-era text,
and do not consistently track later shipped behavior such as the fair queue
migration or execution isolation boundaries.

**Put the architecture overview and full file lifecycle in one large document.**
Rejected because the lifecycle changes more frequently and needs queue and
state-machine detail that would obscure the system-wide entry point.

**Generate the design documents from code comments.** Rejected because comments
are local implementation aids. They do not provide system boundaries,
alternatives, failure domains, or maintainer-facing consistency decisions.

**Record the decision only in an Agent Note.** Rejected because a note records
the rationale, not the current operational model or the documentation map that
engineers need before changing code.

## Consequences

Artoo now has a stable architecture entry point, and the file lifecycle has an
explicit current owner. New contributors can distinguish current behavior from
change proposals and can follow links to protocol and deployment authorities.

The bilingual documents must stay synchronized. File admission, queue layout,
state names, defaults, recovery semantics, storage ownership, or deletion
behavior changes must update the lifecycle document in the same change. Broad
layer or consistency changes must update the architecture overview.

The lifecycle document intentionally repeats a small amount of high-level
architecture context so it remains useful as a standalone design. That
duplication is limited to orientation and does not replace the top-level
architecture map.

## Testing

The document content was checked against the current generic fair scheduler,
document and session queues, document and Session Worker processes, pipeline,
document API, session upload admission, summary lane, graph lane, storage
configuration, migration script, and Agent Notes.
The session fair queue runbook remains the deployment, observability, migration,
and rollback authority.

Verification uses `git diff --check` and a local Markdown link check for the new
architecture entry points and lifecycle documents. No runtime behavior changes
are included in this documentation change. The focused session queue, worker,
enqueue, and Embedding-pool regression set passed 26 tests:

`../.venv/bin/python -m pytest tests/test_session_upload_queue.py tests/test_session_upload_worker.py tests/test_session_upload_enqueue.py tests/test_session_upload_embedding_pool.py -q`

