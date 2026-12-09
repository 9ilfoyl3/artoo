# Agent Note: Architecture documentation and file lifecycle baseline

Status: implemented

## Problem

Artoo 的当前架构知识分散在 README 摘要、代码注释、按变更组织的 `.kiro/specs` 和 Agent Notes 中。根 README 还链接到 `ARCHITECTURE.md` 与 `ARCHITECTURE_EN.md`，但两个文件都不存在。按知识库公平入库调度落地后，也没有一份当前文档完整描述文件从准入、排队、处理、重试、旁路到删除的生命周期。维护者需要自行判断哪些设计已经交付，哪些仍只是提案。

## Decision

新增双语当前架构入口：

- `ARCHITECTURE.md`
- `ARCHITECTURE_EN.md`

该入口负责当前系统地图、运行时拓扑、分层边界、数据归属、一致性规则、已知限制和文档权威规则，并链接到 Open API、部署手册、Agent Notes 和变更工作区。

新增独立双语文件生命周期设计：

- `docs/architecture/file-processing-lifecycle.zh.md`
- `docs/architecture/file-processing-lifecycle.en.md`

生命周期文档负责正式文档和会话附件的准入、状态机、正式文档快慢道、按知识库和按会话公平调度、会话与租户在途 cap、独立 Session Worker 进程、租约与 PEL 恢复、DLQ、Worker 执行、处理阶段、进度、重试/取消/删除、摘要与图谱旁路、跨存储一致性、容量限制、可观测性和测试边界。

`.kiro/specs` 作为变更工作区和历史设计输入保留，不再作为当前运行时行为的唯一权威。已交付行为由代码、当前架构文档和已实现 Agent Notes 共同确定。README 与 README_EN 的文档表同步指向新文档。

## Alternatives considered

**继续把 `.kiro/specs` 当作主要架构文档。** 已否决，因为这些文件绑定单次变更，包含提案阶段文字，也不会持续同步公平队列迁移或执行隔离边界等后续交付行为。

**把架构总览和完整文件生命周期放进一份超大文档。** 已否决，因为生命周期变化更频繁，队列和状态机细节会淹没系统入口。

**从代码注释生成设计文档。** 已否决，因为注释只服务局部实现，不提供系统边界、备选方案、故障域或维护者需要的一致性决策。

**只在 Agent Note 中记录决定。** 已否决，因为 note 记录的是原因，不是工程师修改代码前需要的当前运行模型和文档地图。

## Consequences

Artoo 现在有稳定的架构入口，文件生命周期也有明确的当前文档。新贡献者可以区分当前行为与变更提案，并通过链接找到协议和部署权威。

双语文档必须保持同步。文件准入、队列布局、状态名、默认值、恢复语义、存储归属或删除行为变化时，必须在同一变更中更新生命周期文档。分层或一致性规则变化时，必须更新架构总览。

生命周期文档会有意重复少量高层架构背景，以保证它可以独立使用。该重复仅用于建立上下文，不替代顶层架构地图。

## Testing

文档内容已对照当前通用公平调度器、文档和会话队列、文档与 Session Worker 进程、pipeline、文档 API、会话上传准入、摘要 lane、图谱 lane、存储配置、迁移脚本和 Agent Notes 检查。
会话附件公平队列运行手册继续作为部署、可观测性、迁移和回滚的权威文档。

验证使用 `git diff --check` 和本地 Markdown 链接检查，覆盖新的架构入口和生命周期文档。本变更是文档变更，不包含运行时行为修改。聚焦的会话队列、Worker、入队和 Embedding 池回归集通过 26 项：

`../.venv/bin/python -m pytest tests/test_session_upload_queue.py tests/test_session_upload_worker.py tests/test_session_upload_enqueue.py tests/test_session_upload_embedding_pool.py -q`

