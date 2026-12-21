# Agent Note: Upload transaction boundaries without admission throttling

Status: implemented

## Problem

上传接口原先会在读取请求体、计算哈希、写 MinIO 和遍历文件夹批次期间持续持有请求级数据库事务。多用户并发上传时，API 连接池会被远长于实际数据库工作的时间占住。

之后曾增加 Redis 上传准入闸门作为额外保护，但它让正常批量上传行为更难理解，并可能在等待窗口结束后向用户返回 429。产品侧希望允许用户连续提交上传，通过队列和状态接口展示异步处理进度。

## Decision

移除上传准入闸门、Redis 租约、等待重试、429 错误、相关配置和测试。

保留事务边界改造：

- 在读取请求体和对象存储 I/O 前提交授权读事务。
- 在写 MinIO 前提交重复检查。
- 在逐文件处理前提交目录创建。
- 文件夹上传对每个文件使用短读事务和短写事务。
- 会话附件和 URL 导入使用短设置事务。

重处理继续交给持久文档队列和会话公平队列。前端普通多文件上传仍最多并行 3 个请求，但服务端不再增加用户可见的上传限流。

PostgreSQL 每进程连接预算恢复为 `10+20`。Compose 将 `max_connections` 提高到 250，并给 PostgreSQL 6G 硬内存上限和 1.5G 软预留；默认一个 API 容器加两个 Worker 的部署仍保留约 130 个连接余量。

`backend/benchmarks/service_concurrency.py` 可绕过 Artoo 侧限流，直接以阶梯并发探测 Embedding 或 OCR 服务，输出最高稳定并发及 75% 推荐值，供运维据此设定 `PIPELINE_EMBED_CONCURRENCY`、`SESSION_UPLOAD_EMBED_CONCURRENCY` 和 `PIPELINE_OCR_CONCURRENCY`。

## Alternatives considered

**保留 Redis 全局/租户上传闸门。** 已否决，因为它增加跨进程租约状态、配置、降级逻辑和用户可见 429，而短事务已经显著降低原始风险。

**同时撤销闸门和事务改造。** 已否决，因为跨外部 I/O 的长请求事务才是连接池风险根源。

**所有上传都先进入持久队列再返回。** 本次已否决，因为 API 仍必须在确认上传前完成鉴权、大小、去重和对象持久化。昂贵解析和索引已经异步执行。

## Consequences

用户可以持续提交上传，排队处理可通过现有状态接口观测。上传接收不再有额外应用级 429 阈值。

API 仍受有界数据库连接池、短事务、前端并发、对象存储容量和后台公平队列保护。极端突发仍可能出现普通数据库 pool timeout，但连接不会再被有意跨 MinIO 或解析 I/O 长期持有。

## Testing

回归覆盖会话文件读取前事务已结束，并保持既有会话上传和入队行为。原 Redis 准入测试和文档随闸门一起删除。聚焦的事务和会话上传回归集通过 18 项。完整后端套件通过 924 项，另有 `test_kb_list_count_filter.py` 中 3 个既有 `client` fixture setup 错误。

真实 API 验证由同一用户并发提交 10 个会话附件，全部返回 `202`，耗时约 0.718 秒，没有出现上传准入繁忙响应。

在 `backend/` 下执行 `python -m benchmarks.service_concurrency --help` 可确认压测 CLI 可加载；实际测量需针对真实 Embedding 或 OCR 服务运行。
