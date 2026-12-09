# Agent Note: Session upload fair queue

Status: implemented

## Problem

会话附件原先使用一个全局 FIFO Redis Stream 和共享 Worker 进程。一个会话批量上传时可以占满全部处理槽，另一个会话只能长期停在 `queued`。Worker 还会在执行容量可用前提前消费消息，造成协程和 PEL 无界增长。文档入库与交互式会话附件又共享进程级 Embedding 门控。

## Decision

引入独立的交互式公平队列：

```text
session_upload:fair:interactive:registry
session_upload:fair:interactive:ready
session_upload:fair:interactive:session:{session_id}:tasks
session_upload:fair:interactive:session:{session_id}:inflight
session_upload:fair:interactive:tenant:{tenant_id}:inflight
```

通用公平调度器现在支持自定义 Redis namespace、实体类型和可选租户轴。文档 KB 和会话队列共用调度状态机，但使用独立 key 和 Worker 类型。

会话调度规则：

- 按 `session_id` 做最久未服务轮转。
- 单会话动态 cap 受 `SESSION_UPLOAD_SESSION_MAX_INFLIGHT` 限制。
- 单租户动态 cap 受 `SESSION_UPLOAD_TENANT_MAX_INFLIGHT` 限制。
- 租约覆盖完整建索引时间，并持续续期。
- 通过一个 Lua 操作原子完成 XADD、generation 递增、registry、租户映射和 ready 注册。

`SessionUploadWorker` 先取得执行容量和公平租约，再读取消息，不再无限预消费。启动和周期恢复只把有 PEL 的会话重新加入 ready，实际认领仍走公平调度器。

新增独立入口 `app.session_upload.worker_main`，使用独立事件循环、线程池、数据库连接池和 Embedding 池。Compose 新增 `session-upload-worker`。旧同进程模式只能通过 `SESSION_UPLOAD_EMBEDDED_WORKER_ENABLED=true` 临时恢复，用于开发或受控回滚。

服务还会在写 MinIO 前检查单会话排队文件上限。超限返回 `429 session_upload_queue_full`。

## Alternatives considered

**只给现有全局 Stream 增加背压。** 已否决，因为只能限制 PEL 增长，不能解决会话间队头阻塞。

**保留一个 Worker 进程，再加一把 semaphore。** 已否决，因为交互附件仍共享文档事件循环、线程池和进程级 Embedding 门控。

**每个会话固定一个 Worker。** 已否决，因为会话动态且数量多，固定进程运维成本过高。

**保留全局 Stream，读取后再重排批次。** 已否决，因为 Redis Stream 一旦投递就完成所有权分配，预读又会重新造成 PEL 饥饿。

**长期双读兼容。** 已否决，与 KB 调度器相同：两套调度语义会让公平性、恢复和迁移状态含糊。迁移脚本执行一次受控切换。

## Consequences

单个会话不能再占满交互槽位，大上传仍在进行时后续会话也能获得处理机会。交互附件不再和文档入库争用同一个进程级 Embedding semaphore。

生产环境增加一个 Worker 进程和一组 Redis key。Embedding 容量必须在文档池和会话池之间显式分配。多 Worker 副本仍需要模型服务侧配额或统一网关，因为进程内 semaphore 无法保证集群总上限。

新 Worker 不读取旧 `session_upload:tasks`。存在旧积压的集群必须先完成会话迁移，再让新队列接收新流量。迁移 marker 防止 cleanup 重放已消费任务。

## Testing

回归覆盖会话公平轮转、会话和租户 cap、租约 TTL、原子入队、队列清理、Worker 背压、单会话排队上限、独立 Embedding 池，以及文档/会话迁移隔离。
聚焦的调度、队列、Worker、API 入队和迁移回归集通过 68 项。完整后端套件通过 922 项，另有 `test_kb_list_count_filter.py` 中 3 个既有 `client` fixture setup 错误。

本地真实环境使用 PostgreSQL、Redis、MinIO、Milvus、真实 API、独立 Session Worker 和已配置的远程 Embedding 服务验证。会话 A 先上传 16 个 Markdown 文件，随后会话 B 上传 1 个文件。B 约 1.714 秒完成，此时 A 仅完成 1/16。17 个文件总计约 17.561 秒完成；最终 Stream、PEL、ready session 和 active lease 均为 0。

迁移 CLI 在隔离的真实 Redis DB 上验证：dry-run 报告 3 个任务、2 个会话，实际迁移全部 3 个任务；第二次执行保持幂等；cleanup 删除旧 Stream 且没有重建已迁移任务。

生产部署、可观测性、迁移和回滚手册见 `docs/session-upload-fair-queue.md`。
