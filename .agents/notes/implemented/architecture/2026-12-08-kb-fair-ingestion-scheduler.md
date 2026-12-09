# Agent Note: KB fair ingestion scheduler

Status: implemented

## Problem

All knowledge-base document ingestion tasks share one Redis Stream. A folder
upload for one KB appends its materials consecutively, and the worker consumes
that Stream in FIFO order. With four processing slots, the first KB can occupy
all of them for hundreds of documents while other KBs remain at `0/N`.

WeKnora uses worker-pool separation and a per-KB in-flight cap, but it does not
provide a direct `kb_id` round-robin Stream. Artoo needs a scheduler that
selects among active KBs rather than treating `kb_id` as payload-only metadata.

## Decision

Introduce a work-conserving per-KB fair scheduler for document ingestion.
The primary layout is:

```text
pipeline:fair:{lane}:registry
pipeline:fair:{lane}:ready
pipeline:fair:{lane}:kb:{kb_id}:tasks
pipeline:fair:{lane}:kb:{kb_id}:inflight
pipeline:fair:{lane}:kb:{kb_id}:generation
```

`lane` is `fast` or `slow`. Each KB owns its task Stream, while a shared ready
ZSET orders KBs by last service time and a per-KB inflight ZSET holds lease
tokens. The scheduler chooses the least-recently-served ready KB that is below
its in-flight cap. A KB with no competing KBs may borrow all available slots.
When multiple KBs are ready, the cap is reduced so one KB cannot monopolize the
worker pool.

The cap is derived from the configured target parallelism and the number of
ready KBs, bounded by `PIPELINE_KB_MAX_INFLIGHT`. A tenant-level cap is a
follow-up control; the first implementation is intentionally scoped to
`kb_id`.

`FairIngestionScheduler` implements atomic Lua reservation, per-KB lease
renewal with key-TTL extension, expiry-based crash recovery, a generation guard
for the empty-Stream race, and least-recently-served ordering. `TaskQueue`
preserves the existing DLQ/PEL behavior through the generic stream queue while
exposing per-KB `enqueue`, `acquire`, `consume`, `ack`, recovery, and deletion
cleanup operations. Enqueue appends the Stream entry and registers the KB as
ready in one Lua operation, so a disconnect cannot strand an accepted task.
Pipeline workers renew leases for the full document runtime and select only the
KB covered by the lease.

New code reads only the fair-queue layout. Legacy `pipeline:tasks` and
`pipeline:tasks:slow` are migrated once during cutover by
`backend/scripts/migrate_fair_ingestion_queues.py`; there is no permanent
dual-read compatibility path.

The migration script requires the old worker and API enqueue path to be
stopped. It reads only never-delivered Stream entries after
`last-delivered-id`, plus residual PEL entries, and recreates them with
deterministic target IDs. Historical ACKed entries are not replayed. Legacy
delivery counts and PEL ownership are intentionally not carried over, so the
new scheduler starts from a clean delivery epoch. Legacy keys are retained
unless `--cleanup` is explicitly requested after acceptance. The initial
migration records a verified marker and an imported-ID journal; `--cleanup` is
a separate phase that removes only legacy keys and never re-enqueues work that
the new worker has already consumed.

## Alternatives considered

**Keep the global Stream and sort a batch after `XREADGROUP`.** Rejected
because Redis returns the oldest messages first. A batch containing only the
first KB's backlog cannot surface another KB, and messages already read by a
consumer cannot be reordered without returning them to a different ownership
model.

**Only port WeKnora's per-KB in-flight cap.** Rejected because a cap limits
monopolization but does not select among KBs. A hot KB can still keep refilling
slots ahead of later KBs.

**Use one worker process or one asynq server per KB.** Rejected because KBs are
dynamic and numerous. Fixed worker pools would become operationally expensive
and would not adapt to active KB cardinality.

**Keep dual-read legacy queues indefinitely.** Rejected because it preserves
two scheduling semantics and makes fairness, PEL recovery, and observability
ambiguous. A one-shot migration is simpler to reason about and test.

**Copy every entry returned by `XRANGE`.** Rejected because the current queue
ACKs without deleting Stream entries. Copying the whole Stream would replay
completed documents. The migration must use the group's cursor and PEL.

## Consequences

Folder uploads for one KB no longer starve all later KBs. Single-KB throughput
remains work-conserving when no other KB is ready, while multi-KB load spreads
service across cases.

The scheduler adds Redis state and Lua-based reservation. Lease renewal,
expired-slot cleanup, and empty-Stream race handling become required runtime
behavior. The migration requires a controlled stop-the-world cutover and a
rollback window before legacy keys are deleted.

The temporary migration script is not a permanent compatibility contract. It
must be removed once deployed clusters have completed the cutover. The task
payload remains unchanged, so API and persisted document contracts do not
change.

Deployment needs explicit observability for ready KB count, per-KB inflight,
oldest wait time, migration counts, lease renewal failures, and legacy key
retention. Deleting a KB removes its fair-queue Stream, registry entry, ready
membership, inflight set, and generation key.

The scheduler was later generalized for interactive session uploads in
[session-upload-fair-queue](2026-12-09-session-upload-fair-queue.md).

## Testing

Migration regression uses fakeredis to cover:

- ACKed history before `last-delivered-id` is not replayed.
- Never-delivered entries after `last-delivered-id` are migrated.
- PEL entries are included without changing the legacy PEL during dry-run.
- A rerun does not duplicate already copied entries.
- `--cleanup` removes legacy keys only after verification passes.

`backend/tests/test_fair_scheduler.py`, `test_pipeline_queue.py`, and
`test_fair_ingestion_behavior.py` cover least-recently-served selection,
per-KB cap reduction, work-conserving single-KB borrowing, lease expiry,
generation-guarded empty Streams, PEL recovery helpers, DLQ behavior, slow-lane
queue construction, and the 130-document regression where a later KB starts
before the large KB completes.

The focused queue, scheduler, worker, migration, session-upload, and graph
regression set passed 97 tests. The complete backend suite passed 922 tests
with the three pre-existing `client` fixture setup errors in
`test_kb_list_count_filter.py`.

Lease renewal explicitly extends the inflight key TTL, so a document that runs
longer than one lease window does not silently drop the KB's concurrency
accounting. Migration regression also verifies that cleanup refuses to run
before the verified marker exists and that it does not recreate a fair task
already consumed after the initial migration.

Local API/Worker validation uploaded 30 Markdown documents to KB A, then one
later document to KB B. The worker started with both KBs already queued and
the logs showed B and the first A documents in the same initial dispatch set.
The 31-document test batch reached 30/30 A and 1/1 B completed in roughly four
seconds on the local stack. The separate 8+1 API run also reached 8/8 and 1/1
completed with `ready_kbs=0` and `active_leases=0` after the queue drained.
