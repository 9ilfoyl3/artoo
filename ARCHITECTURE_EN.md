# Artoo Architecture

> Status: current implementation baseline
>
> Updated: 2026-12-09
>
> Scope: Artoo core backend, frontend, retrieval, Agent, file processing, and deployment topology

This document is the long-term entry point for Artoo's architecture. It explains the system boundaries, responsibilities, and runtime invariants. The detailed file lifecycle is maintained separately in [File Processing Lifecycle Design](docs/architecture/file-processing-lifecycle.en.md).

## 1. Document Authority

Artoo separates runtime documentation, wire contracts, deployment guidance, and change proposals:

| Source | Purpose | Current runtime authority |
|---|---|---|
| This document | System overview, module boundaries, data ownership, cross-cutting design | Yes |
| [File lifecycle](docs/architecture/file-processing-lifecycle.en.md) | Admission, formal and session fair queues, Worker execution, states, retries, deletion | Yes |
| [Session upload fair queue runbook](docs/session-upload-fair-queue.md) | Session attachment deployment, observability, migration, rollback | Yes, for operations |
| [Open API](artoo-open-api.md) | HTTP, SSE, WebSocket, and MCP contracts | Yes |
| [Deployment guide](deploy/DEPLOY.md) | Production deployment, upgrades, backup, operations | Yes |
| [.agents/notes](.agents/notes/README.md) | Delivered decisions, alternatives, consequences, verification | Yes, at decision granularity |
| [.kiro/specs](.kiro/specs) | Change-specific requirements, designs, and tasks | Only when absorbed into code and Agent Notes |

Maintenance rules:

1. Update affected architecture boundaries when runtime behavior changes.
2. Create or update an Agent Note for a decision change; do not silently rewrite a historical decision.
3. Update the Open API together with protocol changes.
4. Treat `.kiro/specs` as a working design history, not the sole source of shipped behavior.

## 2. System Goals

Artoo is a self-hostable Agentic RAG platform with these goals:

- Use an evidence-first ReAct Agent to drive retrieval, deep reading, and tool use.
- Ingest multi-format files and web articles without coupling heavy processing to API requests.
- Combine dense, sparse, BM25, and optional graph recall into a tunable and degradable retrieval chain.
- Support multi-tenancy, knowledge-base authorization, session attachments, Open APIs, MCP, audit, and administration.
- Isolate failures in model services, Redis, object storage, vector storage, or graph storage.

## 3. Runtime Topology

```mermaid
flowchart LR
    UI[React Web]
    API[FastAPI API]
    OPEN[Open API / MCP Client]
    MCP[Artoo MCP Server]
    WORKER[Document / Auxiliary Worker]
    SESSION_WORKER[Session Upload Worker]
    PG[(PostgreSQL)]
    REDIS[(Redis)]
    MINIO[(MinIO / S3)]
    MILVUS[(Milvus)]
    NEO[(Neo4j, optional)]
    MODELS[LLM / Embedding / Rerank / OCR / ASR]

    UI --> API
    OPEN --> API
    MCP --> API
    API --> PG
    API --> REDIS
    API --> MINIO
    API --> MILVUS
    API --> MODELS
    REDIS --> WORKER
    REDIS --> SESSION_WORKER
    WORKER --> PG
    WORKER --> MINIO
    WORKER --> MILVUS
    WORKER --> NEO
    WORKER --> MODELS
    SESSION_WORKER --> PG
    SESSION_WORKER --> MINIO
    SESSION_WORKER --> MILVUS
    SESSION_WORKER --> MODELS
```

- The API process owns authentication, authorization, resource management, chat entry points, SSE, WebSocket, task admission, and light read paths.
- The document and auxiliary Worker process owns formal document indexing, summary generation, and graph extraction.
- Session attachments default to a dedicated `session-upload-worker` process with a separate event loop, thread pool, database pool, and Embedding semaphore pool.
- Formal documents are scheduled fairly by `kb_id`; session attachments are scheduled fairly by `session_id` with an optional tenant-level in-flight cap.
- PostgreSQL owns business state.
- MinIO owns source objects, thumbnails, and session attachments.
- Milvus owns rebuildable retrieval indexes.
- Redis owns coordination, caches, and cross-process events.
- Neo4j owns the optional derived knowledge graph.

## 4. Layers

### 4.1 Access

Provides OpenAI-compatible chat and SSE, REST administration, document and session APIs, session upload WebSocket events, and the outbound Artoo MCP Server. Protocol and authorization concerns stay here.

Document ingestion can fall back to a bounded API-process task when Redis is unavailable. Session attachment upload fails fast instead of silently losing accepted work. Session admission also limits `queued + processing` files per chat session before writing to MinIO and returns `429 session_upload_queue_full` when the cap is reached.

### 4.2 Identity and Authorization

Uses fixed `admin / member` roles plus knowledge-base ownership, visibility, grants, and organization permissions. JWT, three API key types, AK/SK signing, replay protection, and audit are supported.

Session ownership is limited to the acting user and is not bypassed by super-admin status. Milvus tenant fields are for operational slicing, not authorization.

### 4.3 Knowledge and Files

Core records:

- `KnowledgeBase`, `Folder`, `Document`, and `Chunk` for formal knowledge bases.
- `SessionFile` and `SessionChunk` for chat attachments.
- `DocumentSummary` for durable summary artifacts.

Formal files use MinIO as the source-of-truth object store, PostgreSQL as the state and text source, and Milvus as a rebuildable index. Session attachments reuse the same separation with separate metadata tables, a fair queue scheduled by `session_id`, a dedicated Worker process, and a separate vector collection.

### 4.4 Retrieval

```mermaid
flowchart LR
    Q[Query] --> D[Dense]
    Q --> S[Sparse]
    Q --> B[BM25]
    Q --> G[Graph, optional]
    D --> RRF[RRF Fusion]
    S --> RRF
    B --> RRF
    G --> RRF
    RRF --> RR[Rerank]
    RR --> CS[Composite Score]
    CS --> MMR[MMR]
    MMR --> P[Parent Expansion]
```

- Dense, sparse, and BM25 are the base routes.
- Each route can degrade to empty without blocking the remaining routes.
- Graph is an optional fourth route controlled by global and knowledge-base switches.
- RRF merges routes; rerank, composite scoring, MMR, and parent expansion produce the final context.
- One effective configuration snapshot is used for a single retrieval call.

Milvus uses shared physical collections, a partition key, and one collection per vector dimension:

- Formal KBs: `<base>_<dim>` partitioned by `kb_id`.
- Session files: a separate `<session_base>_<dim>` partitioned by `session_id`.
- Delete operations span all dimensions for the same base to avoid stale vectors after model changes.
- The current deployment uses Milvus 2.5.4 because BM25 depends on Milvus 2.5 functions.

### 4.5 Agent

The Agent includes the ReAct loop, tool registry and execution, evidence registration, three-tier context management, bounded parallel tool calls, and SSE events for thinking, tool calls, results, references, token usage, and errors.

Agent failures can degrade to the hybrid path or retrieval-only output. Degradation state is returned per call and must not rely on mutable shared instance state.

### 4.6 Model Capabilities

LLM, Embedding, Rerank, OCR, and ASR are external HTTP capabilities behind provider abstractions. Model and OCR/ASR managers support hot reload. In-flight work keeps its old snapshot; new work uses the new configuration. Formal documents and session attachments use separate process-level Embedding semaphore pools so interactive attachments do not contend with document batch ingestion inside one process.

## 5. Data Ownership and Consistency

| Store | Authoritative content | Rebuildable | Role |
|---|---|---|---|
| PostgreSQL | Tenants, permissions, KBs, document state, chunk text, sessions, configuration, job ledgers | No | Business source of truth |
| MinIO | Source files, thumbnails, session attachments | No | Object source of truth |
| Milvus | Vectors and retrieval text copies | Yes | Derived index |
| Redis | Streams, leases, ready/inflight state, caches, invalidation events | Mostly | Coordination |
| Neo4j | Entities, relations, events, graph query state | Yes | Derived graph |

Consistency rules:

1. Upload writes the object before committing metadata and compensates by deleting the object if metadata commit fails.
2. The Worker commits chunk text and terminal document state after the processing unit completes.
3. Milvus writes occur before the final database commit. Failures and cancellation clean vectors by `doc_id`.
4. Re-indexing deletes old vectors by `doc_id` before writing new ones.
5. Startup reconciliation removes MinIO orphans after a grace period.
6. External index cleanup is asynchronous and compensating. The system favors recoverable main-path progress over cross-store atomicity.

## 6. File Entry Points

Formal KBs support single upload, web article import, folder upload, single or batch retry, and single or batch deletion. Chat sessions accept immediate `queued` attachments, schedule them fairly by `session_id`, enforce per-session and per-tenant in-flight caps, emit WebSocket progress, and use list snapshots for reconnect reconciliation.

See [File Processing Lifecycle Design](docs/architecture/file-processing-lifecycle.en.md) for queues, state machines, recovery, and side lanes.

## 7. Query and Session Flow

Quick answer mode performs one hybrid retrieval and one answer generation. Agent mode performs multi-round retrieval and tool use under bounded iterations and context.

Chat history is persisted in PostgreSQL. Messages may snapshot session attachments. Session attachments are read deterministically by the Agent and do not compete with formal KB ranking.

SSE event shapes and ordering are external contracts documented in [Open API](artoo-open-api.md).

## 8. Deployment Boundaries

The single-host Compose topology contains frontend, backend, worker, session-upload-worker, migration, PostgreSQL, Redis, MinIO, Milvus/etcd, and optional Neo4j.

Production upgrades stop both Workers and Backend, run one migration, then recreate application containers. Startup verifies database readiness rather than letting multiple replicas run DDL concurrently.

Both document and session fair-scheduling target parallelism values are cluster-wide targets, not per-replica interpretations. Scaling replicas requires checking PostgreSQL connections, Redis scheduling state, and the combined capacity of the document and session Embedding pools. `SESSION_UPLOAD_EMBEDDED_WORKER_ENABLED=true` is only for development or controlled rollback.

## 9. Observability

Primary signals:

- Document state, progress, errors, chunk count, and graph state.
- Session file state and progress.
- Redis stream length, PEL, DLQ, ready KBs, ready sessions, active leases, and active session leases.
- Structured pipeline logs by `trace_id`, `doc_id`, stage, duration, and output size.
- Graph job and summary artifact state.
- SSE and WebSocket events.

Critical alerts include sustained ready-KB or ready-session counts, saturated entity or tenant caps, lease renewal failures, DLQ growth, PEL backlog, model-service errors, Milvus load or delete failures, and MinIO orphan growth.

## 10. Known Boundaries

- Document deduplication is an application-level hash lookup inside one KB, not a strong concurrent uniqueness constraint.
- Redis failure allows formal document ingestion to fall back to API-process background tasks with weaker durability than the Worker path.
- Formal document fairness currently has only the `kb_id` axis. Session attachments use `session_id` plus an optional tenant cap.
- Session attachments default to one in-flight task per session and four per tenant. These are caps, not fixed reservations.
- Process-local Embedding semaphores cannot enforce a cluster-wide provider limit across Worker replicas; a shared gateway or provider quota is still required.
- `oldest_wait_ms` is currently a compatibility field and does not expose real oldest wait time.
- Document deletion commits database removal before asynchronous external cleanup. A crash can leave external remnants for later compensation.
- Event vectors currently use one collection per knowledge base, unlike the shared block-vector topology.

## 11. Change Checklist

1. Keep this document accurate.
2. Update the file lifecycle design when admission, queue, processing, state, or cleanup changes.
3. Update the Open API for wire changes.
4. Add or update an Agent Note for a durable decision.
5. Run the narrowest relevant tests.
6. Re-check tenant isolation, idempotency, terminal-state reachability, and degradation behavior.

## 12. Document Map

| Topic | Document |
|---|---|
| Current architecture | This document |
| File lifecycle | [docs/architecture/file-processing-lifecycle.en.md](docs/architecture/file-processing-lifecycle.en.md) |
| Session upload fair queue runbook | [docs/session-upload-fair-queue.md](docs/session-upload-fair-queue.md) |
| External API and events | [artoo-open-api.md](artoo-open-api.md) |
| Deployment | [deploy/DEPLOY.md](deploy/DEPLOY.md) |
| Delivery | [deploy/DELIVERY.md](deploy/DELIVERY.md) |
| Decision records | [.agents/notes/README.md](.agents/notes/README.md) |
| Change workspaces | [.kiro/specs](.kiro/specs) |

