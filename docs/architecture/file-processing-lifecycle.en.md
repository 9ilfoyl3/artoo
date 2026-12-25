# Artoo File Processing Lifecycle Design

> Status: current implementation baseline
>
> Updated: 2026-12-09
>
> Related: [Artoo Architecture](../../ARCHITECTURE_EN.md) · [Open API](../../artoo-open-api.md) · [Session Upload Fair Queue Runbook](../session-upload-fair-queue.md)

This document describes the full lifecycle of a file in Artoo, from admission to deletion. It focuses on API admission, object storage, database state, Redis queues, Worker execution, processing stages, recovery, side lanes, and deletion compensation. It is an architecture document, not a code listing.

## 1. Scope and Invariants

### 1.1 Scope

- Single-file upload to a formal knowledge base.
- Folder upload.
- Web article import as Markdown.
- Chat session attachments.
- Retry and deletion for formal files and session attachments.
- Summary and graph side effects after ingestion.

### 1.2 Non-goals

- Frontend chunked or resumable upload protocols.
- Internal implementations of external model services.
- Infrastructure operations for PostgreSQL, Redis, MinIO, Milvus, or Neo4j.
- MCP return files that never enter a formal KB or session attachment table.

### 1.3 Core Invariants

1. **Separate object and state truth**: MinIO owns file bytes, PostgreSQL owns business state, and Milvus owns rebuildable retrieval products.
2. **Asynchronous heavy work**: formal file APIs complete admission and enqueue work; a Worker performs processing.
3. **At-least-once delivery**: Redis Streams can redeliver. Idempotency comes from state checks, pre-write cleanup, and terminal commits.
4. **One file, one main task**: a formal document or session attachment is not split into multiple ingestion tasks at the queue layer.
5. **Entity fairness**: formal documents are scheduled by `kb_id`; session attachments are scheduled by `session_id` under both a per-session and an optional per-tenant in-flight cap.
6. **No long DB transactions**: OCR, Embedding, Milvus I/O, and object downloads must not hold a database transaction.
7. **Reachable terminal states**: success, business rejection, timeout, non-retryable errors, and poison messages all converge on an explicit state.
8. **Best-effort side lanes**: summary and graph failures cannot roll back a completed ingestion.
9. **Tenant isolation**: metadata, chunk text, queue payloads, and vector records remain scoped. PostgreSQL authorization remains authoritative.
10. **Fast deletion**: database removal precedes asynchronous external cleanup; compensation converges afterward.
11. **Interactive isolation**: session attachments default to a dedicated Worker process, event loop, database pool, and Embedding pool instead of sharing process-level execution resources with large document processing.

## 2. File Roles and Storage

### 2.1 Formal Knowledge-Base Files

| Data | Store | Purpose |
|---|---|---|
| Source file | MinIO `{doc_id}.{ext}` | Long-term source object used by the Worker |
| Thumbnail | MinIO `thumbnails/{doc_id}.png` | Preview enhancement; failure is non-fatal |
| Document metadata | PostgreSQL `documents` | Status, hash, folder, progress, errors, graph state |
| Parent and child text | PostgreSQL `chunks` | Retrieval text, parent mapping, section metadata |
| Vectors | Milvus formal collections | Partitioned by `kb_id`, one collection per dimension |
| Summary | PostgreSQL `document_summaries` | Durable derived summary artifact |
| Graph | Neo4j and optional event vectors | Optional derived capability |

### 2.2 Session Attachments

| Data | Store | Purpose |
|---|---|---|
| Source file | MinIO `sessions/{session_id}/{file_id}.{ext}` | Attachment source object |
| File metadata | PostgreSQL `session_files` | `queued / processing / completed / failed` |
| Parent and child text | PostgreSQL `session_chunks` | Separate from formal chunks |
| Vectors | Milvus session collection | Partitioned by `session_id` |
| Summary | PostgreSQL `document_summaries` | `source=session-file` |

Session attachments share the processing unit with formal files but do not share formal KB authorization, ranking, or formal queue state. They use an interactive queue scheduled fairly by `session_id` and consumed by `session-upload-worker` by default.

## 3. End-to-End Flow

```mermaid
flowchart TB
    A[Upload / URL / Folder / Session]
    B[Auth and admission]
    C[MinIO source object]
    D[(PostgreSQL metadata)]
    E[Redis Stream]
    F[Pipeline Worker or Session Worker]
    G[Load]
    H[OCR / ASR]
    I[Clean]
    J[Chunk]
    K[Capacity gate]
    L[Metadata and Embedding]
    M[Milvus write]
    N[(PostgreSQL chunks and terminal state)]
    O[Invalidation]
    P[Summary lane]
    Q[Graph lane]
    R[Retry / DLQ / Delete cleanup]

    A --> B
    B --> C
    B --> D
    D --> E
    E --> F
    F --> G
    G --> H
    H --> I
    I --> J
    J --> K
    K --> L
    L --> M
    M --> N
    N --> O
    N --> P
    N --> Q
    E --> R
    F --> R
```

Normal sequence:

1. The API checks identity, authorization, filename, extension, size, and duplicate hash.
2. The source object is written to MinIO.
3. PostgreSQL creates a `pending` or `queued` row.
4. Redis accepts the task and marks the relevant KB or session ready.
5. The Worker materializes the object into a local temporary file.
6. The Worker executes Load, OCR/ASR, Clean, Chunk, capacity checks, metadata, and Embedding.
7. The Worker writes Milvus, then commits chunk text and terminal state in PostgreSQL.
8. The Worker publishes invalidation and schedules summary and graph work.
9. Success ACKs the message; classified failure enters retry or DLQ.

## 4. Admission Paths

### 4.1 Single-File Upload

Admission order:

1. Authorize write access to the knowledge base.
2. Validate filename and extension.
3. Check object store availability.
4. Read the complete upload and compute its byte size.
5. Enforce the tenant-effective size limit.
6. Compute SHA-256 and query for duplicate content inside the KB.
7. Allocate `doc_id` and object key.
8. Write MinIO.
9. Create `Document(status=pending)` and increment the KB document count.
10. Generate a thumbnail; failure is non-fatal.
11. Select fast or slow lane by file size and enqueue.
12. Return `201` with a `pending` document.

Current boundaries:

- Duplicate detection returns a virtual `duplicate` status and does not create another `Document`.
- If MinIO succeeds but database commit fails, the new object is deleted.
- The current API reads the upload into memory before processing; it is not a streaming write.
- The tenant-effective limit, not the frontend display value, is authoritative.

### 4.2 Web Article Import

The API fetches the page, extracts Markdown, then reuses the `.md` ingestion path. The source URL is retained. A cover image may be used for the thumbnail; otherwise a text card is rendered. Fetch failures return `422` and do not create a document.

### 4.3 Folder Upload

The endpoint creates missing folders, then processes files one by one:

- Skip unsupported types.
- Skip invalid filenames.
- Skip hashes already present in the KB or earlier in the batch.
- Write each successful object, create metadata, generate a thumbnail, and enqueue.
- A single file failure affects only that result and compensates the object it just wrote.
- Folder upload is sequential, so very large batches produce long HTTP requests.

### 4.4 Session Attachment Upload

1. Only the session owner may operate.
2. Validate filename, extension, and size.
3. If Redis is unavailable, return `503` immediately. There is no in-process fallback.
4. Count `queued + processing` files in the session. Return `429 session_upload_queue_full` at the cap before writing MinIO.
5. Write the object to MinIO.
6. Create `SessionFile(status=queued)`.
7. Enqueue to `session_upload:fair:interactive:session:{session_id}:tasks`.
8. Atomically update registry, generation, ready state, and the `session_id -> tenant_id` mapping.
9. Publish `queued` and return `202`.

If database creation fails, delete the object. If enqueue fails, delete both the row and object. The pending-file cap counts only unfinished work, so completed and failed files do not consume admission capacity. This path favors not accepting work that cannot be recovered after a restart.

## 5. State Models

### 5.1 Formal Document

```mermaid
stateDiagram-v2
    [*] --> pending
    pending --> processing
    processing --> completed
    pending --> failed
    processing --> failed
    pending --> cancelled
    processing --> cancelled
    failed --> pending: manual retry
    completed --> pending: re-index
    cancelled --> [*]: row deleted
    completed --> [*]: delete
    failed --> [*]: delete
```

| Field | Meaning |
|---|---|
| `status` | Main processing state |
| `progress` | Weighted progress from 0 to 100 |
| `progress_message` | Current stage or failure text |
| `error_message` | Main processing error |
| `chunk_count` | Committed child chunk count, possibly zero |
| `graph_status` | Separate graph lane state |
| `graph_attempt` | Generation guard for stale graph tasks |

`cancelled` is a short-lived deletion marker. The delete API removes the row immediately after marking it.

### 5.2 Session Attachment

```mermaid
stateDiagram-v2
    [*] --> queued
    queued --> processing
    processing --> completed
    queued --> failed
    processing --> failed
    failed --> processing: retry
    completed --> [*]: remove file
    failed --> [*]: remove file
```

Session deletion removes the row directly. An in-flight task that later sees no row skips idempotently.

### 5.3 State Write Rules

- Commit `processing` before the long pipeline.
- Commit `completed` only with chunk records.
- Record failure before deciding whether to redeliver.
- Timeout records terminal failure and ACKs.
- Summary and graph failures do not alter the main document state.

## 6. Queue Design

### 6.1 Lane Topology

```mermaid
flowchart LR
    API[API process]
    W[Document / auxiliary Worker]
    SW[Session upload Worker]
    FAST[(pipeline:fair:fast)]
    SLOW[(pipeline:fair:slow)]
    SES[(session_upload:fair:interactive)]
    SUM[(pipeline:summaries)]
    GRAPH[(pipeline:graph)]
    DLQ[(DLQ keys)]

    API --> FAST
    API --> SLOW
    API --> SES
    W --> FAST
    W --> SLOW
    W --> SUM
    W --> GRAPH
    SW --> SES
    FAST --> DLQ
    SLOW --> DLQ
    SES --> DLQ
    SUM --> DLQ
    GRAPH --> DLQ
```

| Lane | Purpose | Stream | Group | Scheduling | Redis failure |
|---|---|---|---|---|---|
| fast | Normal formal documents | `pipeline:fair:fast:kb:{kb_id}:tasks` | `pipeline-workers` | Per-KB fair | API-process fallback |
| slow | Large formal documents | `pipeline:fair:slow:kb:{kb_id}:tasks` | `pipeline-workers` | Per-KB fair | API-process fallback |
| session | Session attachments | `session_upload:fair:interactive:session:{session_id}:tasks` | `session-upload-workers` | Per-session fair with tenant cap | Upload returns 503 |
| summary | Summary generation | `pipeline:summaries` | `summary-workers` | One global Stream | Skip summaries |
| graph | Graph extraction | `pipeline:graph` | `graph-workers` | One global Stream | Skip graph |

Formal fast and slow lanes share `pipeline:dlq`. Session attachments use `session_upload:dlq`; summary and graph each own a DLQ.

### 6.2 Fair Queue Layout

```text
pipeline:fair:{lane}:registry
pipeline:fair:{lane}:ready
pipeline:fair:{lane}:dispatch-sequence
pipeline:fair:{lane}:kb:{kb_id}:tasks
pipeline:fair:{lane}:kb:{kb_id}:inflight
pipeline:fair:{lane}:kb:{kb_id}:generation
```

| Key | Type | Purpose |
|---|---|---|
| `registry` | Set | KBs observed in the lane |
| `ready` | ZSET | KBs with new or PEL work; score is monotonic dispatch sequence |
| `dispatch-sequence` | String | Global monotonic sequence |
| `tasks` | Stream | New tasks for one KB |
| `inflight` | ZSET | Lease tokens scored by expiry time |
| `generation` | String | Guards empty-cleanup against concurrent enqueue |

### 6.2.1 Session Fair Queue Layout

```text
session_upload:fair:interactive:registry
session_upload:fair:interactive:ready
session_upload:fair:interactive:dispatch-sequence
session_upload:fair:interactive:entity-tenants
session_upload:fair:interactive:session:{session_id}:tasks
session_upload:fair:interactive:session:{session_id}:inflight
session_upload:fair:interactive:session:{session_id}:generation
session_upload:fair:interactive:tenant:{tenant_id}:inflight
session_upload:dlq
```

| Key | Purpose |
|---|---|
| `registry` | Sessions observed in the lane, used for PEL recovery and stats |
| `ready` | Sessions with work, rotated by least recent service |
| `dispatch-sequence` | Monotonic dispatch order |
| `entity-tenants` | `session_id -> tenant scope` mapping |
| `session:{session_id}:tasks` | Per-session Stream |
| `session:{session_id}:inflight` | Session lease tokens |
| `session:{session_id}:generation` | Empty-queue race guard |
| `tenant:{tenant_id}:inflight` | Tenant lease tokens |

Tenant scope uses the task `tenant_id`, then `owner_user_id`, then `__anonymous__`. Anonymous or proxied sessions remain subject to the tenant axis.

### 6.3 Formal Task Envelope

Formal tasks contain references, not file bytes:

| Field | Meaning |
|---|---|
| `doc_id` | Document ID |
| `kb_id` | Knowledge-base ID |
| `file_path` | Historical compatibility path; normally equal to object key |
| `object_key` | Authoritative MinIO key |
| `tenant_id` | Trace and operational context; KB ownership remains authoritative |
| `retry_count` | Application retry count |
| `created_at` | First creation time |
| `trace_id` | Correlation ID |

The payload remains backward compatible. Object-store support added `object_key`; the Worker prefers it and uses `file_path` only as a fallback.

Session attachment tasks carry no file bytes. Their main fields are `file_id / session_id / tenant_id / owner_user_id / object_key / ext / filename / retry_count / created_at / trace_id`. `file_id` also serves as the session Milvus `doc_id`.

### 6.4 Enqueue

Formal documents and session attachments use the same two-stage pattern:

1. Ensure the consumer group exists for the target entity Stream. The entity is `kb_id` for formal files and `session_id` for attachments.
2. Run one atomic Lua operation that:
   - Appends the Stream entry.
   - Adds the entity to `registry`.
   - Increments `generation`.
   - Adds the entity to `ready` if absent, using the current dispatch sequence.
   - For sessions, writes the entity-to-tenant mapping.

This prevents a disconnect from leaving an accepted entry with an entity that never becomes schedulable.

### 6.5 Generic Entity Fair Scheduling

The scheduler is work-conserving:

1. Count ready entities and distinct active tenants.
2. Compute `entity_cap = max(1, floor(target_parallelism / ready_entity_count))`.
3. For sessions, compute `tenant_cap = max(1, floor(target_parallelism / ready_tenant_count))`.
4. Clamp by `max_entity_inflight` and `max_tenant_inflight`.
5. Scan `ready` in ascending score and select the least recently served entity that satisfies both caps.
6. Remove expired entity and tenant leases.
7. If both caps permit, create the entity lease and tenant lease tokens.
8. Move the selected entity to a new monotonic sequence.
9. Let the Worker consume one new or PEL message only from the leased entity.

Consequences:

- One ready entity can borrow all target parallelism.
- Multiple ready entities reduce the per-entity cap dynamically.
- Session traffic also reduces the per-tenant cap as more tenants become active.
- The least recently served entity wins instead of global Stream FIFO.

Current defaults:

- Formal documents: entity cap 4, tenant cap disabled.
- Session attachments: entity cap 1, tenant cap 4.
- Neither lane uses a user cap or file-size weight.

### 6.6 Leases

- Formal and session leases default to a 90-second TTL.
- Default renewal interval: 30 seconds.
- Renewal verifies token ownership and extends both entity and tenant TTLs.
- A long task keeps its slot as long as renewal succeeds.
- The Worker releases the lease in `finally`.
- Expired leases are pruned by later acquisition attempts.

### 6.7 New Work and PEL Priority

After obtaining an entity lease:

1. Check whether that entity has unacknowledged PEL messages.
2. Try to claim a message that has been idle long enough.
3. If no PEL message is claimable, read one new Stream message.
4. If neither exists, release the lease without advancing service order unnecessarily.
5. If PEL still exists but is held by another consumer, keep the entity ready for later recovery.

### 6.8 PEL Recovery

- Consumer groups retain delivered but unacknowledged messages in the PEL.
- Document Workers scan registry entries and mark KBs with PEL work ready on startup.
- Session Workers perform startup and periodic recovery by marking sessions with PEL work ready.
- During operation, PEL work follows the normal fair scheduling path.
- Minimum claim idle is at least the corresponding task timeout plus 5 minutes. Defaults are about 65 minutes for documents and 35 minutes for session attachments.
- This prevents stealing a healthy long-running task and delays recovery after a hard crash.

The tradeoff is deliberate: recovery may be delayed to avoid duplicate concurrent processing.

### 6.9 Retry, DLQ, and Poison Pills

| Condition | Behavior |
|---|---|
| Success | ACK original message |
| Retryable exception | Increment retry count, ACK old message, re-enqueue to the same lane after backoff |
| Default retries | 3 attempts with 1s, 2s, and 4s delays |
| Non-retryable exception | Mark failed, write DLQ, ACK |
| Processing timeout | Mark failed and ACK; no retry |
| Delivery count above poison threshold | Move to DLQ and mark document failed |
| Mid-pipeline capacity rejection | Mark business failure; no automatic retry |
| Removed or cancelled document | Skip, ACK, clean ready state |

Important distinctions:

- Application `retry_count` changes only when the Worker explicitly re-enqueues.
- A hard crash bypasses application retry logic, so Redis delivery count is the poison guard.
- DLQ is not an automatic replay queue.

Session attachment differences:

- Default retries are 3 with 1s, 2s, and 4s backoff.
- Default timeout is 30 minutes; timeout marks failed and ACKs.
- Empty-content, capacity, parameter, and permission errors are non-retryable.
- Poison messages enter `session_upload:dlq` and mark `SessionFile` failed.
- The Session Worker acquires capacity and a fair lease before reading, so it does not pre-consume while all slots are occupied.

### 6.10 Legacy Queue Migration

Migration supports both legacy layouts:

- Documents: `pipeline:tasks` and `pipeline:tasks:slow`.
- Session attachments: `session_upload:tasks`.

- Stop the corresponding old Worker and API enqueue path.
- Read only undelivered entries after the group cursor plus residual PEL entries.
- Do not replay ACKed history.
- Use deterministic target IDs so reruns do not duplicate entries.
- Record a verified marker and imported-ID journal.
- Run `--cleanup` only after verification.
- Cleanup must not recreate work already consumed by the new Worker.

Documents use `--target document`; session attachments use `--target session`. Session migration also rebuilds `entity-tenants`, ready, and generation state. The script is a one-time cutover tool, not a permanent dual-read contract.

## 7. Worker Execution

### 7.1 Worker Process Topology

Default production runs two Worker containers:

- `worker`: formal document lanes, summary lane, and graph lane.
- `session-upload-worker`: interactive session attachment lane.

The Session Worker has its own process entry point, event loop, thread pool, PostgreSQL pool, Redis client, and Embedding pool. The services still share PostgreSQL, Redis, MinIO, Milvus, and model endpoints, but not process-local CPU, event-loop, or Embedding semaphore resources.

`SESSION_UPLOAD_EMBEDDED_WORKER_ENABLED=true` temporarily starts the Session Worker inside `app.worker_main` for single-process development or controlled rollback. It does not change the fair queue layout.

### 7.2 Formal Document Main Loop

1. Probe Embedding with a real minimal request before consumption.
2. Restore KBs with PEL work to ready.
3. Wait for global task capacity before creating another task.
4. Try the fast lane, then the slow lane when capacity exists.
5. Run inside the global processing semaphore; slow tasks also hold the slow semaphore.
6. Perform the idempotency database lookup only after admission.
7. Materialize the MinIO object and run the pipeline.
8. ACK success or classify failure for retry or DLQ.
9. Release the lease and decide whether the KB remains ready.

### 7.3 Formal Document Concurrency Layers

| Layer | Purpose |
|---|---|
| Created task count | Prevent unbounded waiting coroutines and DB lookups |
| Global processing semaphore | Bound documents actively moving through one Worker |
| Slow lane semaphore | Reserve fast-lane capacity for smaller files |

Embedding, OCR, and ASR have their own global semaphores. Embedding also limits per-document concurrency so one large file cannot occupy every global slot.

### 7.4 Circuit Breaker

Consecutive failures can open a circuit. The Worker waits for the Embedding capability probe to recover, then resets failure state. This handles sustained model-service failure and does not replace task retry or DLQ.

### 7.5 Formal Document Idempotency Check

- Missing document: deleted; skip and ACK.
- `completed`: skip and ACK.
- `cancelled`: skip and ACK.
- Other states: continue.

If the pipeline committed `completed` but the process died before ACK, redelivery is skipped.

## 8. Main Processing Pipeline

```mermaid
flowchart LR
    S[Short DB snapshots]
    L[Load]
    A[ASR for audio]
    O[OCR]
    C[Clean and sanitize]
    K[Chunk and size guard]
    G[Pre-embed capacity gate]
    M[Metadata and contextual embed text]
    E[Embedding]
    I[Index]
    F[Final DB commit]

    S --> L
    L --> A
    A --> O
    O --> C
    C --> K
    K --> G
    G --> M
    M --> E
    E --> I
    I --> F
```

### 8.1 Initial Snapshots

The pipeline uses short transactions to:

1. Set `processing` and commit.
2. Read KB tenant and document filename, then commit.

No transaction remains open across OCR, Embedding, or Milvus work. Chunking and limits use the tenant derived from KB ownership, not a Worker request context.

### 8.2 Load

| Type | Main behavior |
|---|---|
| `pdf` | Page text, blocks, height, trusted-text flags, embedded images |
| `docx` | Native structure, page rendering for image-bearing pages, page snapshots |
| `doc` | Word parsing and structural recovery |
| `txt/md` | UTF-8 read with ignored decode errors |
| `csv` | Header-aware Markdown or key-value pre-chunking |
| `xls/xlsx` | Content detection, bounded repair, semantic normalization, streaming rows, and structured parent/child pre-chunking |
| `pptx` | Slide text and embedded images |
| `jpg/jpeg/png` | Empty text to trigger OCR |
| `mp3/wav/m4a/flac/ogg` | Audio marker to trigger ASR |

Before reading a workbook, the Excel loader detects the real XLS/XLSX container from its content rather than relying on the extension. XLSX validates the ZIP directory, entry count, and actual expanded size before repairing common packaging defects. XLS and XLSX expand merged cells within a budget and materialize percentage and date display text. Formulas use only cached workbook values and are never executed; missing caches are counted. Header detection is conservative by default: when uncertain, the first row stays as data with `A/B/C` column labels. `EXCEL_HEADER_MODE` can force `first_row` or `none`.

When native parsing fails, a bounded LibreOffice fallback runs only for content still recognizable as XLS/XLSX. `.et` is not accepted by the upload allowlist. Sheets, scanned rows, cells, per-cell characters, merged expansion, output characters, and parse time each have an independent budget. Exceeding a budget fails the document explicitly instead of silently truncating it.

Loaders may emit page structure, pre-chunked content, and temporary images. Temporary files are cleaned at the end of the processing unit.

### 8.3 Audio ASR

- Missing ASR configuration is a business input failure.
- Empty transcription is a valid empty document.
- Non-empty transcription replaces loader text and records the provider.
- Calls are limited by the global ASR semaphore.

### 8.4 OCR Selection

OCR is conditional:

- Upload admission and parseability are separate contracts. The shared `_ALLOWED_EXTENSIONS` whitelist admits legacy `.doc`, OpenDocument (`odt`, `ods`, `odp`, `odg`), `html`, `htm`, `mhtml`, `epub`, and `ofd` for asynchronous processing. A successful upload only means the request passed admission.
- `DocLoader` converts `.doc` with LibreOffice and reuses DOCX extraction; deployments without `soffice` fail the document with an actionable error instead of rejecting the upload.
- The document formats other than `.doc` above use `DocumentOCRLoader` and reach ingestion only through a configured document-capable OCR provider. With AnyOCR as the default provider, the original document is sent once as `INPUT_DOCUMENT`; without such a provider, ingestion fails in the background. These formats are not parsed by a local fallback.
- Do not OCR a full-page background when the PDF page already has trustworthy text.
- Selectively OCR PDF pages without usable text that contain images.
- OCR the whole document when text is too short or the hidden layer is fragmented.
- OCR ordinary embedded images concurrently, deduplicate by content hash, and merge by page.
- DOCX image pages use full-page snapshots to replace, not append, the text layer.
- Use a configured fallback provider on primary failure. A single page may degrade to empty; all pages failing raises an error.

Providers are configured behind the OCR registry. Remote HTTP providers receive
the file in the form they declare: whole-file providers accept PDFs directly,
while image-only providers have PDF pages rendered before recognition. The
`anyocr` provider uses the AnyOCR/MinerU public v1 Tasks lifecycle: create a
multipart task, poll for completion, then read Markdown from the task result or
the returned output file. Its `tier` and `ocr_mode` settings are passed through
explicitly; unsupported or unpublished quality tiers are server errors and are
never silently downgraded. It is page-aligned: PDF page selections use the
contract's `page_range` parameter, and an original document is submitted once
rather than as one job per image.

### 8.5 Cleaning and Storage Hygiene

Configurable quality cleaning:

- Remove headers, footers, and page numbers.
- Filter short text near page edges using bounding boxes.
- Detect text repeated across pages.
- Revert to the original text if cleaning retains less than 30 percent of meaningful characters.

Unconditional hygiene:

- Replace embedded base64 data URIs with a placeholder.
- Remove NUL characters rejected by PostgreSQL text/json.
- Sanitize again after loader, OCR, ASR, chunking, and enrichment.

### 8.6 Empty Documents

If no text remains after Load, ASR, OCR, and Clean:

- Treat the empty document as valid.
- Do not create placeholder chunks.
- Complete with `chunk_count=0`.
- Do not schedule summary or graph work.

Zero chunks caused by an integrity failure are not treated as a valid empty document.

### 8.7 Chunking

The pipeline builds parent and child chunks:

- Parents provide broader context.
- Children support precise retrieval.
- Children retain a parent mapping and optional heading breadcrumb.

CSV keeps the existing `pre_chunked` loader path with no behavior change. XLS/XLSX produce structured parent/child groups: parents retain contiguous data rows, while children retain the header and one row with sheet and row locators. They bypass the generic chunker. Other text routes to the structure-aware chunker unless the KB explicitly selects a genre-specific chunker.

An absolute size guard runs after every chunker to prevent oversized blocks.

### 8.8 Capacity Gate

The gate runs after chunking and before Embedding:

`existing child chunks + incoming child chunks <= effective cap`

- Formal KBs aggregate `Document.chunk_count`, excluding the current document on re-index.
- Session attachments aggregate `SessionFile.chunk_count`.
- Rejection occurs before expensive Embedding and writes no vectors.
- The failure is recorded and does not use automatic retry.

### 8.9 Metadata, Context, and Embedding

Each child records filename, file type, child index, optional page number, section path, and `text / table / title`.

Embedding text is context-enhanced:

- Prefer the chunker breadcrumb.
- Otherwise combine filename, section path, and the parent prefix.

Embedding behavior:

- Batch according to `pipeline_embed_batch_size`.
- Apply global and per-document semaphores.
- Truncate long inputs to 8000 characters.
- Request both dense and sparse vectors.
- Repair NaN, infinity, and empty sparse vectors before Milvus writes.

### 8.10 Index and Commit

1. Allocate parent and child IDs.
2. Ensure the current-dimension Milvus collection exists.
3. Delete old vectors by `doc_id`.
4. Insert Milvus records in batches of 1000.
5. Prefix stored BM25 text with filename while Dense uses the contextual embedding text.
6. In one database transaction, insert all parent and child rows and set `completed`.

If Milvus succeeds but the final commit fails, the error path deletes vectors by `doc_id`. Cancellation and ordinary failure use the same cleanup.

### 8.11 Post-Commit Side Effects

After commit:

1. Publish data invalidation for Milvus load and retrieval caches.
2. Schedule summary when child chunks exist.
3. Schedule graph extraction when both graph switches are enabled.
4. ACK the main task.

Both side lanes are best-effort.

## 9. Progress

Formal document weighted ranges:

| Stage | Range |
|---|---|
| Load | 0 to 10 |
| OCR | 10 to 30 |
| Chunk | 30 to 50 |
| Embed | 50 to 90 |
| Index | 90 to 100 |

Current write cadence:

- Load start writes the lower value.
- Embedding updates every five batches and at completion.
- The end of the combined processing unit closes Embedding at 90.
- Index writes 90 at start and 100 at completion.
- Empty or short work can skip visible intermediate values.

Progress is observability state. It is not the commit indicator. Success is determined by `status=completed` and committed chunks.

Session attachments use event progress values around 5 for start, 20 for parsing, 80 for indexing, and 100 for completion.

## 10. Retry, Cancellation, and Deletion

### 10.1 Single Retry

1. Authorize KB write access.
2. Reject only `processing`.
3. Delete old SQL chunks.
4. Best-effort delete old Milvus vectors.
5. Reset state, chunk count, and progress.
6. Increment `graph_attempt`.
7. Verify the MinIO object exists.
8. Re-enqueue.
9. Clean old graph data asynchronously.

The Index stage repeats vector cleanup, so a failed pre-clean does not normally block retry.

### 10.2 Batch Retry

Batch retry follows the same semantics:

- Skip `processing`.
- Delete chunks and reset state for others.
- Increment graph generations.
- Delete vectors by KB.
- Mark documents with missing objects failed.
- Route remaining files to fast or slow lane.

### 10.3 Pipeline Cancellation

Deleting `pending` or `processing` first sets `cancelled`. The pipeline checks cancellation before Load, during Embedding, before Index, and between large vector batches. Cancellation rolls back the current DB transaction, cleans vectors by `doc_id`, and does not mark failure.

### 10.4 Single Delete

1. Authorize write access.
2. Set `cancelled` if needed.
3. Decrement KB document count.
4. Delete summary rows.
5. Delete document and database-cascaded chunks.
6. Commit and return.
7. Asynchronously clean Milvus, MinIO, Neo4j contributions, and retrieval caches.

The response is fast. A process exit before background cleanup leaves external remnants for later compensation.

### 10.5 Session File Delete

Delete session vectors by `doc_id=file_id`, delete `session_chunks`, delete `session_files`, release quota, delete MinIO source, clean summary, invalidate cache, and publish `removed`.

Deleting the whole session cleans vectors by `session_id`, the object prefix, attachment text, and summaries.

## 11. Session Attachment Processing

The Session Worker defaults to a dedicated `session-upload-worker` process with its own fair queue, consumer group, execution semaphore, lease renewal, and Embedding pool.

1. Wait for process execution capacity before creating another task.
2. Acquire a `session_id` lease and, when applicable, a tenant lease.
3. Read one PEL or new message only after the lease is held.
4. Skip and ACK if the row is missing or already completed.
5. Mark `processing` and publish while holding the execution semaphore.
6. Re-resolve the latest tenant limits.
7. Materialize the MinIO object.
8. Run `process_to_vectors` with `profile="session"` and the session Embedding pool.
9. Clean old vectors by `file_id`.
10. Write session Milvus, update the row, and insert `session_chunks`.
11. Publish completion and invalidate.
12. On failure, record `failed` before retry or DLQ.
13. In `finally`, end renewal, release leases, and keep or remove ready state based on remaining Stream/PEL work.

Default retries are 3, timeout is 30 minutes, and timeout ACKs after marking failure. Session and tenant caps default to 1 and 4 and are coordinated through shared Redis lease state across Worker replicas.

Session and queue deletion clean the session Stream, registry, ready, inflight, generation, and tenant mapping.

## 12. Summary Lane

- Stream: `pipeline:summaries`
- Group: `summary-workers`
- Default concurrency: 2
- Default retries: 2
- Default timeout: 180 seconds

Generation starts only after the source is completed, at least one parent chunk exists, and the summary queue is available.

`DocumentSummary` is unique by `(source, doc_id)`. `content_version` is based on parent chunk IDs and text. The same version is not regenerated while pending, processing, or completed. Content changes replace the artifact.

Long documents use a map-reduce style segment summary followed by a final profile. Summary failure does not modify the source document.

## 13. Graph Lane

- Stream: `pipeline:graph`
- Group: `graph-workers`
- Global default: disabled
- Requires global and KB switches

1. Check switches and queue after document completion.
2. Increment `Document.graph_attempt`.
3. Create a `GraphExtractJob`.
4. Select parent or child chunks by configuration.
5. Enqueue one task per chunk.
6. Every success or terminal failure decrements the pending count exactly once.
7. When the count reaches zero, mark job and document graph state completed.

`graph_attempt` isolates stale work after re-indexing. Enqueue failures release a slot immediately. Retries exhausted and poison messages enter the graph DLQ and decrement the count. Housekeeping marks stuck jobs failed.

The graph Worker currently shares the Worker OS process with document processing. Its isolation boundary is the separate Stream, loop, and semaphore.

## 14. Cross-Store Consistency

| Failure point | Resulting state | Recovery |
|---|---|---|
| MinIO succeeds, DB commit fails | Object without row | Request compensation and startup reconciliation |
| DB commit succeeds, enqueue fails | Pending document without task | Formal fallback or operator retry |
| Milvus succeeds, final DB commit fails | Vectors without chunk rows | Delete by `doc_id` |
| Completed DB, crash before ACK | Completed row with PEL message | Redelivery skips and ACKs |
| Worker hard crash | Processing row with PEL message | Safe-idle claim and re-run |
| DB deletion then crash | External remnants remain | Later reconciliation or repeated cleanup |
| Summary failure | Source remains completed | Failed summary or reschedule |
| Graph failure | Source remains completed | Failed job or retry |

Startup reconciliation deletes local historical orphans and MinIO objects without corresponding database rows after a grace period.

## 15. Capacity and Failure Domains

| Backpressure point | Purpose |
|---|---|
| Upload size limit | Bound request memory and object size |
| Per-session pending-file cap | Stop one session from accumulating unbounded attachments; default 20 |
| KB/session chunk cap | Stop oversized ingest before Embedding |
| Document created-task count | Bound waiting coroutines and DB lookups |
| Session created-task count | Prevent pre-consumption when execution capacity is exhausted |
| Document processing semaphore | Bound concurrent documents |
| Session processing semaphore | Bound concurrent attachments |
| Slow lane semaphore | Reserve capacity for normal files |
| Document Embedding pool | Protect the document batch service |
| Session Embedding pool | Reserve independent process-local concurrency for interactive work |
| OCR/ASR semaphores | Protect external services |
| Entity leases and dynamic cap | Prevent one KB or session from monopolizing the pool |
| Session tenant cap | Prevent one tenant's sessions from occupying every interactive slot |
| Circuit breaker | Stop repeated failure during sustained Embedding outage |

| Failure | Impact | Default behavior |
|---|---|---|
| Redis unavailable | No durable formal enqueue; session upload fails; cache and events degrade | Formal fallback; session 503 |
| MinIO unavailable | Upload and Worker download fail | Upload failure or task retry |
| Embedding unavailable | Main processing cannot finish | Wait, retry, and circuit breaker |
| OCR unavailable | Scanned or image pages cannot be recognized | Fallback provider or text-only continuation |
| Milvus unavailable | Writes and retrieval fail | Retry writes; degrade retrieval routes |
| PostgreSQL unavailable | Authorization and state unavailable | Main chain cannot safely progress |
| Neo4j unavailable | Graph unavailable | Main ingestion and formal retrieval unaffected |
| Summary LLM unavailable | Summary delayed or failed | Source document unchanged |

## 16. Observability

Document signals:

- Status, progress, progress message, and error.
- Child chunk count.
- Graph status.

Session attachment signals:

- Status, progress, progress message, and error.
- Child chunk count.

Queue signals:

- Ready KB count and active leases.
- Ready session count and active session leases.
- Stream length, PEL, and DLQ.
- Retry count and last error.
- Lease renewal failure.

`oldest_wait_ms` is currently a compatibility field. Operators must correlate ready and inflight state, task creation time, and logs for real wait analysis.

`GET /api/system/session-upload-stats` exposes session-lane `stream_length / pending_count / active_workers / dlq_length / ready_sessions / active_session_leases`. A drained lane has `ready_sessions=0` and `active_session_leases=0`.

Document pipeline logs include `trace_id`, `doc_id`, stage, duration, input and output size, and slow-stage markers. Session logs use `session_id`, `file_id`, tenant scope, retry count, and lease token.

## 17. Key Defaults

| Configuration | Default | Purpose |
|---|---:|---|
| `PIPELINE_MAX_CONCURRENT` | 4 | Global document processing concurrency |
| `PIPELINE_FAIR_TARGET_PARALLELISM` | 4 | Fair scheduling cluster target |
| `PIPELINE_KB_MAX_INFLIGHT` | 4 | Per-KB inflight cap |
| `PIPELINE_FAIR_LEASE_TTL_SECONDS` | 90 | Lease TTL |
| `PIPELINE_FAIR_LEASE_RENEW_SECONDS` | 30 | Lease renewal |
| `PIPELINE_MAX_RETRIES` | 3 | Application retry cap |
| `PIPELINE_TASK_TIMEOUT_MINUTES` | 60 | Per-document timeout |
| `PIPELINE_CLAIM_MIN_IDLE_MINUTES` | 65 | PEL claim floor |
| `PIPELINE_SLOW_LANE_MIN_MB` | 10 | Slow-lane threshold |
| `PIPELINE_SLOW_MAX_CONCURRENT` | 1 | Slow lane concurrency |
| `PIPELINE_EMBED_BATCH_SIZE` | 32 | Embedding batch size |
| `PIPELINE_EMBED_CONCURRENCY` | 4 | Document-process Embedding concurrency |
| `PIPELINE_EMBED_PER_DOC_CONCURRENCY` | 2 | Per-document Embedding concurrency |
| `PIPELINE_OCR_CONCURRENCY` | 4 | Global OCR concurrency |
| `PIPELINE_ASR_CONCURRENCY` | 2 | Global ASR concurrency |
| `SESSION_UPLOAD_EMBEDDED_WORKER_ENABLED` | false | Run Session Worker inside the document Worker |
| `SESSION_UPLOAD_MAX_CONCURRENT` | 4 | Session Worker process concurrency |
| `SESSION_UPLOAD_TARGET_PARALLELISM` | 4 | Session cluster target concurrency |
| `SESSION_UPLOAD_SESSION_MAX_INFLIGHT` | 1 | Per-session inflight cap |
| `SESSION_UPLOAD_TENANT_MAX_INFLIGHT` | 4 | Per-tenant inflight cap |
| `SESSION_UPLOAD_LEASE_TTL_SECONDS` | 90 | Session lease TTL |
| `SESSION_UPLOAD_LEASE_RENEW_SECONDS` | 30 | Session lease renewal |
| `SESSION_UPLOAD_POLL_MS` | 100 | Fair polling interval |
| `SESSION_UPLOAD_MAX_PENDING_FILES_PER_SESSION` | 20 | Queued/processing attachment cap |
| `SESSION_UPLOAD_EMBED_CONCURRENCY` | 2 | Session Embedding concurrency |
| `SESSION_UPLOAD_EMBED_PER_TASK_CONCURRENCY` | 1 | Per-attachment Embedding concurrency |
| `SESSION_UPLOAD_MAX_RETRIES` | 3 | Session retry cap |
| `SESSION_UPLOAD_TASK_TIMEOUT_MINUTES` | 30 | Session timeout |
| `GRAPH_EXTRACT_CONCURRENCY` | 2 | Graph extraction concurrency |
| `GRAPH_EXTRACT_MAX_RETRIES` | 3 | Graph task retry cap |

Upload and chunk limits come from tenant and platform configuration, not pipeline constants.

## 18. Verification Surface

Relevant focused tests:

- `test_fair_scheduler.py`
- `test_pipeline_queue.py`
- `test_fair_ingestion_behavior.py`
- `test_migrate_fair_ingestion_queues.py`
- `test_ingestion_lock_safety.py`
- `test_session_upload_queue.py`
- `test_session_upload_worker.py`
- `test_session_upload_enqueue.py`
- `test_session_upload_embedding_pool.py`
- `test_pipeline_empty_document.py`
- `test_pipeline_text_safety.py`
- `test_session_upload_process_task.py`
- `test_pdf_scan_text_layer.py`
- `test_docx_loader.py`

Documentation-only changes do not require the full backend suite. Queue, state, storage, or processing changes should run the narrowest relevant tests and report the actual commands.

## 19. Known Boundaries

- Formal duplicate detection is not a database uniqueness constraint; concurrent uploads can race.
- Redis fallback for formal files has weaker durability than the Worker path.
- PEL recovery waits for a safe idle period, so hard-crash recovery may take about one task timeout cycle.
- Formal document fairness has only the KB axis. Session attachments use session and tenant axes.
- Session pending-file admission is a soft query-based cap, not a database-enforced concurrent limit.
- Real oldest wait time is not yet exposed.
- Process-local Embedding semaphores do not enforce cluster-wide limits across Worker replicas.
- A dedicated Session Worker isolates process resources, not shared PostgreSQL, Redis, MinIO, Milvus, or model-service failures.
- External cleanup after deletion depends on asynchronous work or later compensation.
- Summary and graph are best-effort derived products without distributed transactions.
- Event vectors use one collection per KB, which increases collection count at large KB scale.

Potential evolution:

- Enforce `(kb_id, file_hash)` uniqueness with conflict handling.
- Add document tenant caps and real wait metrics.
- Add a durable cleanup outbox for external indexes and objects.
- Add database-enforced or atomically reserved session attachment quotas.
- Move event vectors to a shared collection with a partition key.
- Add automated migration acceptance and continued observability.

These are candidates, not current behavior.

## 20. Implementation Map

| Responsibility | Main modules |
|---|---|
| Document API and admission | `backend/app/api/document.py` |
| Session attachment API | `backend/app/api/session_upload.py` |
| Object storage | `backend/app/storage/object_store.py` |
| Document state and chunk models | `backend/app/schema/db.py` |
| Fair scheduler | `backend/app/pipeline/fair_scheduler.py` |
| Generic fair Stream queue | `backend/app/pipeline/fair_queue.py` |
| Formal task queue | `backend/app/pipeline/queue.py` |
| Generic Stream mechanics | `backend/app/pipeline/stream_queue.py` |
| Document Worker | `backend/app/pipeline/worker.py` |
| Pipeline | `backend/app/pipeline/pipeline.py` |
| Progress | `backend/app/pipeline/progress.py` |
| Structured logging | `backend/app/pipeline/logging.py` |
| Session service, queue, and Worker | `backend/app/session_upload/` |
| Dedicated Session Worker entry | `backend/app/session_upload/worker_main.py` |
| Summary lane | `backend/app/summary/` |
| Graph lane | `backend/app/pipeline/graph/` |
| Formal and session Milvus | `backend/app/storage/milvus.py` |
| Event vectors | `backend/app/storage/milvus_event_store.py` |
| Session migration and operations | `backend/scripts/migrate_fair_ingestion_queues.py`, `docs/session-upload-fair-queue.md` |

