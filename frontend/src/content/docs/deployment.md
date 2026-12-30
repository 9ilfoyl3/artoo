## 运行拓扑

默认 Compose 拓扑包含：

- `frontend`
- `backend`
- `worker`
- `session-upload-worker`
- `migrate`
- `postgres`
- `redis`
- `minio`
- `milvus`、`etcd`
- 可选的 `neo4j`
- 启用执行能力时的 `sandbox-manager`

PostgreSQL 保存业务真源，MinIO 保存原件，Milvus 保存可重建向量索引，Redis 负责任务协调
与短期状态，Neo4j 保存可选图谱派生产物。

## 部署模式

项目支持本地开发、Docker Compose 和内网离线部署。离线发布包同时提供 amd64 与 arm64
产物，并区分首次部署包与应用更新包。

生产升级应先停止 Worker 与 Backend，再执行一次性迁移和容器更新。迁移在启动阶段串行化，
避免多副本并发执行 DDL。

## 模型与服务路由

- LLM：任意 OpenAI 兼容端点或 Ollama。
- Embedding / Rerank：任意 OpenAI 兼容远程服务。
- OCR / ASR：多 Provider、默认与 fallback 自动切换。

所有模型能力通过 HTTP 接入，Artoo 进程不内嵌外部模型。配置可在运行时热重载；进行中的
调用继续使用旧快照，新任务使用新配置。

## 权限与隔离

- 固定角色 `admin / member` 与知识库归属轴授权。
- 知识库私有、组织可见与点对点共享。
- 会话归属只允许本人访问。
- 多租户 RBAC、邀请注册、三类 API Key 与审计日志。
- 外部 MCP 工具输出被视为不可信输入。

## 容错边界

- 基础检索中的任意一路异常只影响该路。
- Agent 异常可降级到 hybrid 或纯检索结果。
- Reranker 异常时保留 RRF 结果。
- 图存储或事件集合异常时不阻断主检索链路。
- 沙箱容器丢失后可根据持久化映射重建，最终产物仍保存在对象存储中。
