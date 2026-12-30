# Agent Note: Landing ReAct Agent demo and bento capabilities

Status: implemented

## Problem

landing 页面此前仍主要把 Artoo 描述为检索系统。聊天式演示掩盖了 Agent 真正的决策循环，
能力网格也没有覆盖当前的并行只读工具调用、会话上下文管理、Skills、MCP、沙箱执行、
持久化产物、多服务路由与私有化部署。

参考能力布局使用上方两张大卡、下方四张小卡。Artoo 匹配其中大多数主题，但尚未提供
跨会话长期记忆、子智能体委派或可恢复状态图。landing 文案必须展示真实运行时，而不能
照搬这些声明。

## Decision

`AgentDemo` 重构为在进入视口后播放一次的模拟 ReAct 运行。页面展示任务、规划、并行
只读调用、观察结果、沙箱执行、产物发布与带引用的最终回答。工具名与行为来自当前实现：
`todo_write`、`list_documents`、使用四路混合检索的 `search_knowledge`、
`read_skill`、`bash` 与 `present_files`。

演示在运行标题与输出面板中明确标注为模拟。序列在区块进入视口时启动，只播放一次而不再
循环；偏好减少动态效果时直接显示完成态。它不发起后端请求。

`AgentBento` 恢复 `MagicBento` 的渲染表面，采用错落的 4×4 mosaic，并混合不同卡片跨度：
一张 2×1 宽卡、一张 2×2 方卡、一张 1×3 竖卡、一张 1×1 紧凑卡、另一张 2×2 方卡和
一张 1×2 竖卡。六个主主题为：

1. 单任务内的上下文工程：会话历史、附件、Usage 追踪、LLM 摘要合并、分组截断与压缩
   checkpoint。该卡明确不宣称跨会话长期记忆。
2. 长任务执行：ReAct 规划与 Observe 决策、有界并行的只读工具，以及 Progressive RAG
   证据纪律。该卡明确不宣称子智能体或可恢复状态图。
3. 技能与工具：标准 Agent Skills、MCP Client/Server 与内置工具。
4. 持久化沙箱：按所有者隔离的工作区、文件系统访问、`bash`、Office/数据产物生成与
   `present_files` 产物发布。
5. 灵活路由：OpenAI 兼容 LLM 端点、Ollama，以及独立配置的 Embedding、Rerank、OCR
   与 ASR 服务。
6. 开源可控：MIT 协议、Docker 与内网离线部署、Web UI 和 Open API。

`MagicBento` 卡片增加可选的 `tags` 行来展示能力关键词。该区块不显示 accent 色眉标；
`AgentDemo` 也移除 accent 眉标，让内容直接从标题开始。

逐字滚动声明从手写 scroll 监听迁移到 Motion `useScroll` 与 `useTransform` 的事实，
记录在现有 scroll-reveal note 中。

## Alternatives considered

**保留此前的聊天与技能列表模拟。** 否决：它展示的是对话装饰，而不是 Agent 的规划、
工具选择、并行执行、观察与交付决策。

**原样呈现参考图的六项能力。** 否决：Artoo 没有跨会话长期记忆、子智能体派发或可恢复
状态图。上线文案保留五个匹配主题，并将前两项调整为已实现的上下文工程与并行工具执行。

**保留放射状 Agent 能力图。** 评审后否决：恢复后的错落 bento 能更好展示平台能力广度，
同时保留 Artoo 的 Agent-first 框架。

## Consequences

landing 现在用一次具体的 Agent 运行开场，而不是通用聊天示例。第四区块保留既有交互式
bento 表面，包括倾斜、磁吸、粒子、聚光灯、边框光效与点击反馈，但使用当前 Agent 能力
语言，并明确避免不受支持的长期记忆、子智能体与状态图声明。

模拟演示使用固定场景，不代表后端实时结果。滚动序列每次进入视口只播放一次，偏好减少
动态效果的用户会立即看到终态。路由、API 契约、存储与配置均不变。

## Testing

`npm run build` 验证 TypeScript 与生产构建，`git diff --check` 验证补丁。
`ScrollRevealText.test.tsx` 继续验证 Motion 迁移后的可访问文本与减少动态效果行为。

1440×900 与 390×844 的真实浏览器截图验证了完成态演示、移动端堆叠、恢复后的 bento
布局、文字对比度与无横向溢出。剩余的多卡片边框 lint 提示是恢复 bento 设计的明确要求。
GitHub star 请求在截图过程中返回环境侧 403，不影响 landing 布局。
