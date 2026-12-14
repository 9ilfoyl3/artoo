# Upload Concurrency Admission

> 状态：已实现
>
> 更新日期：2026-12-14

## 目标

避免批量用户和批量文件同时上传时，HTTP 请求无限并发、长时间占用 PostgreSQL
连接，并进一步拖垮 API、Worker 和数据库。

## 分层保护

1. Redis 全局上传准入：

```dotenv
UPLOAD_ADMISSION_MAX_CONCURRENT=24
```

所有 API 进程共享同一 Redis lease ZSET。Redis 不可用时退化为进程内 semaphore，
仍能限制单进程突发。

2. Redis 租户上传准入：

```dotenv
UPLOAD_ADMISSION_PER_TENANT_MAX_CONCURRENT=6
```

防止一个租户通过多个用户或脚本占满全部上传槽。

3. 等待预算：

```dotenv
UPLOAD_ADMISSION_WAIT_SECONDS=30
```

超过预算返回 `429 upload_admission_busy`，不继续排队占内存。

4. 数据库连接预算：

```dotenv
DB_POOL_SIZE=8
DB_MAX_OVERFLOW=12
```

单进程最坏 20 个连接。默认 2 个 Backend worker、1 个文档 Worker、1 个
Session Worker 时，总量约 80，为 PostgreSQL 迁移、监控和运维保留余量。

## 事务边界

以下外部 I/O 不得持有数据库连接或行锁：

- 文件读取和哈希
- MinIO 上传、删除、缩略图
- 网页抓取和封面下载
- Redis 入队

文档上传在授权读取后立即提交。重复检查完成后再次提交，然后才写 MinIO。
文件夹上传先提交目录结构，再逐文件处理；每个文件使用独立的短读事务和短写事务。
会话附件和 URL 导入也先结束授权事务，再访问文件或网络。

## 验证

```bash
cd backend
../.venv/bin/python -m pytest \
  tests/test_upload_admission.py \
  tests/test_upload_transaction_boundaries.py \
  tests/test_session_upload_api.py \
  tests/test_session_upload_enqueue.py -q
```

重点确认：

- Redis 全局和租户上限生效。
- 释放后上传槽可复用。
- Redis 不可用时本地闸门仍有限制。
- 上传路由读取文件时已经不在数据库事务中。
- 批量上传期间 `pg_stat_activity` 不出现长时间 `idle in transaction`。

本地真实 API 验证：

- 默认单租户上限 6：6 个并发上传全部 `202`，约 0.227 秒。
- 临时把上限压到 1、等待 0.2 秒：6 个并发请求中 2 个 `202`、4 个 `429`，
  约 0.453 秒。
- 压测结束后 PostgreSQL 无 `idle in transaction`。
- 完整后端套件 `928 passed`，另有 3 个既有 `client` fixture 配置错误。
