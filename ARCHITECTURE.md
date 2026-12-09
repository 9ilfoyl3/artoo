# Artoo 设计文档

> 状态：当前实现基线
>
> 更新时间：2026-12-09
>
> 适用范围：Artoo 核心后端、前端、检索、Agent、文件处理与部署拓扑

本文是 Artoo 的长期架构入口，回答“系统由哪些部分组成、各层职责是什么、运行时不变量是什么”。文件处理生命周期的细节单独维护在 [文件处理生命周期设计](docs/architecture/file-processing-lifecycle.zh.md)。

## 1. 文档权威边界

Artoo 的设计资料按用途分层，避免把提案、实现事实和外部契约混在一起：

| 资料 | 负责内容 | 是否代表当前运行行为 |
|---|---|---|
| 本文 | 当前系统总览、模块边界、数据归属、跨链路设计 | 是 |
| [文件处理生命周期设计](docs/architecture/file-processing-lifecycle.zh.md) | 文件接入、正式文档与会话附件的公平队列、Worker、处理阶段、状态、重试和删除 | 是 |
| [会话附件公平队列运行手册](docs/session-upload-fair-queue.md) | 会话附件队列部署、观测、迁移与回滚 | 是，按运维场景 |
| [Open API](artoo-open-api.md) | 对外 HTTP、SSE、WebSocket 和 MCP 契约 | 是 |
| [部署手册](deploy/DEPLOY.md) | 生产部署、升级、备份和运维流程 | 是 |
| [.agents/notes](.agents/notes/README.md) | 已交付决策的原因、取舍、后果和验证记录 | 是，按决策粒度 |
| [.kiro/specs](.kiro/specs) | 特定改造的提案、需求和任务工作区 | 仅在已被代码和 Agent Note 吸收时代表当前行为 |

维护规则：

1. 运行行为变化时，先更新当前架构文档中受影响的边界。
2. 架构决策变化时，新增或更新 Agent Note，不把历史 note 静默改写成另一个决定。
3. 协议变化时，同时更新 Open API 和相关示例。
4. `.kiro/specs` 可以保留提案原文，但它不是当前运行时的唯一权威。

## 2. 系统目标

Artoo 是一个可私有化部署的知识库与 Agentic RAG 平台，核心目标如下：

- 以证据优先的 ReAct Agent 组织检索、深读和工具调用。
- 支持多格式文件与网页链接入库，并将解析、向量化和索引从 API 请求中解耦。
- 同时提供稠密、稀疏、BM25 与可选图谱召回，形成可调参、可降级的混合检索链路。
- 支持多租户、知识库权限、会话级附件、Open API、MCP、审计和平台治理。
- 在模型服务、Redis、对象存储、向量库或图谱库局部故障时，将影响限制在对应故障域内。

非目标：

- 不把外部 LLM、Embedding、Rerank、OCR、ASR 服务内嵌到 Artoo 进程。
- 不以固定编排替代 Agent 的工具选择和停止判断。
- 不把 Redis 当作业务数据的长期真源，也不把 Milvus 当作文本与元数据的权威存储。

## 3. 运行时拓扑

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

运行角色：

- API 进程负责鉴权、权限、资源管理、会话、查询入口、SSE、WebSocket、任务入队和轻量读路径。
- 文档与辅助 Worker 进程负责正式文档建索引、摘要生成和图谱抽取。会话附件默认由独立的 `session-upload-worker` 进程建索引，使用独立事件循环、线程池、数据库连接池和 Embedding 并发池。
- 正式文档按 `kb_id` 公平调度；会话附件按 `session_id` 公平调度，并叠加可选租户级在途上限。
- PostgreSQL 保存业务真源和状态机。
- MinIO 保存源文件、缩略图和会话附件原件。
- Milvus 保存可重建的检索产物。
- Redis 保存任务协调状态、缓存与跨进程事件。
- Neo4j 保存可选的知识图谱派生产物。

## 4. 分层与模块边界

### 4.1 接入层

主要能力：

- OpenAI 兼容 Chat API 与 SSE。
- Admin、知识库、文档、会话、模型配置、OCR/ASR、MCP、API Key 等 REST API。
- 会话附件 WebSocket 状态推送。
- 对外 MCP Server。

接入层只负责身份、权限、参数、错误语义和协议转换。耗时处理通过 Redis 或明确的异步链路移交给 Worker。文档上传在 Redis 不可用时有受限的进程内降级路径；会话附件上传则快速失败，不静默丢任务。会话附件还会在写对象存储前检查单会话 `queued + processing` 文件数，超限返回 `429 session_upload_queue_full`。

### 4.2 应用与权限层

核心职责：

- 固定角色 `admin / member` 加知识库归属轴授权。
- 知识库可见性、点对点共享、组织权限、超级管理员内容边界。
- JWT、三类 API Key、AK/SK 签名、防重放和审计。
- 会话归属只允许本人访问，不因超级管理员身份绕过内容边界。

权限判断以 PostgreSQL 资源元数据和统一授权函数为准。Milvus 的 `tenant_id` 字段用于运维切分，不承担授权判断。

### 4.3 文件与知识管理层

主要对象：

- `KnowledgeBase`：知识库归属、可见性、配置和统计。
- `Folder`：知识库内层级目录。
- `Document`：正式知识库文档元数据、状态、进度、哈希和图谱状态。
- `Chunk`：父块和子块文本及检索元数据。
- `SessionFile / SessionChunk`：会话级临时文件和文本。
- `DocumentSummary`：持久化的摘要与发现元数据。

正式知识库文件以 MinIO 为原件真源，以 PostgreSQL 为状态真源，以 Milvus 为检索索引。会话附件采用相同的原件与状态分离方式，但使用独立的元数据表、按 `session_id` 公平调度的队列、独立 Worker 进程和 Milvus collection。

### 4.4 检索层

正式知识库的主检索链路：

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

设计要点：

- Dense、Sparse、BM25 是基础三路，任何一路异常时按路降级，不阻断其余路。
- 图谱是可选第四路，只有全局开关、知识库开关和存储可用时才注入。
- RRF 负责合并不同来源，Rerank 负责精排，Composite Score 保留基础分与来源先验，MMR 负责去冗余，父块扩展负责为回答提供完整上下文。
- 每次检索读取一份生效配置快照，避免同一次请求内参数漂移。
- 检索结果缓存和 Milvus collection load 缓存通过跨进程失效广播协调。

Milvus 使用“共享物理 collection + Partition Key + 按向量维度分表”：

- 正式库：`<collection_base>_<dim>`，Partition Key 为 `kb_id`。
- 会话附件：独立的 `<session_collection_base>_<dim>`，Partition Key 为 `session_id`。
- 删除操作遍历同一 base 下所有维度 collection，避免换模型后留下旧维度孤儿向量。
- 当前部署使用 Milvus 2.5.4，BM25 依赖 2.5 的 Function 能力。

### 4.5 Agent 层

Agent 由以下部分组成：

- ReAct 引擎：Think → Act → Observe 循环。
- 工具注册表：知识检索、关键词匹配、分块列举、文档深读、附件读取、摘要、网页搜索、计算、技能读取、MCP 工具等。
- 证据登记与引用整理。
- 三层上下文管理：Token 估算、Usage 增量追踪、LLM 摘要合并与分组截断。
- 并行工具调用的全局上限与只读工具分组。
- SSE 事件：思考、工具调用、工具结果、引用、Token 使用和错误。

Agent 失败时允许降级到 hybrid 快路径或纯检索结果，但降级状态必须通过本次调用的局部结果向上传递，不能依赖共享实例标志。

### 4.6 模型与能力配置层

模型能力通过 Provider 抽象接入外部 HTTP 服务：

- LLM：OpenAI 兼容服务与 Ollama。
- Embedding：稠密向量和可选稀疏向量。
- Rerank：远程排序服务。
- OCR：多 Provider、默认和 fallback，按 Provider 能力准备输入。
- ASR：OpenAI 兼容语音转写。

ModelManager 和 OCR/ASR Manager 支持运行时热重载。正在执行中的调用继续使用旧快照，新任务使用新配置；热重载通过失效总线通知其他进程。正式文档和会话附件使用独立的进程级 Embedding semaphore pool，避免交互式附件与大文件批处理互相抢占进程内并发额度。

## 5. 数据归属与一致性

| 存储 | 权威内容 | 可重建 | 一致性角色 |
|---|---|---|---|
| PostgreSQL | 租户、权限、知识库、文档状态、块文本、会话、配置、任务台账 | 否 | 业务真源 |
| MinIO | 源文件、缩略图、会话附件原件 | 否 | 原件真源 |
| Milvus | 向量与检索用文本副本 | 是 | 派生索引 |
| Redis | Stream、租约、ready/inflight、缓存、失效广播 | 多为是 | 协调与短期状态 |
| Neo4j | 实体、关系、事件与图查询结果 | 是 | 派生图谱 |

跨存储一致性采用以下原则：

1. 上传先写对象存储，再提交元数据；数据库提交失败时立即补偿删除对象。
2. Worker 在完整处理单元结束后统一提交块文本与完成状态。
3. Milvus 写入发生在最终数据库提交之前；提交失败或取消时按 `doc_id` 清理孤儿向量。
4. 再次处理同一文档前先按 `doc_id` 清理旧向量，保证重试幂等。
5. 启动期对账删除超过宽限期的 MinIO 孤儿对象。
6. 外部索引清理是异步或补偿式操作，系统优先保证主链路可恢复，而不是跨存储原子事务。

## 6. 文件处理入口

正式知识库支持：

- 单文件上传。
- 网页或公众号文章转存为 Markdown。
- 文件夹批量上传。
- 单篇和批量重试。
- 单篇和批量删除。

会话对话支持：

- 上传后立即返回 `queued`，由独立会话附件公平队列和 `session-upload-worker` 建索引。
- 调度器按 `session_id` 最久未服务轮转，并同时限制单会话与单租户在途数。
- WebSocket 推送状态和进度，列表接口作为断线重连快照。

文件处理细节、状态机、正式文档快慢道、按知识库和会话公平调度、租户 cap、PEL 恢复、DLQ、摘要和图谱旁路，见 [文件处理生命周期设计](docs/architecture/file-processing-lifecycle.zh.md)。

## 7. 查询与会话链路

查询链路分为两类：

- 快速问答：单轮 hybrid 检索加一次回答生成。
- 智能推理：ReAct Agent 多轮检索、工具调用、证据整理和终止判断。

会话历史持久化到 PostgreSQL，消息可以绑定会话文件快照。会话附件不参与正式知识库排序竞争，Agent 通过读取附件工具确定性读取整篇附件文本。

SSE 事件是外部协议的一部分。事件结构、增量顺序和恢复行为以 [Open API](artoo-open-api.md) 为准。

## 8. 部署与运行边界

单机 Compose 拓扑包含：

- `frontend`
- `backend`
- `worker`
- `session-upload-worker`
- `migrate`
- `postgres`
- `redis`
- `minio`
- `milvus`、`etcd`
- 可选 `neo4j`

生产升级先停止文档 Worker、会话附件 Worker 和 Backend，再执行一次性迁移，随后重建应用容器。数据库迁移串行化，应用进程启动时只验证连接，避免多副本并发 DDL。

文档 Worker 和会话附件 Worker 的 `*_TARGET_PARALLELISM` 都是集群目标，不应按单进程理解。扩大 Worker 副本时，需要同时检查 PostgreSQL 连接上限、Redis 调度状态，以及文档 Embedding 池和会话附件 Embedding 池之和是否超过模型服务容量。`SESSION_UPLOAD_EMBEDDED_WORKER_ENABLED=true` 只用于开发或受控回滚，不是默认生产拓扑。

## 9. 可观测性

当前主要观测面：

- 文档 `status / progress / progress_message / error_message / chunk_count / graph_status`。
- 会话文件 `status / progress / progress_message / error_message / chunk_count`。
- Redis Stream 长度、PEL 数、DLQ 数、ready KB 数、ready session 数、active lease 数和会话租约数。
- 结构化 pipeline 日志中的 `trace_id / doc_id / stage / duration_ms / input_size / output_size`。
- 知识图谱抽取台账和摘要制品状态。
- SSE 与 WebSocket 事件。

需要重点监控：

- `ready_kbs` 长期不降、单 KB `active_leases` 饱和或租约续期失败。
- `ready_sessions` 长期不降、单会话或单租户 cap 持续命中、会话租约续期失败。
- `GET /api/system/session-upload-stats` 中的 Stream、PEL、DLQ、ready session 和 active session lease。
- DLQ 增长和归档前的最后错误。
- PEL 积压，尤其是硬崩溃后需等待安全 idle 阈值才回收的任务。
- Embedding、OCR、ASR 的远程服务错误率和限流。
- Milvus collection load 与删除失败。
- MinIO 孤儿对象数量。

## 10. 当前已知边界

- 文档去重是知识库内的应用层哈希查询，不提供跨并发上传的强唯一约束。
- Redis 不可用时，文档入库可以降级到 API 进程内后台任务，但该路径受进程内并发限制，持久性和可观测性弱于 Worker 路径。
- 正式文档公平调度当前只有 `kb_id` 轴，不提供文档租户级公平上限；会话附件公平调度有 `session_id` 和可选租户轴。
- 会话附件默认每个会话最多 1 个在途任务，单租户默认最多 4 个。它们是上限，不是固定预留。
- 进程级 Embedding semaphore 不能约束多个 Worker 副本的集群总并发，生产仍需模型网关或服务侧配额。
- 队列统计中的 `oldest_wait_ms` 当前为兼容字段，真实最老等待时间尚未暴露。
- 文档删除采用数据库先行、外部索引异步清理。进程在异步清理前崩溃时，外部残留依赖后续补偿或再次删除处理。
- 图检索事件向量当前按知识库创建独立 collection，与正式块向量采用不同的扩展模型。

## 11. 变更检查清单

涉及运行时、协议、持久化或架构决策的变更至少检查：

1. 当前架构文档是否仍准确。
2. 文件生命周期文档是否受影响。
3. Open API 是否需要同步。
4. 是否需要新增或更新 Agent Note。
5. 是否补充对应后端测试、前端测试或部署验证。
6. 是否保持租户隔离、幂等、终态可达和降级边界。

## 12. 文档地图

| 主题 | 文档 |
|---|---|
| 当前系统总览 | 本文 |
| 文件处理生命周期 | [docs/architecture/file-processing-lifecycle.zh.md](docs/architecture/file-processing-lifecycle.zh.md) |
| 会话附件公平队列运行 | [docs/session-upload-fair-queue.md](docs/session-upload-fair-queue.md) |
| 对外 API 与事件 | [artoo-open-api.md](artoo-open-api.md) |
| 部署与升级 | [deploy/DEPLOY.md](deploy/DEPLOY.md) |
| 实施交付 | [deploy/DELIVERY.md](deploy/DELIVERY.md) |
| 决策记录 | [.agents/notes/README.md](.agents/notes/README.md) |
| 改造工作区 | [.kiro/specs](.kiro/specs) |

