# Upload Transaction Boundaries

> 状态：已实现
>
> 更新日期：2026-12-14

## 目标

允许用户连续提交批量上传，不因服务端上传并发槽位收到额外 429，同时避免
HTTP 请求跨文件读取、MinIO 和网页抓取长期占用数据库连接。

## 事务边界

以下阶段不得持有数据库事务：

- 请求体读取和哈希
- MinIO 上传、删除和缩略图
- 网页抓取与封面下载
- Redis 入队

具体规则：

- 单文件文档上传：授权读取后立即提交；重复检查后再次提交；再写 MinIO。
- 文件夹上传：先提交目录结构，再逐文件使用短读事务和短写事务。
- URL 转存：授权读取后提交；抓取网页后再进行重复检查。
- 会话附件：会话归属校验后提交；随后由 Service 使用独立短会话完成排队上限检查和记录创建。

## 并发模型

- API 负责鉴权、准入、对象存储和轻量数据库写入。
- 文档处理与会话附件建索引继续由持久 Worker 队列执行。
- 前端普通多选上传仍限制 3 个并行请求，避免浏览器一次制造过多请求。
- 不增加服务端用户可见的上传准入 429；用户可以持续提交，处理进度由队列和状态接口反馈。

PostgreSQL 默认每进程连接预算保持：

```dotenv
DB_POOL_SIZE=10
DB_MAX_OVERFLOW=20
```

默认 PostgreSQL `max_connections=250`。完整数据库连接预算应按所有 API 和 Worker
进程统一计算；默认 2 个 Backend worker、1 个文档 Worker 和 1 个 Session Worker
最坏约 120 个应用连接，仍保留约 130 个连接给迁移、监控和运维。

## 验证

```bash
cd backend
../.venv/bin/python -m pytest \
  tests/test_upload_transaction_boundaries.py \
  tests/test_session_upload_api.py \
  tests/test_session_upload_enqueue.py -q
```

重点确认：

- 读取上传文件时数据库 Session 已不在事务中。
- 会话归属校验提交后才读取文件。
- 文件夹和多文件批次没有长事务跨 MinIO。
- 用户可以连续提交上传，重处理由队列托管。

本地真实 API 验证中，同一用户并发提交 10 个会话附件，全部返回 `202`，
总耗时约 0.718 秒，没有上传准入 429。完整后端套件为 `924 passed`，另有 3 个
既有 `client` fixture 配置错误。
