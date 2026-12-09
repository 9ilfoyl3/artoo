# Session Upload Fair Queue Runbook

> 状态：已实现
>
> 更新日期：2026-12-09
>
> 关联文档：[Artoo 设计文档](../ARCHITECTURE.md) · [文件处理生命周期](architecture/file-processing-lifecycle.zh.md) · [Open API](../artoo-open-api.md)

本文是会话附件公平调度、独立 Worker、容量配置和生产迁移的运行手册。

## 1. 目标

会话附件属于交互型任务。设计目标是避免以下问题：

- 单个会话批量上传占满全部处理槽，其他会话长期停在 `queued`。
- Session Worker 无背压预取，导致 PEL 和等待协程无限增长。
- 文档入库的大文件处理争用同一事件循环和 Embedding 并发池。
- 多 Worker 副本中，一个 Worker 提前领取全部消息，其他 Worker 饥饿。

## 2. 队列布局

会话附件不再使用全局 `session_upload:tasks`。新布局：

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

调度规则：

1. ready ZSET 按最久未服务排序 `session_id`。
2. 单会话动态 cap 为 `target_parallelism / ready_session_count`，并受
   `SESSION_UPLOAD_SESSION_MAX_INFLIGHT` 限制。
3. 单租户动态 cap 按活跃租户数计算，并受
   `SESSION_UPLOAD_TENANT_MAX_INFLIGHT` 限制。
4. Worker 必须先取得租约再读取消息，不再无限预取。
5. Worker 崩溃后租约过期，其他 Worker 可接管；PEL 只在安全 idle
   时间后认领。
6. 排空或删除会话时清理 Stream、registry、ready、inflight 和 generation。

## 3. 独立 Worker

生产默认启动独立进程：

```bash
cd backend
python -m app.session_upload.worker_main
```

Compose 服务名为 `session-upload-worker`。原 `app.worker_main` 默认不再启动
Session Worker，可通过 `SESSION_UPLOAD_EMBEDDED_WORKER_ENABLED=true` 临时恢复
单进程模式，仅建议用于开发或受控回滚。

独立进程隔离了事件循环、线程池、数据库连接池和 Redis 客户端。交互附件使用
`SESSION_UPLOAD_EMBED_CONCURRENCY` 独立 Embedding 池；文档入库使用
`PIPELINE_EMBED_CONCURRENCY`。

多副本部署时，`PIPELINE_EMBED_CONCURRENCY` 和
`SESSION_UPLOAD_EMBED_CONCURRENCY` 是单进程上限。必须按副本数计算总压力，或由
Embedding 网关/模型服务提供统一配额。

## 4. 配置

```dotenv
PIPELINE_EMBED_CONCURRENCY=4
PIPELINE_EMBED_PER_DOC_CONCURRENCY=2

SESSION_UPLOAD_EMBEDDED_WORKER_ENABLED=false
SESSION_UPLOAD_MAX_CONCURRENT=4
SESSION_UPLOAD_TARGET_PARALLELISM=4
SESSION_UPLOAD_SESSION_MAX_INFLIGHT=1
SESSION_UPLOAD_TENANT_MAX_INFLIGHT=4
SESSION_UPLOAD_LEASE_TTL_SECONDS=90
SESSION_UPLOAD_LEASE_RENEW_SECONDS=30
SESSION_UPLOAD_POLL_MS=100
SESSION_UPLOAD_MAX_PENDING_FILES_PER_SESSION=20
SESSION_UPLOAD_EMBED_CONCURRENCY=2
SESSION_UPLOAD_EMBED_PER_TASK_CONCURRENCY=1
```

`SESSION_UPLOAD_TARGET_PARALLELISM` 表示集群目标并发，不是单进程并发。

容量建议：

- 模型服务总并发为 6：文档批处理 4，会话附件预留 2。
- 单会话默认最多 1 个在途任务，保证其他会话至少能获得处理机会。
- 单租户上限是上限而非固定预留；只有一个租户活跃时仍可使用全部交互槽位。
- 单会话排队附件超过上限时 API 返回 `429 session_upload_queue_full`。

## 5. 指标与排障

管理员接口：

```text
GET /api/system/session-upload-stats
```

返回字段：

- `stream_length`
- `pending_count`
- `active_workers`
- `dlq_length`
- `ready_sessions`
- `active_session_leases`

健康状态：

- 正常运行时 PEL 应接近当前在途任务数，不应持续无界增长。
- `ready_sessions=0` 且 `active_session_leases=0` 表示交互队列已排空。
- `oldest_wait_ms` 当前保留兼容字段，公平排序由单调 dispatch score 完成。

日志至少关注：

- 租约续期失败或过期。
- `session_upload:dlq` 增长。
- 上传接口返回 `429`。
- Embedding `429`、超时或熔断。

## 6. 迁移

迁移脚本同时支持文档和会话目标：

```bash
cd backend

# 文档 KB 公平队列
python -m scripts.migrate_fair_ingestion_queues --target document --dry-run

# 会话附件公平队列
python -m scripts.migrate_fair_ingestion_queues --target session --dry-run
```

会话附件切换步骤：

1. 备份 Redis，并记录 `session_upload:tasks` 和 PEL 情况。
2. 暂停新会话附件上传，或进入短维护窗口。
3. 停止旧 Session Worker。
4. 执行 dry-run：

```bash
python -m scripts.migrate_fair_ingestion_queues --target session --dry-run
```

5. 执行迁移：

```bash
python -m scripts.migrate_fair_ingestion_queues --target session --yes
```

6. 启动新 API 和 `session-upload-worker`。
7. 验证 `session-upload-stats`、上传完成和 PEL 清空。
8. 重新开放上传并观察至少一个业务高峰。
9. 清理旧 Stream：

```bash
python -m scripts.migrate_fair_ingestion_queues --target session --cleanup --yes
```

脚本会记录 verified marker 和 imported-ID journal。`--cleanup` 是独立阶段，
不会重新复制新 Worker 已消费的任务。没有 verified marker 时 cleanup 会拒绝执行。

## 7. 回滚

- 在重新开放流量前回滚：停止新 Worker，保留或恢复旧 Stream，启动旧版本。
- 新流量已经进入 fair key 后需要回滚：必须先提供 fair queue 到 legacy queue
  的反向迁移，不能直接启动旧 Worker，否则新任务会不可见。
- `SESSION_UPLOAD_EMBEDDED_WORKER_ENABLED=true` 只用于临时把 Worker 放回主进程，
  不改变队列布局。

## 8. 本地验证结果

本地真实环境使用 PostgreSQL、Redis、MinIO、Milvus 和远程 Embedding 服务验证：

- 会话 A 连续上传 16 个 Markdown 附件，随后会话 B 上传 1 个附件。
- B 在约 1.714 秒完成，此时 A 只完成 1/16。
- 17 个附件最终全部完成，总耗时约 17.561 秒。
- 排空后 `ready_sessions=0`、`active_session_leases=0`、PEL 为 0。
- 隔离 Redis DB 上验证 dry-run、实际迁移、重复执行幂等和 cleanup。
