# Artoo 文件处理生命周期设计

> 状态：当前实现基线
>
> 更新时间：2026-12-09
>
> 关联文档：[Artoo 设计文档](../../ARCHITECTURE.md) · [Open API](../../artoo-open-api.md) · [会话附件公平队列运行手册](../session-upload-fair-queue.md)

本文描述 Artoo 中“一个文件从进入系统到被删除”的完整生命周期，重点说明 API 准入、对象存储、数据库状态、Redis 队列、Worker 执行、处理阶段、失败恢复、旁路任务和删除补偿。本文是设计文档，不粘贴完整代码。

## 1. 范围与不变量

### 1.1 覆盖范围

覆盖以下文件来源：

- 正式知识库单文件上传。
- 正式知识库文件夹批量上传。
- 网页或公众号文章转存为 Markdown。
- 会话对话中的临时附件上传。
- 文档或会话附件的重试与删除。
- 文档完成后的摘要生成和图谱抽取旁路。

### 1.2 不覆盖

- 前端分片上传或断点续传协议。当前 API 接收完整 multipart 文件。
- 外部模型服务的内部实现。
- 对象存储、Redis、PostgreSQL、Milvus、Neo4j 的集群运维细节。
- MCP 工具返回文件的生命周期，除非该文件已经进入知识库或会话附件表。

### 1.3 核心不变量

1. **原件与状态分离**：文件字节以 MinIO 为真源，业务状态以 PostgreSQL 为真源，Milvus 只保存可重建的检索产物。
2. **处理异步化**：正式知识库文件进入 API 后只完成准入和入队，重处理在 Worker 中执行。
3. **至少一次投递**：Redis Stream 允许重复投递，系统通过状态检查、预写清理和终态提交实现幂等。
4. **单文件单任务**：一个正式文档或会话附件对应一个主处理任务，不在队列层把一个文件拆成多个入库子任务。
5. **公平调度**：正式文档按 `kb_id` 轮转；会话附件按 `session_id` 轮转，并同时受单会话和单租户在途 cap 约束。
6. **长事务隔离**：数据库事务不得覆盖 OCR、Embedding、Milvus 写入等长 I/O 阶段。
7. **状态终态可达**：成功、业务拒绝、超时、不可重试错误和毒消息最终都要落到明确终态。
8. **旁路零阻塞**：摘要和图谱是派生能力，失败不能回滚已完成的主入库结果。
9. **租户隔离**：文件元数据、块文本、队列任务和 Milvus 记录都带租户或知识库作用域；授权以 PostgreSQL 判定为准。
10. **删除优先响应**：删除先移除业务记录，再异步清理外部索引和对象；异常依赖后续补偿机制收敛。
11. **交互隔离**：会话附件默认使用独立 Worker 进程、事件循环、数据库连接池和 Embedding 并发池，不与正式文档大文件处理共享进程内执行资源。

## 2. 文件角色与存储模型

### 2.1 正式知识库文件

| 数据 | 存储 | 说明 |
|---|---|---|
| 源文件 | MinIO `{doc_id}.{ext}` | 长期原件真源，Worker 按此下载临时副本 |
| 缩略图 | MinIO `thumbnails/{doc_id}.png` | 预览增强，失败不阻断主流程 |
| 文档元数据 | PostgreSQL `documents` | 状态、哈希、目录、进度、错误、块数、图状态 |
| 父块和子块文本 | PostgreSQL `chunks` | 父子块关系、章节元数据、元素类型 |
| 向量 | Milvus 正式库 collection | 按 `kb_id` 分区，按向量维度分物理表 |
| 摘要 | PostgreSQL `document_summaries` | 异步生成的可检索摘要制品 |
| 图谱 | Neo4j，事件向量可选 Milvus | 独立派生能力 |

### 2.2 会话附件

| 数据 | 存储 | 说明 |
|---|---|---|
| 源文件 | MinIO `sessions/{session_id}/{file_id}.{ext}` | 会话附件原件 |
| 文件元数据 | PostgreSQL `session_files` | `queued / processing / completed / failed` |
| 父块和子块文本 | PostgreSQL `session_chunks` | 与正式库分表 |
| 向量 | Milvus 会话库 collection | 按 `session_id` 分区 |
| 摘要 | PostgreSQL `document_summaries` | `source=session-file` |

会话附件与正式知识库共享处理单元，但不共享知识库权限、不参与正式知识库排序，也不使用正式知识库队列。会话附件使用按 `session_id` 公平调度的交互 lane，并默认由独立 `session-upload-worker` 进程消费。

## 3. 端到端总览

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

正常路径的顺序是：

1. API 完成身份、权限、文件名、扩展名、大小和去重检查。
2. 原件写入 MinIO。
3. PostgreSQL 创建 `pending` 或 `queued` 记录。
4. Redis Stream 接收任务并标记知识库或会话 ready。
5. Worker 下载原件到临时文件。
6. Worker 执行 Load、OCR/ASR、Clean、Chunk、容量闸门、元数据、Embedding。
7. Worker 写 Milvus，随后在 PostgreSQL 写块文本和终态。
8. 完成后广播检索缓存失效，再非阻塞调度摘要和图谱。
9. 成功后 ACK 队列消息；失败时按类别重试或进入 DLQ。

## 4. 文件来源与准入

### 4.1 单文件上传

处理顺序：

1. 校验当前身份对知识库有写权限。
2. 校验文件名和扩展名。
3. 检查对象存储可用。
4. 读取完整文件内容并计算字节数。
5. 按租户生效上限检查文件大小。
6. 计算 SHA-256，在同一个知识库内按内容哈希查重。
7. 生成 `doc_id` 和对象 key。
8. 写 MinIO。
9. 创建 `Document(status=pending)`，提交知识库文档计数。
10. 生成缩略图，失败只记录警告。
11. 按文件大小选择快道或慢道并入队。
12. API 返回 `201` 和 `pending` 文档。

准入约束：

- 重复文件的响应状态是虚拟值 `duplicate`，不会创建另一个 `Document`。
- MinIO 写成功但数据库提交失败时，立即删除刚写入的对象。
- 当前上传 API 会将文件读入内存后处理，不是流式写入。
- 文件大小以租户生效配置为准，前端提示值不是权限判断依据。

### 4.2 网页链接转存

处理链路：

1. 校验知识库写权限。
2. 抓取网页并提取正文为 Markdown。
3. 以 `.md` 文件复用单文件入库。
4. 保留源 URL。
5. 优先使用文章封面图生成缩略图，失败时生成文字卡片。

网页抓取失败属于业务输入错误，返回明确 `422`，不创建文档记录。

### 4.3 文件夹上传

文件夹上传先创建缺失目录，再逐个处理文件：

- 不支持的类型跳过。
- 非法文件名跳过。
- 同库已存在哈希或同一批次内重复哈希跳过。
- 每个成功文件独立写 MinIO、创建文档、生成缩略图和入队。
- 单个文件失败只影响该条结果，并补偿删除该文件刚写入的对象。
- 文件夹上传当前是顺序处理，批次越大，HTTP 请求持续时间越长。

### 4.4 会话附件上传

处理顺序：

1. 只允许会话所有者操作。
2. 校验文件名、扩展名和大小。
3. 队列不可用时立即 `503`，不做进程内降级。
4. 统计当前会话 `queued + processing` 文件数，达到单会话排队上限时返回 `429 session_upload_queue_full`，不写 MinIO。
5. 写 MinIO 原件。
6. 创建 `SessionFile(status=queued)`。
7. 写入 `session_upload:fair:interactive:session:{session_id}:tasks`。
8. 在原子入队中同步更新 registry、generation、ready 和 `session_id -> tenant_id` 映射。
9. 发布 `queued` 事件并返回 `202`。

如果数据库写入失败，删除 MinIO 对象；如果入队失败，删除数据库行和 MinIO 对象。单会话排队上限只统计未完成任务，因此 completed 或 failed 文件不会长期占用准入额度。该路径优先保证“不留下用户看不见的已接受任务”。

## 5. 状态模型

### 5.1 正式文档状态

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

字段语义：

| 字段 | 说明 |
|---|---|
| `status` | 主处理状态 |
| `progress` | 0 到 100，显示加权阶段进度 |
| `progress_message` | 当前阶段或失败信息 |
| `error_message` | 文档主处理错误 |
| `chunk_count` | 成功提交的子块数，可为 0 |
| `graph_status` | 图谱旁路状态，不与主状态混用 |
| `graph_attempt` | 图谱代际号，用于隔离重解析前的陈旧任务 |

`cancelled` 是删除过程中的短暂状态。删除接口随后会删除文档行，因此它通常不会作为长期可见列表状态存在。

### 5.2 会话附件状态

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

会话附件没有长期 `cancelled` 行。删除文件时直接删行；尚在队列中的任务后续看到行不存在会幂等跳过。

### 5.3 状态写入原则

- `processing` 在主处理开始前单独提交，让前端轮询可见。
- `completed` 只在块文本和文档状态统一提交时落库。
- 失败时先记录失败状态，再决定是否由 Worker 重投。
- 超时由 Worker 直接记录终态并 ACK，不重试。
- 摘要和图谱失败不修改文档主状态。

## 6. 队列体系

### 6.1 队列拓扑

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

| lane | 用途 | Stream | Consumer group | 调度方式 | Redis 缺失时 |
|---|---|---|---|---|---|
| fast | 普通正式文档 | `pipeline:fair:fast:kb:{kb_id}:tasks` | `pipeline-workers` | 按 KB 公平 | API 进程内降级 |
| slow | 大文件正式文档 | `pipeline:fair:slow:kb:{kb_id}:tasks` | `pipeline-workers` | 按 KB 公平 | API 进程内降级 |
| session | 会话附件 | `session_upload:fair:interactive:session:{session_id}:tasks` | `session-upload-workers` | 按会话公平，叠加租户 cap | 上传快速失败 |
| summary | 文档摘要 | `pipeline:summaries` | `summary-workers` | 全局 Stream | 跳过摘要 |
| graph | 图谱抽取 | `pipeline:graph` | `graph-workers` | 全局 Stream | 跳过图谱 |

正式文档快道和慢道共享 DLQ key `pipeline:dlq`。会话附件使用 `session_upload:dlq`，摘要和图谱各自使用独立 DLQ。

### 6.2 正式文档公平队列布局

```text
pipeline:fair:{lane}:registry
pipeline:fair:{lane}:ready
pipeline:fair:{lane}:dispatch-sequence
pipeline:fair:{lane}:kb:{kb_id}:tasks
pipeline:fair:{lane}:kb:{kb_id}:inflight
pipeline:fair:{lane}:kb:{kb_id}:generation
```

职责：

| key | 类型 | 职责 |
|---|---|---|
| `registry` | Set | 记录该 lane 曾出现过的知识库 |
| `ready` | ZSET | 有任务或 PEL 的知识库，score 是单调派发序号 |
| `dispatch-sequence` | String | 全局单调递增序号 |
| `tasks` | Stream | 单个知识库的新任务 |
| `inflight` | ZSET | 租约 token，score 是租约到期时间 |
| `generation` | String | 入队代际号，防止空队列清理与并发入队竞态 |

### 6.2.1 会话附件公平队列布局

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

| key | 职责 |
|---|---|
| `registry` | 已出现的会话；用于 PEL 恢复和统计 |
| `ready` | 有任务或 PEL 的会话，按最久未服务顺序轮转 |
| `dispatch-sequence` | 单调派发序号 |
| `entity-tenants` | `session_id -> tenant scope` 映射 |
| `session:{session_id}:tasks` | 单会话任务 Stream |
| `session:{session_id}:inflight` | 单会话租约 token |
| `session:{session_id}:generation` | 空队列清理与并发入队守卫 |
| `tenant:{tenant_id}:inflight` | 单租户租约 token |

租户 scope 优先取任务的 `tenant_id`；缺失时取 `owner_user_id`；再缺失时使用 `__anonymous__`。这样匿名或系统代理会话仍能受到租户轴限流。

### 6.3 正式文档任务信封

正式文档任务只携带可重建执行的引用，不携带文件字节：

| 字段 | 说明 |
|---|---|
| `doc_id` | 文档 ID |
| `kb_id` | 知识库 ID |
| `file_path` | 历史兼容路径；新消息通常与对象 key 相同 |
| `object_key` | MinIO 源文件 key，权威下载入口 |
| `tenant_id` | 追踪和观测用；块租户以知识库归属为准 |
| `retry_count` | 应用级重试次数 |
| `created_at` | 首次创建时间 |
| `trace_id` | 跨日志关联 ID |

任务 payload 保持向后兼容。后来的对象存储化没有删除 `file_path`，而是新增 `object_key` 并让 Worker 优先使用后者。

会话附件任务不携带文件字节，主要字段为 `file_id / session_id / tenant_id / owner_user_id / object_key / ext / filename / retry_count / created_at / trace_id`。`file_id` 同时作为会话 Milvus 的 `doc_id`。

### 6.4 入队

正式文档和会话附件都使用“确保 consumer group 存在 + 原子入队”的模式：

1. 确保目标实体 Stream consumer group 存在。正式文档实体是 `kb_id`，会话附件实体是 `session_id`。
2. 用一个 Lua 操作原子完成：
   - `XADD` 任务。
   - 写入 `registry`。
   - 递增 `generation`。
   - 如果实体不在 `ready`，以当前派发序号加入。
   - 会话附件额外写 `entity-tenants`，保留租户轴映射。

这样即使连接在入队过程中断开，也不会出现“任务已经写入 Stream，但实体永远不 ready”的状态。

### 6.5 通用实体公平调度

调度器遵循 work-conserving 原则：

1. 读取当前 ready 实体数量和活跃租户数量。
2. 计算单实体动态上限：

   `entity_cap = max(1, floor(target_parallelism / ready_entity_count))`

3. 对会话附件再计算单租户动态上限：

   `tenant_cap = max(1, floor(target_parallelism / ready_tenant_count))`

4. 分别用 `max_entity_inflight` 和 `max_tenant_inflight` 截断上限。
5. 按 `ready` score 从小到大扫描实体，选择最久未被服务且同时满足实体 cap 与租户 cap 的实体。
6. 清理该实体和该租户 `inflight` 中已过期的租约。
7. 如果实体和租户都低于上限，则同时创建实体租约和租户租约 token。
8. 把该实体的 ready score 更新为新的单调序号。
9. Worker 只消费该租约对应实体的一条新消息或 PEL 消息。

效果：

- 只有一个实体 ready 时，可以使用全部目标并发。
- 多个实体 ready 时，动态降低单实体在途上限，避免热实体持续抢占。
- 会话附件同时按租户数量降低单租户 cap，避免一个租户的多个会话占满交互槽位。
- 最久未被服务的实体优先，而不是按 Redis Stream 全局 FIFO。

当前默认值：

- 正式文档实体 cap 为 4，租户 cap 未启用。
- 会话附件实体 cap 为 1，租户 cap 为 4。
- 两者都不包含用户 cap 或文件大小权重。

### 6.6 租约

租约是“该实体当前占用一个处理名额”的凭据。正式文档的实体是 `kb_id`；会话附件的实体是 `session_id`。会话附件还持有租户租约。

- 正式文档和会话附件默认 TTL 均为 90 秒。
- 默认每 30 秒续期。
- 续期必须确认当前 token 仍归自己所有，并同步延长实体 inflight key 和租户 inflight key 的 TTL。
- 长任务运行时间可以超过一个 TTL，只要续期成功就仍持有名额。
- Worker 在任务 finally 中释放租约。
- 租约过期会由下一次 acquire 清理，用于硬崩溃后的名额回收。

### 6.7 新任务读取与 PEL 优先

当 Worker 获得某实体租约后：

1. 先检查该实体是否有未 ACK 的 PEL 消息。
2. 若有 PEL，尝试认领 idle 足够久的消息。
3. 若没有可认领消息或没有 PEL，再读取该实体 Stream 的新消息。
4. 若两者都没有工作，释放租约。
5. 如果 Stream 为空但仍可能有 PEL，保持实体 ready 并释放租约，让其他 Worker 继续处理。

### 6.8 PEL 崩溃恢复

Redis Stream consumer group 在消息投递后、ACK 前会保留 PEL。

恢复规则：

- 文档 Worker 启动时扫描 registry，对有 PEL 的 KB 重新标记 ready。
- 会话 Worker 启动和周期恢复时扫描 registry，对有 PEL 的 session 重新标记 ready。
- 运行中通过公平调度路径按实体认领 PEL。
- 可认领 idle 阈值至少为对应任务总超时加 5 分钟。文档默认下限约为 65 分钟，会话附件约为 35 分钟。
- idle 阈值必须大于单任务最大处理时长，否则会抢走仍在合法处理的消息。
- 硬崩溃后任务不会立刻被另一个 Worker 抢走，恢复时间以安全 idle 阈值为准。

这是正确性优先的取舍：宁可延迟恢复，也不制造同一文档的高频并发重复处理。

### 6.9 Retry、DLQ 与毒消息

正式文档失败处理：

| 情况 | 行为 |
|---|---|
| 业务成功 | 完成后 ACK 原消息 |
| 可重试异常 | 递增 `retry_count`，ACK 旧消息，等待指数退避后退回原 lane |
| 默认重试上限 | 3 次，延迟 1 秒、2 秒、4 秒 |
| 不可重试异常 | 标记失败，写 DLQ，ACK 原消息 |
| 处理超时 | 标记失败，ACK 原消息，不重试 |
| PEL 投递次数超过阈值 | 作为 poison-pill 写 DLQ，并回调标记文档失败 |
| 中间放缓存超限 | 直接标记业务失败，不进入自动重试 |
| 文档已删除或取消 | Worker 跳过，ACK 并清理关联 ready 状态 |

关键区别：

- 应用级 `retry_count` 只在 Worker 主动重投时变化。
- 硬崩溃不会经过应用重试逻辑，因此 Redis delivery count 是毒消息兜底。
- DLQ 不是自动重放队列，必须由运维或专用工具判断后处理。

会话附件使用相同重试骨架，但有以下差异：

- 默认重试 3 次，退避同样是 1 秒、2 秒、4 秒。
- 超时默认 30 分钟，超时后标记失败并 ACK。
- `EmptyDocumentContentError`、`UploadCapExceeded`、参数和权限问题属于不可重试错误。
- 毒消息进入 `session_upload:dlq`，并把对应 `SessionFile` 标记为失败。
- 会话附件 Worker 必须先拿到执行容量和会话租约再读取消息，不在容量耗尽时预消费。

### 6.10 旧队列迁移

公平队列迁移同时覆盖两类旧布局：

- 文档：`pipeline:tasks`、`pipeline:tasks:slow`。
- 会话附件：`session_upload:tasks`。

迁移要求：

- 停止对应旧 Worker 和旧 API 入队路径。
- 只读取 consumer group 游标之后的未投递条目和 PEL 残留。
- 已 ACK 的历史任务不重放。
- 使用确定性目标 ID，使重跑不重复导入。
- 首次迁移写校验标记和导入日志。
- `--cleanup` 仅在校验通过后删除旧 key。
- 清理阶段不会重新入队新 Worker 已消费的任务。

文档使用 `--target document`，会话附件使用 `--target session`。会话迁移还会重建 `entity-tenants`、会话 ready 和 generation 状态。该迁移脚本是一次性切换工具，不是永久双读协议。

## 7. Worker 调度与执行

### 7.1 Worker 进程拓扑

默认生产拓扑包含两个 Worker 容器：

- `worker`：正式文档快慢道、摘要 lane 和图谱 lane。
- `session-upload-worker`：会话附件交互 lane。

会话附件 Worker 使用独立进程入口、事件循环、线程池、PostgreSQL 连接池、Redis 客户端和 Embedding 并发池。正式文档与交互附件仍共享同一 PostgreSQL、Redis、MinIO、Milvus 和模型服务，但进程级 CPU、事件循环和 Embedding semaphore 不共享。

`SESSION_UPLOAD_EMBEDDED_WORKER_ENABLED=true` 会让 `app.worker_main` 临时在当前文档 Worker 进程内启动 Session Worker，仅用于单进程开发或受控回滚。该开关不改变会话公平队列布局。

### 7.2 正式文档 Worker 主循环

正式文档 Worker 的关键步骤：

1. 启动前用真实最小 Embedding 请求检查模型能力。
2. 启动时恢复有 PEL 的知识库 ready 状态。
3. 在创建新任务前等待全局任务容量。
4. 先尝试快道；有容量时再尝试慢道。
5. 每个任务在全局 semaphore 内执行，慢道额外占用慢道 semaphore。
6. 获得槽位后再做数据库幂等状态查询，避免待处理协程提前占用数据库连接。
7. 从 MinIO 下载到临时文件，执行完整 pipeline。
8. 成功后 ACK；失败后按规则重试或 DLQ。
9. 结束时释放租约，并根据该 KB 是否还有工作决定 ready 状态。

### 7.3 正式文档三层并发

正式文档处理存在三类并发限制：

| 层级 | 目的 |
|---|---|
| Worker 已创建任务数 | 防止无限创建等待中的协程和数据库查询 |
| 全局处理 semaphore | 限制单 Worker 同时推进的文档数 |
| 慢道 semaphore | 为大文件预留固定名额，避免占满快道能力 |

Embedding、OCR、ASR 还有独立的进程级全局信号量，保护外部服务。Embedding 额外限制单文档并发，避免一个超大文档独占全部全局 Embedding slot。

### 7.4 熔断与恢复

Worker 统计连续失败次数。达到阈值后暂停消费，等待 Embedding 能力恢复探测通过，再关闭熔断并重置计数。该机制处理的是外部模型能力不可用，不替代任务级 retry 和 DLQ。

### 7.5 正式文档幂等检查

Worker 在拿到处理槽位后查询文档状态：

- 文档不存在：认为已删除，跳过并 ACK。
- `completed`：认为已成功，跳过并 ACK。
- `cancelled`：认为已取消，跳过并 ACK。
- 其他状态：进入 pipeline。

如果 pipeline 已提交 `completed` 但在 ACK 前崩溃，重投后会被该检查跳过。

## 8. 主处理流水线

### 8.1 阶段图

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

### 8.2 启动快照

pipeline 开始后先做两次短事务：

1. 将文档状态置为 `processing` 并提交。
2. 读取知识库所属租户和文档文件名，形成本次处理快照，然后提交。

此后 OCR、Embedding 和 Milvus I/O 不应持有打开的数据库事务。分块参数和容量上限从知识库所属租户反查，不能依赖 Worker 请求上下文。

### 8.3 Load

Loader 按扩展名选择解析器，并在线程池执行同步 CPU 解析：

| 类型 | 主要行为 |
|---|---|
| `pdf` | 提取按页文本、文本块、页面高度、可信文本层标记和嵌入图片 |
| `docx` | 优先读取原生结构；含正文图片时渲染页面并生成整页 OCR 快照 |
| `doc` | Word 文档解析和必要的结构恢复 |
| `txt/md` | 文本读取，UTF-8 失败时忽略不可解码字符 |
| `csv` | 按表头和行宽预分组为 Markdown 或键值块 |
| `xls/xlsx` | 内容识别、受限修复、语义归一化、流式行读取和结构化父子预分块 |
| `pptx` | 提取每页文本和嵌入图片 |
| `jpg/jpeg/png` | 返回空文本，触发 OCR |
| `mp3/wav/m4a/flac/ogg` | 标记为音频，触发 ASR |

Excel loader 在读取前按内容识别真实 XLS/XLSX 容器，不依赖扩展名。XLSX 先校验 ZIP 目录、条目数和实际展开大小，再修复常见打包问题；XLS 与 XLSX 都按预算展开合并单元格，按显示格式物化百分比和日期。公式只读取工作簿保存的缓存值，不执行公式；缺失缓存会记录数量。表头默认保守自动识别，不确定时保留首行并使用 `A/B/C` 列名；也可通过 `EXCEL_HEADER_MODE` 强制 `first_row` 或 `none`。

原生解析失败时，仅对内容仍可识别为 XLS/XLSX 的文件使用受限 LibreOffice 回退。`.et` 不在上传白名单内。工作表、扫描行、单元格、单单元格字符、合并展开、输出字符和解析时间都有独立预算；超限会使文档明确失败，不静默截断。

Loader 的产物不只是文本，还可能包含结构化页面信息、预切分块和临时图片。临时图片必须在处理单元结束时清理。

### 8.4 音频 ASR

音频首先经过 ASR：

- 未配置 ASR 属于业务输入错误，文档失败但不自动重试。
- 转写文本为空时按合法空文档完成。
- 转写文本非空时替换 Load 结果正文，并记录 ASR Provider。
- ASR 调用受全局 ASR 信号量限制。

### 8.5 OCR 选择

OCR 不是无条件对每个文件执行。当前策略包括：

- 上传准入和可解析性是两份契约。共享的 `_ALLOWED_EXTENSIONS` 白名单允许旧版 `.doc`、OpenDocument（`odt`、`ods`、`odp`、`odg`）、`html`、`htm`、`mhtml`、`epub` 和 `ofd` 进入异步处理；上传成功只表示请求通过了准入。
- `DocLoader` 使用 LibreOffice 转换 `.doc` 后复用 DOCX 提取；未安装 `soffice` 的部署会在文档处理阶段返回可操作的错误，而不是拒绝上传。
- 除 `.doc` 外的上述文档格式使用 `DocumentOCRLoader`，只有配置了支持文档输入的 OCR Provider 才会进入入库流程。AnyOCR 作为默认 Provider 时，原始文档以 `INPUT_DOCUMENT` 整文件提交一次；没有该 Provider 时在后台处理阶段失败，这些格式没有本地解析回退。
- PDF 页面文本层可信时，不为整页扫描底图重复 OCR。
- PDF 某页缺少可信文本层且存在图片时，对该页执行选择性整页 OCR。
- 全文过短或隐藏文本层明显碎化时，执行整页 OCR。
- 普通嵌入图片按内容哈希去重后并发 OCR，并按页位置合并。
- DOCX 图片页使用整页快照替代表面文本，而不是同时追加密层和 OCR 结果。
- OCR 失败时优先回退配置的 fallback Provider；单页失败可降级为空页，全部失败才抛错。

Provider 位于 OCR 注册表之后。远程 HTTP Provider 按自身声明的输入形态接收文件：
整文件 Provider 可直接接收 PDF，仅图片 Provider 会先把 PDF 页面渲染为图片再识别。
`anyocr` Provider 使用 AnyOCR/MinerU 公共 v1 Tasks 生命周期：创建 multipart Task、
轮询到完成，再从 Task 结果或返回的输出文件读取 Markdown。其 `tier` 和
`ocr_mode` 会原样传递；服务端未发布或不支持的质量档位按错误返回，绝不静默降级。
该 Provider 按页对齐：PDF 页码选择使用契约的 `page_range` 参数，原始文档只提交
一次，而不是按图片拆成多个 Job。

### 8.6 Clean 与数据卫生

清洗分为“质量偏好”和“存储卫生”两类。

可配置清洗：

- 去除页眉、页脚和页码。
- 按 bbox 过滤页面边缘短文本。
- 检测跨页重复短文本。
- 如果清洗后有效字符少于原文的 30%，回退原文，避免误删。

无条件卫生：

- 剥离内嵌 base64 data URI 图片，替换为占位符。
- 移除 PostgreSQL text/json 不接受的 NUL 字符。
- 对 loader、OCR、ASR、chunker 和 enrichment 后的块再次做存储前清理。

这些处理必须发生在 Embedding 和数据库写入之前，否则会污染向量或直到提交时才暴露存储错误。

### 8.7 空文档

经过 Load、ASR、OCR 和 Clean 后仍无文本时：

- 空文档视为合法输入。
- 不生成占位 chunk。
- 主流程以 `completed` 和 `chunk_count=0` 结束。
- 不调度摘要和图谱。

这与“解析异常导致零块”不同。后者仍应作为完整性异常处理。

### 8.8 Chunk

切分采用父子块模型：

- 父块提供较长上下文。
- 子块用于精准检索。
- 子块保留父块映射和标题面包屑。

CSV 继续由 loader 生成既有 `pre_chunked`，行为不变。XLS/XLSX 生成结构化父子块：父块保留连续数据行，子块保留表头和单行，并携带工作表与行号定位；它们绕过通用 chunker。其他普通文本自动路由到结构感知 chunker；用户可以在知识库配置中手动指定法律、论文、QA 等专用 chunker。

切分后统一执行绝对大小护栏，防止任何单个切分器产出撑爆检索上下文或 Embedding 输入的超大块。

### 8.9 容量闸门

容量闸门位于 Chunk 之后、Embedding 之前，使用精确子块数判断：

`已用子块数 + 本次子块数 <= 生效 chunk 上限`

- 正式知识库按 `Document.chunk_count` 聚合已用量，并排除当前重处理文档自身。
- 会话附件按 `SessionFile.chunk_count` 聚合会话已用量。
- 超出上限时在昂贵的 Embedding 之前失败，不写入向量。
- 失败会写入明确错误信息，但不进入自动重试。

### 8.10 Metadata、Context 与 Embedding

每个子块提取以下信息：

- 文件名和文件类型。
- 子块序号。
- 页码，PDF 可用时。
- 章节路径。
- 元素类型 `text / table / title`。

Embedding 输入不是裸子块，而是上下文增强文本：

- 优先使用 chunker 生成的章节面包屑。
- 没有面包屑时，拼接文件名、章节路径和父块前段。

Embedding 执行规则：

- 按 `pipeline_embed_batch_size` 分批。
- 受进程级全局 semaphore 和单文档 semaphore 双重限制。
- 超长输入按 8000 字符截断。
- 同时请求稠密向量和稀疏向量。
- NaN、Inf、空稀疏向量会被修复，避免写入 Milvus 失败。

### 8.11 Index

Index 阶段步骤：

1. 生成父块和子块 ID。
2. 确保当前维度 Milvus collection 存在。
3. 按 `doc_id` 删除旧向量，覆盖手动重试、批量重试和崩溃后重投场景。
4. 按 1000 条一批写入 Milvus。
5. 对 BM25 和 Rerank 使用的 `content` 增加文件名前缀，Dense 向量仍来自原上下文增强文本。
6. 完成后在同一数据库事务中写所有父块和子块，并更新文档为 `completed`。

Milvus 写成功但最终数据库提交失败时，异常分支按 `doc_id` 清理本次向量。取消和普通失败也执行同样清理。

### 8.12 完成提交后的副作用

主事务提交后：

1. 发布知识库数据失效，清理 Milvus load 缓存和检索结果缓存。
2. 有子块时非阻塞调度摘要。
3. 有子块且图谱双开关启用时非阻塞调度图谱抽取。
4. Worker ACK 主任务。

摘要和图谱调度都是 best-effort，任务异常不应回滚已完成文档。

## 9. 进度模型

正式文档定义五个加权区间：

| 阶段 | 区间 |
|---|---|
| Load | 0 到 10 |
| OCR | 10 到 30 |
| Chunk | 30 到 50 |
| Embed | 50 到 90 |
| Index | 90 到 100 |

实际写入节奏：

- 进入 Load 时写起始值。
- Embedding 每 5 批或最后一批更新一次，避免过高数据库写频率。
- 整个处理单元结束时把 Embedding 区间收尾到 90。
- Index 开始写 90，完成写 100。
- 空文档和短任务可能快速跳过中间显示值。

进度是用户观测字段，不是事务提交标记。真正的成功状态以 `status=completed` 和块提交为准。

会话附件使用独立进度事件，通常写 `5` 表示开始、`20` 表示解析、`80` 表示写索引、`100` 表示完成。

## 10. 重试、取消与删除

### 10.1 单篇重试

重试接口只禁止 `processing` 文档再次进入：

1. 校验知识库写权限。
2. 删除旧 SQL chunk。
3. 尽力删除旧 Milvus 向量。
4. 重置状态为 `pending`、块数 0、进度 0。
5. 递增 `graph_attempt`，使旧图谱任务失效。
6. 检查 MinIO 原件存在。
7. 重新入队。
8. 异步清理旧图。

即使前置 Milvus 清理失败，后续 Index 仍会按 `doc_id` 再清理一次，因此清理失败通常不阻断重试。

### 10.2 批量重试

批量重试与单篇重试语义相同：

- `processing` 文档跳过。
- 其他文档清 chunk、重置状态、递增图谱代际。
- 按知识库批量清理 Milvus。
- 原件缺失的文档直接失败。
- 剩余文档按大小进入快道或慢道。

### 10.3 Pipeline 取消

删除处于 `pending` 或 `processing` 的文档时，API 先把状态改为 `cancelled` 并立即提交后续删除。

pipeline 在以下位置检查取消：

- Load 前。
- Embedding 每 5 批。
- Index 前。
- 大批量 Milvus 写入的批次间。

取消后回滚当前数据库事务，并按 `doc_id` 清理已写入向量，不再标记失败。

### 10.4 单篇删除

删除顺序：

1. 校验写权限。
2. 如果正在处理，先写 `cancelled`。
3. 更新知识库文档计数。
4. 删除摘要行。
5. 删除文档行和数据库级联 chunk。
6. 提交并立即返回。
7. 后台异步清理：
   - Milvus 中该文档在所有相关维度上的向量。
   - MinIO 源文件和缩略图。
   - Neo4j 中该文档贡献的实体、关系和事件。
   - 检索缓存。

该方案优先给用户快速响应。如果进程在后台清理前退出，外部残留需要后续补偿。

### 10.5 会话文件删除

删除会话附件：

1. 校验会话所有者和文件归属。
2. 按 `doc_id=file_id` 删除会话向量。
3. 删除 `session_chunks`。
4. 删除 `session_files`，释放会话 chunk 配额。
5. 删除 MinIO 原件。
6. 清理摘要并失效检索缓存。
7. 发布 `removed` 事件。

删除会话时按 `session_id` 清理会话向量、对象前缀、附件文本和摘要。

## 11. 会话附件异步处理

会话附件 Worker 默认运行在独立 `session-upload-worker` 进程。它使用独立公平队列、consumer group、执行 semaphore、租约续期和 Embedding pool，不再与文档 Worker 共享一个进程入口。

处理流程：

1. Worker 在创建新任务前等待进程内执行容量。
2. 向公平调度器申请一个 `session_id` 租约，必要时同时占用租户租约。
3. 只有拿到租约后才读取该会话的一条 PEL 或新任务，避免无界预取。
4. 幂等检查：行不存在或已完成则 ACK 并释放租约。
5. 在租约和执行 semaphore 内标记 `processing`，发布事件。
6. 由 Worker 重新读取最新租户上传限制。
7. 从 MinIO 下载到临时文件。
8. 使用 `profile="session"` 的 pipeline 执行 `process_to_vectors`，Embedding 使用会话附件独立 semaphore pool。
9. 按 `file_id` 清理旧向量。
10. 写会话 Milvus，更新既有行并写 `session_chunks`。
11. 提交完成后发布 `completed` 和缓存失效。
12. 异常时先写 `failed` 和错误信息，再由 Worker 决定重试或 DLQ。
13. finally 中续期任务结束、释放租约，并根据会话是否仍有 Stream/PEL 决定 ready 或清理。

会话队列默认最多 3 次重试，超时默认 30 分钟。超时直接记录失败并 ACK。单会话默认最多 1 个在途任务，单租户默认最多 4 个；多 Worker 副本下这些 cap 由 Redis 中的共享租约状态协调。

队列删除和会话删除会清理会话 Stream、registry、ready、inflight、generation 和租户映射。

## 12. 摘要旁路

摘要 lane 独立于主入库：

- Stream：`pipeline:summaries`
- Group：`summary-workers`
- 独立 LLM 和并发限制
- 默认并发 2、重试 2、单任务 180 秒

调度条件：

- 文档或会话附件已 `completed`。
- 至少有一个父块。
- 摘要队列可用。

持久化规则：

- `DocumentSummary` 以 `(source, doc_id)` 唯一。
- `content_version` 由父块 ID 和文本计算。
- 相同内容版本已有 pending、processing 或 completed 制品时不重复生成。
- 内容版本变化时覆盖旧制品并重新生成。
- 长文档先分段摘要，再合并为最终结构。

摘要失败只更新摘要制品失败状态或进入摘要 DLQ，不修改源文档状态。

## 13. 图谱旁路

图谱 lane 独立于主入库：

- Stream：`pipeline:graph`
- Group：`graph-workers`
- 默认全局关闭
- 需要全局开关和知识库配置双门控
- 独立并发限制

调度流程：

1. 文档完成后检查开关和队列。
2. 递增 `Document.graph_attempt`。
3. 创建 `GraphExtractJob` 台账。
4. 按配置选择父块或子块作为抽取粒度。
5. 每个块生成一条图谱子任务。
6. 子任务成功或终败都原子递减 pending 计数。
7. 计数归零时把 job 和文档图谱状态置为完成。

一致性：

- `graph_attempt` 隔离重解析前仍在途的旧任务。
- 单条入队失败会立即释放对应计数。
- 重试耗尽和毒消息进入图谱 DLQ，同时递减计数。
- housekeeping 超时巡检把长期不归零的 job 置失败。
- Neo4j 或事件向量库不可用时，图谱能力降级，不影响正式块检索。

图谱 Worker 当前与文档 Worker 在同一 Worker 进程内运行，物理边界是独立 Stream、独立 worker loop 和独立 semaphore，不是独立 OS 进程。

## 14. 跨存储一致性模型

系统采用“业务真源 + 补偿清理”，不尝试跨 PostgreSQL、MinIO、Milvus 和 Neo4j 实现分布式事务。

| 故障点 | 已发生状态 | 恢复策略 |
|---|---|---|
| MinIO 写成功，DB 提交失败 | 对象存在，无记录 | 请求内立即删除；启动对账兜底 |
| DB 提交成功，入队失败 | 文档 pending，无任务 | 请求内入队失败可走文档降级；运维可重试 |
| Milvus 写成功，最终 DB 提交失败 | 向量存在，无块行 | 异常分支按 `doc_id` 删除 |
| 文档完成，ACK 前崩溃 | DB completed，消息 PEL | 重投后状态检查跳过并 ACK |
| Worker 硬崩溃 | 文档 processing，消息 PEL | 安全 idle 后认领，重新执行 |
| 删除 DB 后进程崩溃 | 外部索引仍在 | 后续对账或再次删除补偿 |
| 摘要失败 | 文档仍 completed | 摘要失败态或重新调度 |
| 图谱失败 | 文档仍 completed | job 失败态或重试 |

启动期会清理本地历史孤儿文件，并对 MinIO 对象与数据库记录做宽限期对账。宽限期用于避免删除正在上传但尚未提交数据库的新对象。

## 15. 容量、背压与故障域

### 15.1 背压点

| 背压点 | 作用 |
|---|---|
| 上传文件大小上限 | 防止单请求占用过多内存和对象存储 |
| 单会话排队文件上限 | 在写 MinIO 前阻断单个会话无限积压，默认 20 |
| 知识库或会话 chunk 上限 | 在 Embedding 前阻断超限任务 |
| 文档 Worker 已创建任务数 | 防止无限协程和数据库状态查询 |
| 会话 Worker 已创建任务数 | 防止交互任务在容量耗尽时被提前消费 |
| 文档处理 semaphore | 控制同时在途文档数 |
| 会话处理 semaphore | 控制同时在途附件数 |
| 慢道 semaphore | 为大文件设置独立额度 |
| 文档 Embedding pool | 保护文档批处理的远程 Embedding 服务 |
| 会话 Embedding pool | 为交互附件预留独立进程内并发 |
| OCR/ASR semaphore | 保护外部能力服务 |
| 队列租约和动态实体 cap | 防止单 KB 或单会话垄断 Worker |
| 会话租户 cap | 防止一个租户的多个会话占满交互槽位 |
| 熔断 | 外部 Embedding 长时间不可用时暂停消费 |

### 15.2 主要故障域

| 故障 | 影响 | 默认行为 |
|---|---|---|
| Redis 不可用 | 文档入队失败；会话上传失败；缓存和事件受影响 | 文档可进程内降级；会话返回 503 |
| MinIO 不可用 | 新上传和 Worker 下载失败 | 上传失败或任务可重试 |
| Embedding 不可用 | 主处理无法完成 | Worker 等待恢复，失败任务重试和熔断 |
| OCR 不可用 | 扫描件或图片页无法识别 | 可回退 fallback；纯文本页继续 |
| Milvus 不可用 | 写入和检索失败 | 写入触发失败与重试；检索按路降级 |
| PostgreSQL 不可用 | 状态和权限不可用 | 主链路无法安全推进 |
| Neo4j 不可用 | 图谱不可用 | 主入库和正式检索不受影响 |
| 摘要 LLM 不可用 | 摘要延迟或失败 | 文档主状态不变 |

## 16. 可观测性

### 16.1 文档字段

至少观察：

- `status`
- `progress`
- `progress_message`
- `error_message`
- `chunk_count`
- `graph_status`

会话附件至少观察：

- `status`
- `progress`
- `progress_message`
- `error_message`
- `chunk_count`

### 16.2 队列信号

- 每 lane 的 ready KB 数。
- 每 KB active lease 数。
- 会话附件 `ready_sessions` 和 `active_session_leases`。
- Stream 长度。
- PEL 数。
- DLQ 长度。
- 重试次数和最后错误。
- 租约续期失败。

当前 `oldest_wait_ms` 是兼容字段，尚不提供真实最老等待时间。排障需要结合 ready、inflight、任务创建时间和日志。

管理员接口 `GET /api/system/session-upload-stats` 返回会话附件 lane 的 `stream_length / pending_count / active_workers / dlq_length / ready_sessions / active_session_leases`。正常排空时 `ready_sessions=0` 且 `active_session_leases=0`。

### 16.3 日志

pipeline 日志至少包含：

- `trace_id`
- `doc_id`
- `stage`
- `duration_ms`
- `input_size`
- `output_size`
- 是否慢阶段

正式文档队列日志应包含 `lane / kb_id / doc_id / message_id / retry_count / lease token`。会话附件日志使用 `session_id / file_id / tenant scope / retry_count / lease token` 关联一次交互处理。

## 17. 关键配置

以下为当前代码默认值，部署时应按硬件和外部服务能力调整：

| 配置 | 默认值 | 含义 |
|---|---:|---|
| `PIPELINE_MAX_CONCURRENT` | 4 | 文档主处理全局并发 |
| `PIPELINE_FAIR_TARGET_PARALLELISM` | 4 | 公平调度目标总并发 |
| `PIPELINE_KB_MAX_INFLIGHT` | 4 | 单 KB 在途上限 |
| `PIPELINE_FAIR_LEASE_TTL_SECONDS` | 90 | 租约有效期 |
| `PIPELINE_FAIR_LEASE_RENEW_SECONDS` | 30 | 租约续期间隔 |
| `PIPELINE_MAX_RETRIES` | 3 | 文档应用重试上限 |
| `PIPELINE_TASK_TIMEOUT_MINUTES` | 60 | 单文档总超时 |
| `PIPELINE_CLAIM_MIN_IDLE_MINUTES` | 65 | PEL 认领 idle 下限，运行时还会与超时加 5 分钟取较大值 |
| `PIPELINE_SLOW_LANE_MIN_MB` | 10 | 大文件进入慢道的阈值 |
| `PIPELINE_SLOW_MAX_CONCURRENT` | 1 | 单 Worker 慢道并发 |
| `PIPELINE_EMBED_BATCH_SIZE` | 32 | Embedding 批大小 |
| `PIPELINE_EMBED_CONCURRENCY` | 4 | 正式文档进程级 Embedding 并发 |
| `PIPELINE_EMBED_PER_DOC_CONCURRENCY` | 2 | 单文档 Embedding 并发 |
| `PIPELINE_OCR_CONCURRENCY` | 4 | OCR 全局并发 |
| `PIPELINE_ASR_CONCURRENCY` | 2 | ASR 全局并发 |
| `SESSION_UPLOAD_EMBEDDED_WORKER_ENABLED` | false | 是否把 Session Worker 临时放回文档 Worker 进程 |
| `SESSION_UPLOAD_MAX_CONCURRENT` | 4 | 单个会话附件 Worker 进程并发 |
| `SESSION_UPLOAD_TARGET_PARALLELISM` | 4 | 会话附件集群目标并发 |
| `SESSION_UPLOAD_SESSION_MAX_INFLIGHT` | 1 | 单会话在途上限 |
| `SESSION_UPLOAD_TENANT_MAX_INFLIGHT` | 4 | 单租户在途上限 |
| `SESSION_UPLOAD_LEASE_TTL_SECONDS` | 90 | 会话租约有效期 |
| `SESSION_UPLOAD_LEASE_RENEW_SECONDS` | 30 | 会话租约续期间隔 |
| `SESSION_UPLOAD_POLL_MS` | 100 | 无任务时的公平轮询间隔 |
| `SESSION_UPLOAD_MAX_PENDING_FILES_PER_SESSION` | 20 | 单会话 queued/processing 附件上限 |
| `SESSION_UPLOAD_EMBED_CONCURRENCY` | 2 | 会话附件独立 Embedding 并发 |
| `SESSION_UPLOAD_EMBED_PER_TASK_CONCURRENCY` | 1 | 单会话附件 Embedding 并发 |
| `SESSION_UPLOAD_MAX_RETRIES` | 3 | 会话附件重试上限 |
| `SESSION_UPLOAD_TASK_TIMEOUT_MINUTES` | 30 | 会话附件总超时 |
| `GRAPH_EXTRACT_CONCURRENCY` | 2 | 图谱抽取并发 |
| `GRAPH_EXTRACT_MAX_RETRIES` | 3 | 图谱子任务重试上限 |

上传大小上限和 chunk 上限来自租户与平台配置，不在 Worker 代码中硬编码。

## 18. 验证范围

与文件生命周期直接相关的测试面包括：

- `test_fair_scheduler.py`：公平选择、动态 cap、租约、generation 和 lane snapshot。
- `test_pipeline_queue.py`：入队、PEL、DLQ、按 KB 操作和 QueueStats。
- `test_fair_ingestion_behavior.py`：多 KB 行为和大 KB 不阻塞后续 KB。
- `test_migrate_fair_ingestion_queues.py`：一次性迁移、dry-run、幂等和 cleanup。
- `test_ingestion_lock_safety.py`：并发槽位、数据库事务隔离和 ACK 行为。
- `test_session_upload_queue.py`：按会话轮转、会话/租户 cap、租约、清理和队列隔离。
- `test_session_upload_worker.py`：先取租约再消费、背压、重试、DLQ、lease renewal。
- `test_session_upload_enqueue.py`：入队原子性、单会话排队上限和失败补偿。
- `test_session_upload_embedding_pool.py`：文档与会话 Embedding 并发池隔离。
- `test_pipeline_empty_document.py`：空文档成功和长事务隔离。
- `test_pipeline_text_safety.py`：NUL 和文本存储安全。
- `test_session_upload_process_task.py`：会话附件幂等、失败和删除事件。
- `test_pdf_scan_text_layer.py`：扫描页和隐藏文本层处理。
- `test_docx_loader.py`：DOCX 结构提取和页面 OCR。

文档修改不改变运行行为时，不需要运行完整后端套件。涉及队列、状态、存储或处理语义的代码变更，应至少运行对应聚焦测试，并报告实际执行命令。

## 19. 当前边界与演进方向

### 19.1 已知边界

- 正式文档去重不是数据库强唯一约束，并发上传相同内容仍可能竞争。
- Redis 不可用时的正式文档进程内降级不具备 Worker 路径的持久恢复能力。
- PEL 安全 idle 阈值较大，硬崩溃后的恢复可能等待约一个任务超时周期。
- 正式文档公平调度只有 KB 维度，没有文档租户级配额。
- 会话附件公平调度有 session 和租户维度，没有用户级配额或文件大小权重。
- 会话附件单会话排队上限是按 `queued + processing` 查询实现的软准入，不是数据库强约束；极高并发上传仍可能短暂竞争。
- `oldest_wait_ms` 尚未实现真实等待时间。
- 进程级 Embedding semaphore 只约束单进程。多 Worker 副本仍需要模型网关或服务侧配额。
- 会话附件默认独立 Worker 可隔离事件循环和进程资源，但不隔离共享 PostgreSQL、Redis、MinIO、Milvus 或模型服务故障。
- 删除后的 Milvus、MinIO 和 Neo4j 清理依赖后台任务或后续补偿。
- 摘要和图谱是 best-effort 派生能力，没有跨主文档与派生产物的原子事务。
- 事件向量使用每 KB 独立 collection，知识库很多时会增加 collection 数量。

### 19.2 可选演进

- 对 `(kb_id, file_hash)` 增加数据库唯一约束和并发冲突处理。
- 为正式文档公平调度增加租户级 cap 和真实老等待指标。
- 为外部索引清理增加持久化 outbox 或可重放清理任务。
- 为会话附件 pending-file cap 增加数据库级强约束或原子配额预留。
- 把事件向量纳入共享 collection 加 Partition Key 的拓扑。
- 增加队列迁移完成后的观测和自动验收脚本。

以上方向属于候选演进，不代表当前已交付行为。

## 20. 实现映射

本节只用于代码定位，不是完整实现说明。

| 责任 | 主要模块 |
|---|---|
| 文档 API 和准入 | `backend/app/api/document.py` |
| 会话附件 API | `backend/app/api/session_upload.py` |
| 文件对象存储 | `backend/app/storage/object_store.py` |
| 文档状态和块模型 | `backend/app/schema/db.py` |
| 公平调度 | `backend/app/pipeline/fair_scheduler.py` |
| 通用公平 Stream queue | `backend/app/pipeline/fair_queue.py` |
| 文档任务队列 | `backend/app/pipeline/queue.py` |
| 通用 Stream 机制 | `backend/app/pipeline/stream_queue.py` |
| 文档 Worker | `backend/app/pipeline/worker.py` |
| 处理流水线 | `backend/app/pipeline/pipeline.py` |
| 进度 | `backend/app/pipeline/progress.py` |
| 结构化日志 | `backend/app/pipeline/logging.py` |
| 会话附件服务、队列与 Worker | `backend/app/session_upload/` |
| 会话附件独立进程入口 | `backend/app/session_upload/worker_main.py` |
| 摘要旁路 | `backend/app/summary/` |
| 图谱旁路 | `backend/app/pipeline/graph/` |
| Milvus 正式库和会话库 | `backend/app/storage/milvus.py` |
| 事件向量 | `backend/app/storage/milvus_event_store.py` |
| 会话附件迁移与运维 | `backend/scripts/migrate_fair_ingestion_queues.py`、`docs/session-upload-fair-queue.md` |

