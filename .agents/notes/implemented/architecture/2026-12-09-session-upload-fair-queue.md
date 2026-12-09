# Agent Note: Session upload fair queue

Status: implemented

## Problem

Session attachment tasks used one global FIFO Redis Stream and one shared
worker process. A batch upload from one chat session could occupy every
processing slot, while another session stayed at `queued`. The worker also
consumed new messages before waiting for execution capacity, creating
unbounded coroutine and PEL growth. Document ingestion and interactive session
uploads shared the process-local Embedding gate.

## Decision

Introduce a separate interactive fair queue:

```text
session_upload:fair:interactive:registry
session_upload:fair:interactive:ready
session_upload:fair:interactive:session:{session_id}:tasks
session_upload:fair:interactive:session:{session_id}:inflight
session_upload:fair:interactive:tenant:{tenant_id}:inflight
```

The generic fair scheduler now supports custom Redis namespaces, entity kinds,
and an optional tenant axis. Document KB and session queues share the scheduling
state machine but keep separate keys and worker classes.

Session scheduling uses:

- Least-recently-served rotation by `session_id`.
- Dynamic per-session cap capped by `SESSION_UPLOAD_SESSION_MAX_INFLIGHT`.
- Dynamic per-tenant cap capped by `SESSION_UPLOAD_TENANT_MAX_INFLIGHT`.
- Lease TTL and renewal for the full indexing runtime.
- Atomic XADD, generation increment, registry update, tenant mapping, and ready
  registration through one Lua operation.

`SessionUploadWorker` now acquires capacity and a fair lease before reading a
message. It no longer pre-consumes an unbounded backlog. Startup and periodic
recovery only add sessions with PEL work back to ready; claims still flow
through the fair scheduler.

A dedicated process entry point, `app.session_upload.worker_main`, runs
interactive uploads with a separate event loop, thread pool, database pool, and
Embedding pool. Compose adds `session-upload-worker`. The old embedded mode is
available only through `SESSION_UPLOAD_EMBEDDED_WORKER_ENABLED=true` for
development or controlled rollback.

The service also enforces a per-session pending-file cap before writing to
MinIO. Excess uploads return `429 session_upload_queue_full`.

## Alternatives considered

**Only add backpressure to the existing global Stream.** Rejected because it
limits PEL growth but preserves cross-session head-of-line blocking.

**Keep one worker process and add another semaphore.** Rejected because the
interactive lane would still share the document event loop, thread pool, and
process-level Embedding gate.

**Use one fixed worker per session.** Rejected because sessions are dynamic and
high-cardinality; per-session processes would be operationally expensive.

**Keep the old global Stream and reprioritize batches after reading.** Rejected
because Redis Stream delivery order cannot be reordered after ownership is
assigned, and eager reads recreate PEL starvation.

**Keep long-term dual-read compatibility.** Rejected for the same reason as the
KB scheduler: two scheduling semantics make fairness, recovery, and migration
ambiguous. The migration script performs a one-shot controlled cutover.

## Consequences

One session can no longer occupy all interactive slots. Later sessions receive
a processing opportunity while a large upload is still running. Interactive
uploads no longer contend with document ingestion for the same process-local
Embedding semaphore.

Production now deploys one additional worker process and has additional Redis
keys. Embedding capacity must be split explicitly between document and session
pools. Multiple worker replicas still require provider-side accounting or a
shared gateway because process-local semaphores cannot enforce a cluster-wide
limit by themselves.

The legacy `session_upload:tasks` Stream is not read by new workers. Clusters
with existing backlog must complete the session migration before accepting new
traffic on the new queue. The migration marker prevents cleanup from replaying
consumed tasks.

## Testing

Regression covers fair session rotation, session and tenant caps, lease TTL,
atomic enqueue, queue cleanup, worker backpressure, pending-file rejection,
independent Embedding pools, and document/session migration isolation.
The focused scheduler, queue, worker, API enqueue, and migration set passed 68
tests. The complete backend suite passed 922 tests with the three pre-existing
`client` fixture setup errors in `test_kb_list_count_filter.py`.

Local real-environment validation used PostgreSQL, Redis, MinIO, Milvus, the
real API, the dedicated Session Worker, and the configured remote Embedding
service. Session A uploaded 16 Markdown files before Session B uploaded one
file. B completed in approximately 1.714 seconds while A had completed 1/16.
All 17 files completed in approximately 17.561 seconds; final queue state had
zero Stream entries, PEL entries, ready sessions, and active leases.

The migration CLI was validated on an isolated real Redis database: dry-run
reported 3 tasks across 2 sessions, migration inserted all 3, a second run was
idempotent, and cleanup removed the legacy Stream without recreating migrated
tasks.

See `docs/session-upload-fair-queue.md` for the production deployment,
observability, migration, and rollback runbook.
