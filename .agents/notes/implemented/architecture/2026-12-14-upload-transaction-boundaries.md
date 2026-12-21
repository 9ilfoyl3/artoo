# Agent Note: Upload transaction boundaries without admission throttling

Status: implemented

## Problem

Upload handlers previously kept a request-scoped database transaction open
across request-body reads, hashing, MinIO writes, and folder batches. Under
concurrent users this could pin API pool connections for much longer than the
database work itself.

A Redis upload admission gate was implemented as an additional protection, but
it made normal batch behavior harder to understand and could return user-visible
429 responses after a wait window. Product preference is to let users submit
uploads continuously and expose asynchronous processing progress through the
queue and status APIs.

## Decision

Remove the upload admission gate, its Redis leases, retry wait, 429 error,
configuration, and tests.

Keep the transaction-boundary refactor:

- Commit authorization reads before request-body and object-store I/O.
- Commit duplicate lookups before MinIO writes.
- Commit folder creation before processing files.
- Use short per-file read and write transactions for folder uploads.
- Use short transactions for session attachment and URL-import setup.

Heavy processing remains in durable document and session fair queues. The
frontend continues to submit at most three ordinary multi-file uploads in
parallel, but there is no additional server-side user-visible upload throttle.

The PostgreSQL budget is restored to `10+20` per process. Compose raises
`max_connections` to 250 and gives PostgreSQL a 6 GB hard memory limit with a
1.5 GB soft reservation, leaving roughly 130 connections of headroom for the
default one API-container, two-worker deployment.

`backend/benchmarks/service_concurrency.py` probes an Embedding or OCR service
directly at stepped concurrency levels, outside Artoo throttles, and reports
the highest stable level plus a 75% recommendation. Operators use it to size
`PIPELINE_EMBED_CONCURRENCY`, `SESSION_UPLOAD_EMBED_CONCURRENCY`, and
`PIPELINE_OCR_CONCURRENCY` against the real model service.

## Alternatives considered

**Keep the Redis global/per-tenant upload gate.** Rejected because it adds
cross-process lease state, configuration, fallback behavior, and user-visible
429 responses for a problem already substantially reduced by shorter
transactions.

**Remove both the gate and the transaction changes.** Rejected because the long
request transaction is the underlying connection-pool risk.

**Put every upload behind a durable queue immediately.** Rejected for this
change because the API must still validate authorization, size, duplicate state,
and durable object storage before acknowledging the upload. The expensive
parsing/indexing work is already asynchronous.

## Consequences

Users can submit uploads continuously, and queued processing remains observable
through existing status APIs. Upload acceptance no longer has an extra
application-level 429 threshold.

The API remains protected by bounded database pools, short transactions,
frontend request concurrency, object-storage limits, and the background fair
queues. Extreme request bursts may still produce normal database pool timeouts,
but the pool connection is no longer intentionally held across MinIO or parsing
I/O.

## Testing

Regression covers transaction release before session file reads and preserves
existing session upload/enqueue behavior. The prior Redis admission tests and
documentation were removed with the gate. The focused transaction and session
upload regression set passed 18 tests. The complete backend suite passed 924
tests with the three pre-existing `client` fixture setup errors.

Real API validation submitted ten session attachments concurrently for one
user; all ten returned `202` in about 0.718 seconds, with no admission-busy
response.

The benchmark CLI loads with `python -m benchmarks.service_concurrency --help`
from `backend/`; real measurements run against a live Embedding or OCR
endpoint.
