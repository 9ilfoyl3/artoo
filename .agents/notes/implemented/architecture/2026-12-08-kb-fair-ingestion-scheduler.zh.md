# Agent Note: KB fair ingestion scheduler

Status: implemented

## Problem

所有知识库文档入库任务共用一个 Redis Stream。一个 KB 的文件夹上传会把材料连续追加到 Stream，Worker 按 FIFO 消费。在四个处理槽下，最先上传的 KB 可以用几百篇文档占满全部槽位，其他 KB 长期停在 `0/N`。

WeKnora 使用 worker pool 隔离和单 KB 在途上限，但没有直接提供 `kb_id` round-robin Stream。Artoo 需要让调度器在活跃 KB 之间选择，而不是只把 `kb_id` 当作 payload 元数据。

## Decision

为文档入库引入 work-conserving 的按 KB 公平调度器。主布局为：

```text
pipeline:fair:{lane}:registry
pipeline:fair:{lane}:ready
pipeline:fair:{lane}:kb:{kb_id}:tasks
pipeline:fair:{lane}:kb:{kb_id}:inflight
pipeline:fair:{lane}:kb:{kb_id}:generation
```

`lane` 为 `fast` 或 `slow`。每个 KB 拥有自己的任务 Stream；共享 ready ZSET 按最近服务时间排序 KB；每个 KB 的 inflight ZSET 保存租约 token。调度器选择“仍未超过在途上限、且最久未被服务”的 KB。没有竞争 KB 时，单个 KB 可以使用全部槽位；多个 KB 就绪时降低单 KB 在途上限，避免一个 KB 独占 worker pool。

上限由配置的目标并发和 ready KB 数推导，并受 `PIPELINE_KB_MAX_INFLIGHT` 约束。租户级上限作为后续控制项；首个实现明确只按 `kb_id` 调度。

`FairIngestionScheduler` 实现 Lua 原子预留、带 key TTL 延长的单 KB 租约续期、按过期租约恢复、空 Stream 竞态的 generation 守卫，以及最久未服务排序。`TaskQueue` 通过泛型 Stream 队列保留既有 DLQ/PEL 语义，同时暴露按 KB 的 `enqueue`、`acquire`、`consume`、`ack`、恢复和删除清理操作。入队会在同一个 Lua 操作中追加 Stream 条目并把 KB 注册为 ready，避免连接中断后已接受任务滞留。Pipeline worker 在文档完整运行期间续租，并只消费租约对应的 KB。

新代码只读取公平队列布局。旧 `pipeline:tasks` 与 `pipeline:tasks:slow` 在切换时由 `backend/scripts/migrate_fair_ingestion_queues.py` 一次性迁移；不保留常驻双读兼容路径。

迁移脚本要求先停止旧 Worker 和 API 入队路径。它只读取 `last-delivered-id` 之后尚未投递的 Stream 条目，以及 PEL 中残留条目，并用确定性目标 ID 重建。已 ACK 的历史条目不会重放。旧投递次数和 PEL 归属明确不迁移，使新调度器从干净的投递纪元开始。除非验收后显式使用 `--cleanup`，否则保留旧 key 供回滚。首次迁移会写入校验通过标记和已导入 ID 日志；`--cleanup` 是独立阶段，只删除旧 key，不会重新入队新 Worker 已消费的任务。

## Alternatives considered

**保留全局 Stream，并在 `XREADGROUP` 后按批排序。** 已否决，因为 Redis 先返回最旧消息。只包含第一个 KB 积压的批次无法露出其他 KB，而且已经读取的消息若要重排，需要另一套归属模型。

**只移植 WeKnora 的单 KB 在途上限。** 已否决，因为上限只能限制独占，不能在 KB 之间选择。热 KB 仍会在后续 KB 之前持续补满槽位。

**每个 KB 固定一个 Worker 进程或 asynq server。** 已否决，因为 KB 动态且数量多。固定 worker pool 运维成本高，也不能自适应活跃 KB 数量。

**长期保留旧队列双读兼容。** 已否决，因为会保留两套调度语义，使公平性、PEL 恢复和可观测性含糊。一次性迁移更简单，也更易测试。

**复制 `XRANGE` 返回的全部条目。** 已否决，因为当前队列 ACK 但不删除 Stream 条目。复制整个 Stream 会重放已完成文档。迁移必须使用消费组游标和 PEL。

## Consequences

一个 KB 的文件夹上传不再饿死后续所有 KB。只有单个 KB 就绪时，仍以 work-conserving 方式使用全部能力；多个 KB 有负载时，服务在案件之间展开。

调度器增加 Redis 状态与 Lua 预留。租约续期、过期槽位清理、空 Stream 竞态处理成为必需的运行时行为。迁移需要受控的停机切换，并在删除旧 key 前保留回滚窗口。

临时迁移脚本不是永久兼容契约；部署集群完成切换后应移除。任务 payload 不变，因此 API 和持久化文档契约不变。

部署需要显式观测 ready KB 数、单 KB inflight、最老等待时间、迁移计数、租约续期失败和旧 key 保留状态。删除知识库时会移除其公平队列 Stream、registry 成员、ready 成员、inflight 集合和 generation key。

调度器随后在 [session-upload-fair-queue](2026-12-09-session-upload-fair-queue.zh.md) 中泛化并复用于交互式会话附件上传。

## Testing

迁移回归使用 fakeredis 覆盖：

- `last-delivered-id` 之前已 ACK 的历史不会重放。
- `last-delivered-id` 之后尚未投递的条目会迁移。
- PEL 条目会纳入，且 dry-run 不改变旧 PEL。
- 重跑不会重复写入已复制条目。
- 只有校验通过后，`--cleanup` 才删除旧 key。

`backend/tests/test_fair_scheduler.py`、`test_pipeline_queue.py` 与 `test_fair_ingestion_behavior.py` 覆盖最久未服务选择、单 KB 在途上限动态降低、单 KB 占用空闲能力、租约过期、generation 守卫的空 Stream、PEL 恢复辅助、DLQ 行为、慢道队列构造，以及“大 KB 未完成前后续 KB 已开始”的 130 文档回归。

聚焦的队列、调度、Worker、迁移、会话上传和图谱回归集通过 97 项。完整后端套件通过 922 项，另有 `test_kb_list_count_filter.py` 中 3 个既有 `client` fixture setup 错误。

租约续期会显式延长 inflight key 的 TTL，避免运行时间超过一个租约窗口的文档悄然丢失 KB 并发账目。迁移回归同时验证：校验标记不存在时 cleanup 必须拒绝执行，且初次迁移后已被消费的公平任务不会被 cleanup 重新创建。

本地 API/Worker 验证先向 KB A 上传 30 篇 Markdown 文档，再向 KB B 上传 1 篇后到文档。Worker 启动时两个 KB 都已排队，日志显示 B 与 A 的首批文档同时进入初始派发集合。该 31 篇测试批次在本机约 4 秒内达到 A 30/30、B 1/1 completed。另一组 8+1 API 实测也达到 8/8 与 1/1 completed，队列清空后为 `ready_kbs=0`、`active_leases=0`。
