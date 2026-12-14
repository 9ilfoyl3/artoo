# Agent Note: Upload concurrency admission and short transactions

Status: implemented

## Problem

Upload handlers used a request-scoped database session from the first permission
read until the final response. Single-file document and session uploads could
therefore pin a PostgreSQL connection while reading the request body, hashing,
writing MinIO, and generating thumbnails. Folder uploads additionally stretched
one transaction across a multipart batch. With multiple users uploading at the
same time, each API process could exhaust its pool even when PostgreSQL global
connections were still available.

WeKnora uses three relevant controls: capped database open connections, durable
background queues for expensive parsing, and explicit global/per-user
concurrency gates for burst-facing request queues. Artoo already has the durable
worker queues; this change adds the missing request admission and transaction
boundaries.

## Decision

Add a Redis-backed `UploadAdmissionGate` shared by all API processes:

- Global default concurrency: `UPLOAD_ADMISSION_MAX_CONCURRENT=24`.
- Per-tenant default concurrency:
  `UPLOAD_ADMISSION_PER_TENANT_MAX_CONCURRENT=6`.
- Wait budget: `UPLOAD_ADMISSION_WAIT_SECONDS=30`.
- Lease TTL: `UPLOAD_ADMISSION_LEASE_TTL_SECONDS=3600`.

Admission is enforced as a FastAPI dependency on knowledge-base file upload,
folder upload, URL import, and session attachment upload. A saturated gate
returns `429 upload_admission_busy`. Redis errors degrade to process-local
semaphores rather than removing the concurrency bound.

Upload routes now commit authorization reads before request-body or object-store
I/O. Duplicate lookups are committed before MinIO writes. Folder upload persists
its folder plan, then performs short per-file read/write transactions. Session
uploads and URL imports follow the same rule.

The default PostgreSQL pool budget is reduced from `10+20` to `8+12` per
process. With two Uvicorn workers, one document worker, and one session worker,
the worst-case application connection count is about 80 against PostgreSQL's
200 connection limit.

## Alternatives considered

**Only increase PostgreSQL `max_connections` and pool sizes.** Rejected because
it moves pressure into database memory and process scheduling, while upload
requests still hold connections across external I/O.

**Rely on the frontend upload concurrency setting.** Rejected because it is not
an enforcement boundary; scripts, multiple users, and other API clients can
bypass it.

**Use only a process-local semaphore.** Rejected as the primary limit because
multiple Uvicorn workers would each permit the full quota. It remains the
degraded fallback when Redis is unavailable.

**Move all upload validation to a worker.** Rejected because the API must still
validate authorization, size, duplicate state, and durable object storage before
acknowledging an upload.

## Consequences

Batch uploads are bounded before they can consume the full API database pool.
Queue waits are visible as client-side 429 responses after the configured
budget instead of pool timeout failures deep in SQLAlchemy.

Folder uploads now commit folder creation before file processing. This makes
created folders durable even if an individual file later fails, which matches
the existing per-file result contract.

Redis is on the upload hot path. Redis failure falls back to per-process limits,
so total capacity may temporarily become `workers × configured limit`.
Operators should monitor both `upload_admission_busy` responses and
`pg_stat_activity`.

## Testing

Regression covers global and tenant admission limits, slot release, local
fallback behavior, and the session-upload transaction boundary before file
reads. The focused admission, transaction-boundary, session API, enqueue, and
integration set passed 22 tests. The complete backend suite passed 928 tests
with the three pre-existing `client` fixture setup errors in
`test_kb_list_count_filter.py`.

Real API validation with a per-tenant cap of 6 sent six concurrent uploads; all
six returned `202` in about 0.227 seconds. With the cap reduced to 1 and a
0.2-second wait budget, six concurrent uploads produced two `202` responses and
four client-safe `429` responses in about 0.453 seconds. PostgreSQL showed no
`idle in transaction` sessions after the run.
