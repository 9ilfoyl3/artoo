## ReAct 循环

智能推理预设运行 Think → Act → Observe 循环：

1. **Think**：模型理解任务并决定下一步；Progressive RAG 要求先评估、再规划。
2. **Act**：模型通过 function calling 选择工具；适合并行的只读调用可以在有界并发下执行。
3. **Observe**：工具结果进入上下文，模型判断继续检索、执行、修正还是提交答案。

终止判断由模型与 harness 共同约束，不靠固定轮次或固定流水线。

## 工具面

核心工具包括：

- `search_knowledge`：统一检索入口，支持 `hybrid`、`semantic`、`keyword` 与 `summary`。
- `list_documents`、`list_knowledge_chunks`、`read_document`：发现材料并深读上下文。
- `grep_chunks`、`calculate`、`web_search`：精确匹配、计算与外部检索。
- `read_attachment`：确定性读取当前会话附件，不参与正式知识库排序竞争。
- `bash`、`present_files`：沙箱执行与产物发布，需要启用沙箱基础设施。
- MCP 工具：从已配置的远程 MCP Server 动态发现与注册。

## Skills

Skill 使用标准 `SKILL.md` 包，可包含引用文件、资源与脚本。运行时先读取名称和描述，
需要时再加载完整内容与资源。用户可以通过 `/skill:<slug>` 强制调用，自动选择仍受 Agent
预设的 `allowed_skills` 限制。

## 上下文工程

长任务由三层机制维持：

- Usage 追踪与 Token 校准。
- 超过阈值后的 LLM 摘要合并。
- 接近上限时的分组截断与压缩 checkpoint 恢复。

压缩 checkpoint 按会话和提示词指纹保存模型可见的消息前缀，避免长对话重复消耗上下文。

## 观测与降级

思考、工具调用、工具结果、引用、Token 使用与错误通过 SSE 推送。Agent 异常时可以降级到
hybrid 快路径或纯检索结果，降级状态随本次调用向上传递，不依赖共享实例标志。
