# Agent Note: Upload concurrency admission and short transactions

Status: implemented

## Problem

上传接口从第一次权限查询开始一直持有请求级数据库会话，直到响应结束。单文件文档上传和会话附件上传可能在读取请求体、计算哈希、写 MinIO、生成缩略图期间一直占用 PostgreSQL 连接。文件夹上传还会把一条事务跨过整个 multipart 批次。多用户同时上传时，即使 PostgreSQL 总连接尚未耗尽，单个 API 进程的连接池也可能先被占满。

WeKnora 有三个可借鉴的控制点：限制数据库最大打开连接数、把昂贵解析放入持久后台队列、对突发请求入口增加显式全局和单用户并发闸门。Artoo 已经有持久 Worker 队列，本次补齐请求准入和事务边界。

## Decision

新增所有 API 进程共享的 Redis `UploadAdmissionGate`：

- 全局默认并发：`UPLOAD_ADMISSION_MAX_CONCURRENT=24`。
- 单租户默认并发：`UPLOAD_ADMISSION_PER_TENANT_MAX_CONCURRENT=6`。
- 等待预算：`UPLOAD_ADMISSION_WAIT_SECONDS=30`。
- 租约 TTL：`UPLOAD_ADMISSION_LEASE_TTL_SECONDS=3600`。

准入通过 FastAPI dependency 应用于知识库单文件上传、文件夹上传、URL 转存和会话附件上传。闸门持续饱和时返回 `429 upload_admission_busy`。Redis 异常时退化为进程内 semaphore，而不是取消并发上限。

上传路由现在会在读取请求体或访问对象存储前提交授权读事务。重复检查完成后先提交，再写 MinIO。文件夹上传先持久化目录结构，再逐文件执行短读事务和短写事务。会话附件和 URL 导入遵循同样规则。

默认 PostgreSQL 连接预算从每进程 `10+20` 收紧为 `8+12`。两个 Uvicorn worker、一个文档 Worker 和一个 Session Worker 的最坏应用连接数约为 80，相对 PostgreSQL 200 连接保留充足余量。

## Alternatives considered

**只提高 PostgreSQL `max_connections` 和连接池。** 已否决，因为只是把压力转移到数据库内存和进程调度，上传请求仍会跨外部 I/O 持有连接。

**依赖前端上传并发配置。** 已否决，因为前端不是强制边界，脚本、多用户和其他 API 客户端都能绕过。

**只使用进程内 semaphore。** 已否决作为主方案，因为多个 Uvicorn worker 会各自获得完整配额。Redis 不可用时它只作为降级保护。

**把所有上传校验都移到 Worker。** 已否决，因为 API 仍需在确认上传前完成鉴权、大小、去重和对象持久化。

## Consequences

批量上传会在占满 API 数据库连接池之前被限制。等待超过预算时，客户端收到明确的 429，而不是 SQLAlchemy 深层的 pool timeout。

文件夹上传现在会在文件处理前提交目录创建。即使某个文件后续失败，已创建目录仍会保留，符合现有逐文件结果契约。

Redis 进入上传热路径。Redis 故障时退化到单进程上限，总容量可能暂时变成 `worker 数 × 配置上限`。运维需要同时监控 `upload_admission_busy` 和 `pg_stat_activity`。

## Testing

回归覆盖全局和租户准入、槽位释放、本地降级，以及会话上传在文件读取前结束事务。聚焦的准入、事务边界、会话 API、入队和集成回归集通过 22 项。完整后端套件通过 928 项，另有 `test_kb_list_count_filter.py` 中 3 个既有 `client` fixture setup 错误。

真实 API 验证在单租户上限为 6 时并发上传 6 个文件，全部返回 `202`，耗时约 0.227 秒。将上限压到 1、等待预算设为 0.2 秒后，6 个并发上传中 2 个返回 `202`、4 个返回客户端可处理的 `429`，总耗时约 0.453 秒。压测后 PostgreSQL 没有 `idle in transaction` 会话。
