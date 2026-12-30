# Artoo 离线部署运维手册

面向运维人员的生产 / 内网离线部署说明。开发侧已在有网机器上构建好离线包（`dist/` 目录），本手册涵盖从拿到离线包到部署、验证、日常运维的完整流程。

---

## 一、环境要求

| 项目 | 要求 |
| --- | --- |
| 操作系统 | Linux（x86_64 / arm64，与离线包架构一致） |
| Docker Engine | 20.10 及以上 |
| Docker Compose | V1（`docker-compose`）或 V2（`docker compose`）任一即可，脚本自动探测 |
| CPU / 内存 | 建议 8 核 16G 起步（Milvus + Neo4j 内存占用较高，开图谱建议 32G） |
| 磁盘 | 建议 100G 以上（镜像 + 向量库 + 上传文件 + 日志） |

> 架构必须匹配：`arm64` 服务器只能部署 `arm64` 架构的离线包，反之亦然。拿包前先与开发确认目标架构。

---

## 二、交付物说明

开发交付的 `dist/` 目录结构如下：

```
dist/
├── app-images.tar                     # 应用镜像（backend + frontend + sandbox-manager + artoo-aio）
├── infra-images.tar                   # 中间件镜像（首次完整包才有；更新包无此文件）
├── docker-compose.yml                 # 生产编排文件
├── .env.example                       # 配置模板
├── install.sh                         # 部署 / 运维一体化脚本
├── DELIVERY.md                        # 首次部署 / 更新部署实施手册
├── DEPLOY.md                          # 本运维手册
├── MIGRATION.md                       # v1.0.1 更新迁移说明
├── migrate_fair_ingestion_queues.py   # 旧队列迁移脚本（更新时使用）
├── SHA256SUMS                         # 镜像校验和
├── deploy/
│   ├── milvus-user.yaml               # Milvus mmap 调优配置
│   └── reset-knowledge-data.sh        # 知识数据清理脚本
└── frontend/public/config.js          # 前端运行时配置（挂载覆盖，改完刷新即生效）
```

将整个 `dist/` 目录拷贝到目标服务器任意路径（如 `/opt/artoo`），后续所有命令均在该目录内执行。

---

## 三、首次部署

进入 `dist/` 目录，执行：

```bash
cd /opt/artoo        # 你拷贝 dist/ 的实际路径
bash install.sh
```

脚本会按以下步骤自动执行：

1. **加载镜像** — 加载目录下所有 `*.tar` 镜像包
2. **检查配置** — 首次运行从 `.env.example` 生成 `.env`，并校验必填项
3. **兼容处理** — 自动适配 Compose V1/V2，处理网络冲突
4. **启动中间件** — 启动 etcd/minio/milvus/postgres/redis，等待全部 healthy（最多 150 秒）
5. **启动应用** — 启动 backend/worker/session-upload-worker/frontend/sandbox-manager

部署完成后脚本会打印访问地址：

```
前端: http://<服务器IP>:8888
后端: http://<服务器IP>:8000
```

### 关于必填配置

`.env.example` 已内置示例默认值，可直接启动。但**生产环境务必修改以下两项后重新部署**：

| 配置项 | 说明 | 生成方式 |
| --- | --- | --- |
| `JWT_SECRET` | JWT 签名密钥 | `python3 -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `SUPER_ADMIN_PASSWORD` | 初始超级管理员密码 | 自定义强密码，如 `Admin@xxxxxx` |

修改方式：

```bash
vi .env          # 编辑配置
bash install.sh  # 重新执行部署
```

若必填项为空，脚本会 fail-fast 并明确提示缺失项，不会带着空配置启动。

---

## 四、配置项说明（.env）

以下为运维常关注的配置，完整项见 `.env.example` 内注释。

### 端口与进程

| 配置项 | 默认值 | 说明 |
| --- | --- | --- |
| `FRONTEND_PORT` | 8888 | 前端访问端口 |
| `BACKEND_PORT` | 8000 | 后端 API 端口 |
| `BACKEND_WORKERS` | 2 | 后端进程数，单机约 50 人建议 2，最多 2~4 |
| `POSTGRES_PASSWORD` | postgres | 数据库密码，生产建议修改 |
| `TZ` | Asia/Shanghai | 时区，影响日志切分与时间显示 |

### 认证（必填）

| 配置项 | 说明 |
| --- | --- |
| `JWT_SECRET` | JWT 签名密钥，缺失则启动失败 |
| `SUPER_ADMIN_USERNAME` | 初始超管用户名，默认 `superadmin` |
| `SUPER_ADMIN_PASSWORD` | 初始超管密码，强制首次登录改密 |
| `REGISTRATION_MODE` | 注册模式：`invite_only`（默认，仅邀请）/ `self_serve`（开放注册） |

### 模型服务（选填，也可部署后在前端「模型管理」页配置）

- `LLM_BASE_URL` / `LLM_MODEL` / `LLM_API_KEY` — 大模型服务
- `EMBED_BASE_URL` / `EMBED_MODEL` — Embedding 服务（地址填到 `/v1`）
- `RERANK_BASE_URL` / `RERANK_MODEL` — Rerank 服务

> 模型地址不填也能启动，登录后可在前端界面配置。

### AIO Sandbox（可选）

`sandbox-manager` 已作为 `app` profile 的内置服务加入 Compose，和 backend
分离运行；它是唯一挂载 `/var/run/docker.sock` 的 Artoo 服务。生产默认：

```env
SANDBOX_ENABLED=false
AIO_BASE_IMAGE=enterprise-public-cn-beijing.cr.volces.com/vefaas-public/all-in-one-sandbox@sha256:...
SANDBOX_IMAGE=artoo-aio:latest
SANDBOX_IDLE_TTL_SECONDS=1800
SANDBOX_REAP_INTERVAL_SECONDS=60
SANDBOX_MAX_ACTIVE_CONTAINERS=20
```

启用前需要在构建机预拉官方 AIO 基础镜像并由构建步骤生成派生的 `artoo-aio`
镜像；目标机只需加载应用镜像包，修改 `.env` 后才开启 `SANDBOX_ENABLED=true`。
`artoo-aio` 预装固定版本 `python-docx`、带原生 GTK 界面和 `python3-uno`
绑定的 LibreOffice Writer/Calc/Draw/Impress，以及 Noto CJK 字体，使模型脚本
能复用官方镜像已有的虚拟显示与截图能力直接预览，或通过 UNO API 查询文档模型、
布局和页面信息，无需先导出 PDF；其余工具和服务沿用官方 AIO 镜像。
`/var/lib/artoo/sandboxes` 必须使用持久磁盘，保存用户级工作区和会话
`work/uploads/outputs`；最终产物仍写入 MinIO/S3。`sandbox-manager` 的 8100
端口只供 backend 访问，不要暴露到公网。

`make dev` 会在启动 manager 前构建 `artoo-aio:latest`；离线构建通过
`AIO_BASE_IMAGE` 指向官方基础镜像，再产出 `SANDBOX_IMAGE`。运行期首次对话请求会
异步预热 owner 的 AIO 容器，预热和 LLM 首轮推理并行，首次 `bash` 只在预热尚未完成时
等待。回滚时设置 `SANDBOX_ENABLED=false` 并重建 backend 即可，已发布产物和
workspace 不要删除。

### 性能调优（按硬件调整，不配用默认值）

| 配置项 | 作用 | 建议 |
| --- | --- | --- |
| `PIPELINE_MAX_CONCURRENT` | Worker 文档处理并发 | GPU 环境可推 3；CPU 环境建议 1-2 |
| `PIPELINE_FAIR_TARGET_PARALLELISM` | 文档公平调度目标总并发 | 与 Worker 副本和模型承载能力匹配 |
| `PIPELINE_EMBED_CONCURRENCY` | 文档批处理 Embedding 并发 | 远程模型报 429 时优先降低 |
| `SESSION_UPLOAD_EMBEDDED_WORKER_ENABLED` | 会话附件是否由主 backend 内嵌消费 | 生产必须为 `false`，使用独立进程 |
| `SESSION_UPLOAD_TARGET_PARALLELISM` | 会话附件公平调度目标并发 | 与 `session-upload-worker` 配置匹配 |
| `SESSION_UPLOAD_SESSION_MAX_INFLIGHT` | 单会话最大在途任务数 | 默认 1，防止一个会话批量上传阻塞其他会话 |
| `SESSION_UPLOAD_EMBED_CONCURRENCY` | 会话附件独立 Embedding 并发 | 与文档批处理并发分别核算 |

文档入库与交互附件使用独立 Worker 和独立 Embedding 门控。两者并发之和不能超过模型服务的总承载能力；多副本部署时要按副本数计算总并发，或由模型网关统一限流。

v1.0.1 的公平队列布局、更新迁移和回滚步骤见交付包根目录的 `MIGRATION.md`。

---

## 五、日常运维命令

所有命令在 `dist/` 目录内执行。`start/stop/restart/update` 末尾可加服务名，只操作单个服务。

| 命令 | 说明 |
| --- | --- |
| `bash install.sh status` | 查看所有服务状态 |
| `bash install.sh logs [服务名] [条数]` | 查看日志（默认应用日志 100 条，实时跟踪，Ctrl+C 退出） |
| `bash install.sh restart [服务名]` | 重启应用 / 指定服务（不重建、不加载镜像） |
| `bash install.sh start [服务名]` | 启动全部 / 指定服务 |
| `bash install.sh stop [服务名]` | 停止全部 / 指定服务（**数据保留**） |
| `bash install.sh down` | 停止并删除容器（**数据卷保留**） |
| `bash install.sh down-all` | 停止并删除容器 + 数据卷（⚠️ **清除所有数据**，需二次确认） |

可用服务名：`migrate` / `backend` / `worker` / `session-upload-worker` / `frontend` / `sandbox-manager` / `postgres` / `milvus` / `redis` / `etcd` / `minio` / `neo4j`

示例：

```bash
bash install.sh logs backend 200     # 看后端最近 200 条日志
bash install.sh restart backend      # 先停 Worker、执行迁移、重启后端、再恢复 Worker
bash install.sh restart session-upload-worker
bash install.sh status               # 查看服务健康状态
```

---

## 六、应用更新升级

### 新部署与更新的区别

| 场景 | 使用包 | 是否迁移公平队列 |
| --- | --- | --- |
| 新部署 | `v1.0.1-artoo-deploy-amd64/` 或 `v1.0.1-artoo-deploy-arm64/` | **不需要** |
| 已有环境更新 | `v1.0.1-artoo-update-amd64/` 或 `v1.0.1-artoo-update-arm64/` | **需要** |

新部署完成 `.env` 配置后执行 `bash install.sh`，不需要执行 document/session 公平队列迁移。

### 更新前检查与备份

1. 确认现场 CPU 架构与更新包一致。
2. 备份 `.env`、`docker-compose.yml`、PostgreSQL 和 Redis。
3. 检查现有容器名和镜像名。标准环境为 `arag-*` 容器、`artoo-backend` / `artoo-frontend` 镜像。
4. 如果现场使用 `amain-*` 或其它历史命名，不要整套覆盖 Compose，只合并新增服务、依赖和环境变量。
5. 确认没有误用 `artoo-legal-*` / `alegal-*` 镜像和配置。

### v1.0.1 更新流程

v1.0.1 引入新的公平队列布局，旧 Worker 不读取新队列。完整命令见包内 `MIGRATION.md`，顺序必须是：

```text
校验更新包
→ 备份配置、PostgreSQL、Redis
→ 加载 app-images.tar
→ 合并 Compose 与 .env
→ 停止 worker / session-upload-worker / backend
→ 执行数据库 migrate
→ document 公平队列 dry-run + 正式迁移
→ session 公平队列 dry-run + 正式迁移
→ 启动 backend / worker / session-upload-worker / frontend / sandbox-manager
→ 验收后清理旧队列
```

合并配置时必须确保：

- Compose 中存在独立 `session-upload-worker` 服务。
- `.env` 保留现场已有值，只补充新增变量。
- `.env` 设置 `SESSION_UPLOAD_EMBEDDED_WORKER_ENABLED=false`。

不要只执行 `bash install.sh update` 后立即开放业务：该脚本负责数据库迁移和应用容器重建，但公平队列迁移必须按 `MIGRATION.md` 单独执行。旧队列未迁移时，旧 Worker 不识别新队列，新 Worker 也不读取旧队列，任务会表现为长期排队。

### 回滚与旧镜像

更新前保留上一版完整包或更新包。更新脚本会为当前 backend/frontend/sandbox-manager 创建 `rollback-pre-update-<时间>` 标签；默认保留旧应用镜像。验收通过后才可考虑 `CLEAN_OLD_IMAGES=1` 清理。

公平队列迁移默认保留旧 Redis key。迁移验收前不要执行 `--cleanup`；需要回滚时保持旧 Worker 停止，并恢复旧应用和旧队列数据。

---

## 七、数据与备份

所有持久化数据存放在 Docker 命名卷中，`down`（不带 `-v`）不会删除：

| 数据卷 | 内容 |
| --- | --- |
| `postgres_data` | 业务数据库（用户、知识库元数据等） |
| `milvus_data` | 向量库 |
| `minio_data` | 对象存储（Milvus 后端 + 知识库源文件） |
| `upload_data` | 上传文档 |
| `etcd_data` / `redis_data` | Milvus 元数据 / 缓存队列 |
| `neo4j_data` | 知识图谱数据（仅开图谱时） |

备份建议：定期备份 `postgres_data`、`milvus_data`、`minio_data`、`upload_data` 四个卷。可用 `docker run --rm -v <卷名>:/data -v $(pwd):/backup alpine tar czf /backup/<卷名>.tar.gz -C /data .` 导出。

> ⚠️ `bash install.sh down-all` 会删除全部数据卷，属不可逆操作，执行前务必确认已备份。

---

## 八、端口清单

对外暴露端口（可在 `.env` 调整前两个）：

| 端口 | 服务 | 说明 |
| --- | --- | --- |
| 8888 | frontend | 前端 Web 访问（`FRONTEND_PORT`） |
| 8000 | backend | 后端 API（`BACKEND_PORT`） |
| 7474 | neo4j | 图谱浏览器管理台（仅开图谱时） |
| 7687 | neo4j | 图谱 Bolt 端口（仅开图谱时） |

中间件（etcd/minio/milvus/postgres/redis）在生产编排下**不对外暴露端口**，仅走容器内网 `arag-network` 互通。

---

## 九、可选：启用知识图谱

知识图谱默认关闭，不开零成本。启用需满足两个条件：

1. **离线包需含图谱支持** — 开发打包时须带 `--with-graph`（应用镜像内装 Neo4j 驱动，离线包额外导出 `neo4j:5-community` 镜像）。若拿到的是普通包，需向开发索要图谱版离线包。
2. **在 `.env` 设开关**：

```bash
GRAPH_ENABLE=true
NEO4J_USERNAME=neo4j
NEO4J_PASSWORD=<自定义强密码>
```

改完后重新执行 `bash install.sh`。脚本读取到 `GRAPH_ENABLE=true` 会自动把 Neo4j 一并纳入启动，无需额外命令。

> `NEO4J_URI` 由 compose 固定注入（`bolt://neo4j:7687`），无需配置。

---

## 十、常见排查

| 现象 | 排查方向 |
| --- | --- |
| 脚本报「未找到 Docker Compose」 | 服务器未装 Docker Compose，先安装 |
| 部分中间件未就绪 | `docker ps --filter name=arag-` 查看容器状态；Milvus 依赖 etcd/minio healthy 才启动，耐心等待 |
| 应用启动失败 | 先看 `bash install.sh logs migrate`，再看 backend；迁移失败时 Backend/Worker 不会启动 |
| 启动卡在数据库迁移 | 检查是否有 Worker 长事务；新版迁移有 5 秒 `lock_timeout`，会快速失败而不是无限等待 |
| 更新后文档一直排队 | 旧 `pipeline:tasks*` 未迁移，或旧 Worker 仍占用旧队列；按 `MIGRATION.md` 执行 document 迁移 |
| 更新后会话附件一直排队 | 旧 `session_upload:tasks` 未迁移；确认 `session-upload-worker` 已启动并按 `MIGRATION.md` 执行 session 迁移 |
| `session-upload-worker` 未启动 | 检查 Compose 是否合并了新服务，且 `SESSION_UPLOAD_EMBEDDED_WORKER_ENABLED=false` |
| 任务被重复处理 | 检查旧 Worker 是否已停止；迁移和新 Worker 启动期间只允许一套 Worker 消费 |
| 前端能开、问答报错 | 检查前端「模型管理」是否已配置 LLM / Embedding / Rerank 服务地址 |
| 改了 `config.js` 不生效 | 该文件挂载覆盖，改完刷新浏览器即可，无需重建 |
| 架构不匹配无法启动 | 确认离线包架构与服务器 CPU 架构一致（amd64 / arm64） |

---

## 十一、完整 .env 配置项对照表

下表覆盖 v1.0.1 `.env.example` 的全部配置项。带“生产必改”的项必须在首次部署或更新配置时替换，其它值按现场模型服务能力和硬件资源调整。

### 端口与进程

| 配置项 | 默认/示例 | 说明 |
| --- | --- | --- |
| `FRONTEND_PORT` | `8888` | 前端对外端口 |
| `BACKEND_PORT` | `8000` | 后端 API 对外端口 |
| `BACKEND_WORKERS` | `2` | Uvicorn backend 进程数；单机约 50 人建议 2，最多 2-4 |
| `POSTGRES_PASSWORD` | `postgres` | PostgreSQL 密码；生产必须修改，并与现场数据卷初始化密码一致 |
| `TZ` | `Asia/Shanghai` | 容器、日志和数据库显示时区 |

### 认证与初始管理员

| 配置项 | 默认/示例 | 说明 |
| --- | --- | --- |
| `JWT_SECRET` | 示例值 | JWT HS256 签名密钥；**生产必改**，使用随机长字符串 |
| `SUPER_ADMIN_USERNAME` | `superadmin` | 首次启动创建的超管用户名 |
| `SUPER_ADMIN_PASSWORD` | `superadmin123` | 初始超管密码；**生产必改**，首次登录强制改密 |
| `REGISTRATION_MODE` | `invite_only` | `invite_only` 仅邀请建号；`self_serve` 开放自助注册 |

### LLM、Embedding 与 Rerank

| 配置项 | 默认/示例 | 说明 |
| --- | --- | --- |
| `LLM_PROVIDER` | `vllm` | 大模型 provider 类型；应匹配实际 OpenAI 兼容服务 |
| `LLM_BASE_URL` | 空 | 大模型服务地址；也可部署后在前端模型管理中配置 |
| `LLM_MODEL` | 空 | 大模型名称 |
| `LLM_API_KEY` | 空 | 大模型访问密钥 |
| `EMBED_BASE_URL` | 空 | Embedding 服务地址，通常填写到 `/v1` |
| `EMBED_MODEL` | `BAAI/bge-m3` | Embedding 模型名称，必须与实际服务一致 |
| `EMBED_API_KEY` | 空 | Embedding 服务访问密钥 |
| `EMBED_SPARSE_ENABLED` | `true` | 是否启用 Sparse 向量；服务必须支持 `/embed_sparse` |
| `RERANK_BASE_URL` | 空 | Rerank 服务地址 |
| `RERANK_MODEL` | `BAAI/bge-reranker-v2-m3` | Rerank 模型名称 |
| `RERANK_API_KEY` | 空 | Rerank 服务访问密钥 |

### 数据库连接池与迁移

| 配置项 | 默认/示例 | 说明 |
| --- | --- | --- |
| `DB_POOL_SIZE` | `10` | 每个进程常驻数据库连接数 |
| `DB_MAX_OVERFLOW` | `20` | 每个进程在常驻池之外允许的突发连接数 |
| `DB_POOL_TIMEOUT_SECONDS` | `10` | 从连接池获取连接的最长等待时间 |
| `DB_POOL_RECYCLE_SECONDS` | `1800` | 连接回收周期，避免长期空闲连接失效 |
| `AUTO_MIGRATE_ON_STARTUP` | `false` | 生产由独立 `migrate` 服务迁移；不要改为多进程自动迁移 |
| `MIGRATION_LOCK_TIMEOUT_SECONDS` | `5` | 数据库迁移获取锁的最长等待时间 |
| `MIGRATION_STATEMENT_TIMEOUT_SECONDS` | `300` | 单条迁移语句超时时间 |

### 文档处理与知识库公平队列

| 配置项 | 默认/示例 | 说明 |
| --- | --- | --- |
| `THREAD_POOL_MAX_WORKERS` | `0` | Python 阻塞线程池上限；`0` 使用运行时默认值 |
| `PIPELINE_MAX_CONCURRENT` | `4` | 单个文档 Worker 同时处理的文档数 |
| `PIPELINE_FAIR_TARGET_PARALLELISM` | `4` | 文档公平调度集群总目标并发；多副本时填写总并发 |
| `PIPELINE_KB_MAX_INFLIGHT` | `4` | 单个知识库最大在途文档数；多 KB 竞争时调度器还会动态降低 |
| `PIPELINE_FAIR_LEASE_TTL_SECONDS` | `90` | 文档公平队列租约有效期 |
| `PIPELINE_FAIR_LEASE_RENEW_SECONDS` | `30` | 文档公平队列租约续期间隔 |
| `PIPELINE_FAIR_POLL_MS` | `100` | 公平调度空闲轮询间隔，单位毫秒 |
| `PIPELINE_EMBED_CONCURRENCY` | `4` | 所有文档共享的 Embedding 全局并发上限 |
| `PIPELINE_EMBED_PER_DOC_CONCURRENCY` | `2` | 单文档 Embedding 并发上限，必须小于全局并发 |
| `PIPELINE_EMBED_BATCH_SIZE` | `32` | 单批发送给 Embedding 服务的文本数 |
| `PIPELINE_EMBED_MAX_CONNECTIONS` | `20` | Embedding HTTP 连接池上限，应覆盖并发请求数 |
| `PIPELINE_OCR_CONCURRENCY` | `4` | 所有文档共享的 OCR 并发上限 |
| `PIPELINE_SLOW_LANE_MIN_MB` | `10` | 达到该大小的文件进入慢道，单位 MB |
| `PIPELINE_SLOW_MAX_CONCURRENT` | `1` | 单 Worker 慢道最大在途文档数，应为快道保留额度 |

### 会话附件交互队列

| 配置项 | 默认/示例 | 说明 |
| --- | --- | --- |
| `SESSION_UPLOAD_EMBEDDED_WORKER_ENABLED` | `false` | 生产必须为 `false`，使用独立 `session-upload-worker` |
| `SESSION_UPLOAD_MAX_CONCURRENT` | `4` | 会话附件 Worker 最大并发任务数 |
| `SESSION_UPLOAD_TARGET_PARALLELISM` | `4` | 会话附件公平调度集群总目标并发 |
| `SESSION_UPLOAD_SESSION_MAX_INFLIGHT` | `1` | 单会话最大在途任务数，避免单个会话阻塞其他会话 |
| `SESSION_UPLOAD_TENANT_MAX_INFLIGHT` | `4` | 单租户最大在途任务数 |
| `SESSION_UPLOAD_LEASE_TTL_SECONDS` | `90` | 会话队列租约有效期 |
| `SESSION_UPLOAD_LEASE_RENEW_SECONDS` | `30` | 会话队列租约续期间隔 |
| `SESSION_UPLOAD_POLL_MS` | `100` | 会话公平调度空闲轮询间隔，单位毫秒 |
| `SESSION_UPLOAD_MAX_PENDING_FILES_PER_SESSION` | `20` | 单会话最大排队文件数；超限返回 429 |
| `SESSION_UPLOAD_EMBED_CONCURRENCY` | `2` | 会话附件独立 Embedding 并发池 |
| `SESSION_UPLOAD_EMBED_PER_TASK_CONCURRENCY` | `1` | 单个会话附件任务的 Embedding 并发上限 |

### 知识图谱（可选）

| 配置项 | 默认/示例 | 说明 |
| --- | --- | --- |
| `GRAPH_ENABLE` | `false` | 图谱总开关；普通包默认关闭，开启需要图谱版镜像和 Neo4j |
| `NEO4J_USERNAME` | `neo4j` | Neo4j 用户名 |
| `NEO4J_PASSWORD` | `password` | Neo4j 密码；启用图谱时生产必须修改 |
| `NEO4J_MAX_POOL_SIZE` | `50` | Neo4j 应用连接池上限 |
| `NEO4J_CONN_TIMEOUT` | `5` | Neo4j 连接超时，单位秒 |
| `GRAPH_QUERY_TIMEOUT` | `10` | 单次图查询超时，单位秒 |
| `GRAPH_EXTRACT_CONCURRENCY` | `2` | 图谱抽取并发上限 |
| `GRAPH_EXTRACT_MAX_RETRIES` | `3` | 图谱抽取子任务最大重试次数 |

### 资源档位推荐

以下为参考手册的初始配置档位。共享服务器必须先看 `MemAvailable`、Swap、其它业务实际占用和 CPU load，不能只看 `MemTotal`。

| 现场资源 | `BACKEND_WORKERS` | `PIPELINE_MAX_CONCURRENT` | `PIPELINE_FAIR_TARGET_PARALLELISM` | `PIPELINE_KB_MAX_INFLIGHT` | backend `mem_limit` | worker `mem_limit` | `PIPELINE_SLOW_MAX_CONCURRENT` |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 可用内存 < 32G，CPU < 16 核 | 2 | 2 | 2 | 2 | 4g | 6g | 1 |
| 可用内存 32-64G，CPU 16-32 核 | 2 | 4 | 4 | 4 | 4g | 6g | 1 |
| 可用内存 64-128G，CPU 32-64 核 | 4 | 6 | 6 | 5 | 8g | 10g | 1 |
| 可用内存 > 128G，CPU > 64 核 | 4 | 8 | 8 | 6 | 8g | 12g | 2 |

`PIPELINE_FAIR_TARGET_PARALLELISM` 是集群总目标并发。单 Worker 时与 `PIPELINE_MAX_CONCURRENT` 一致；多 Worker 副本时填写所有副本的目标并发总和。`PIPELINE_KB_MAX_INFLIGHT` 建议略低于单 Worker 处理并发，为多个知识库同时上传保留全局槽位。

数据库连接数约束：

```text
(BACKEND_WORKERS + Worker 进程数)
× (DB_POOL_SIZE + DB_MAX_OVERFLOW)
≤ PostgreSQL max_connections - 预留连接
```

默认 PostgreSQL `max_connections=200`，建议至少保留 30 个连接给迁移、监控和运维。

| 进程配置 | `DB_POOL_SIZE` | `DB_MAX_OVERFLOW` | 最坏连接数 |
| --- | ---: | ---: | ---: |
| 2 backend + 1 worker | 8 | 16 | 72 |
| 2 backend + 1 worker | 10 | 20 | 90 |
| 4 backend + 1 worker | 10 | 20 | 150 |

### 大型环境推荐默认配置

适用于可用内存大于 128G、CPU 多于 64 核，且没有其它重负载业务大量争用资源的初始部署。现场必须根据真实峰值继续调整，不能直接长期固定。

```dotenv
BACKEND_WORKERS=4
PIPELINE_MAX_CONCURRENT=8

PIPELINE_FAIR_TARGET_PARALLELISM=8
PIPELINE_KB_MAX_INFLIGHT=6
PIPELINE_FAIR_LEASE_TTL_SECONDS=90
PIPELINE_FAIR_LEASE_RENEW_SECONDS=30
PIPELINE_FAIR_POLL_MS=100

PIPELINE_SLOW_LANE_MIN_MB=10
PIPELINE_SLOW_MAX_CONCURRENT=2

PIPELINE_EMBED_CONCURRENCY=12
PIPELINE_EMBED_PER_DOC_CONCURRENCY=2
PIPELINE_EMBED_BATCH_SIZE=32
PIPELINE_EMBED_MAX_CONNECTIONS=20

PIPELINE_OCR_CONCURRENCY=4
THREAD_POOL_MAX_WORKERS=32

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

DB_POOL_SIZE=10
DB_MAX_OVERFLOW=20
DB_POOL_TIMEOUT_SECONDS=10
DB_POOL_RECYCLE_SECONDS=1800

AUTO_MIGRATE_ON_STARTUP=false
MIGRATION_LOCK_TIMEOUT_SECONDS=5
MIGRATION_STATEMENT_TIMEOUT_SECONDS=300
```

该模板的最坏数据库连接数为 `(4 个 backend + 1 个 worker) × (10 + 20) = 150`，低于默认 200 个连接上限并保留 50 个连接余量。对应 Compose 建议内存上限：

```yaml
backend: 8g
worker: 12g
session-upload-worker: 3g
```

如果现场还运行其它重负载业务，或 Embedding、Reranker、OCR 服务容量有限，优先降低 `PIPELINE_MAX_CONCURRENT`、`PIPELINE_EMBED_CONCURRENCY` 和 `SESSION_UPLOAD_EMBED_CONCURRENCY`。文档入库和会话附件使用独立 Worker，但共享模型服务总容量，两个 Embedding 并发之和不能超过模型服务承载能力。

---

## 附：手动等价命令

`install.sh` 首次部署等价于（在 `dist/` 内）：

```bash
docker compose -f docker-compose.yml up -d etcd minio milvus postgres redis   # 起中间件，等 healthy
docker compose -f docker-compose.yml up -d migrate                            # 一次性迁移，必须成功退出
docker compose -f docker-compose.yml up -d backend worker session-upload-worker frontend sandbox-manager
```

> 生产脚本按显式服务名启动（不依赖 profiles），以兼容 Compose V1/V2。

更新部署的公平队列迁移不能省略，完整命令见 `MIGRATION.md`。核心顺序为：

```bash
docker compose stop worker session-upload-worker backend || true
docker compose up -d --force-recreate migrate
docker wait arag-migrate

docker compose run --rm --no-deps \
  -v "$PWD/migrate_fair_ingestion_queues.py:/app/scripts/migrate_fair_ingestion_queues.py:ro" \
  backend python -m scripts.migrate_fair_ingestion_queues --target document --dry-run
docker compose run --rm --no-deps \
  -v "$PWD/migrate_fair_ingestion_queues.py:/app/scripts/migrate_fair_ingestion_queues.py:ro" \
  backend python -m scripts.migrate_fair_ingestion_queues --target document --yes

docker compose run --rm --no-deps \
  -v "$PWD/migrate_fair_ingestion_queues.py:/app/scripts/migrate_fair_ingestion_queues.py:ro" \
  backend python -m scripts.migrate_fair_ingestion_queues --target session --dry-run
docker compose run --rm --no-deps \
  -v "$PWD/migrate_fair_ingestion_queues.py:/app/scripts/migrate_fair_ingestion_queues.py:ro" \
  backend python -m scripts.migrate_fair_ingestion_queues --target session --yes

docker compose up -d --force-recreate backend worker session-upload-worker frontend sandbox-manager
```
