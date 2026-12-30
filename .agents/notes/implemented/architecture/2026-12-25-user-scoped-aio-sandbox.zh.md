# Agent Note: User-scoped AIO sandbox and artifact delivery

Status: implemented

## Problem

Artoo 已经可以检索证据并生成回答，但还不能执行文件工作、产出 Office 交付物，
也没有保存最终产物下载句柄。把模型生成的命令直接放在 API 进程内执行，会让
执行面与控制面耦合，并破坏现有的按用户会话隔离。

## Decision

Artoo 保留现有 FastAPI/ReAct 运行时，增加可选的用户级 AIO 执行面。
`sandbox-manager` 独占 Docker daemon，按 `(tenant_id, subject_id)` 创建一个
容器，只挂载该 owner 的工作区，并将每次执行路由到会话独立的
`work/uploads/outputs` 目录。空闲容器会被回收，但工作区保留在宿主机卷。
`bash` 以 `work` 为工作目录；最终交付物写入同级的 `../outputs`，向
`present_files` 传入 API 根目录相对的 `outputs/<name>`。`work/outputs`
不是交付目录：工具描述明确区分两者，缺失的发布路径会返回同时说明写入位置与
发布路径的错误。

Agent 只暴露一个工作区能力 `bash` 和一个交付能力 `present_files`。`bash`
通过现有 `tool_progress` SSE 生命周期流式上报 stdout/stderr，并持久化执行事件。
`present_files` 只接受当前会话的 `outputs` 目录，将字节写入 MinIO/S3，并创建
不可变的 `Artifact`/`ArtifactVersion` 记录。前端通过带鉴权的 API 请求下载，
并渲染产物卡片。

派生镜像 `artoo-aio` 在官方 AIO 镜像基础上增加固定版本 `python-docx`、Noto
CJK 字体覆盖，以及带 GTK 界面和 UNO 绑定的 LibreOffice
Writer/Calc/Draw/Impress，使模型脚本能在沙箱已有的虚拟显示中预览并检查生成的
交付物。Agent 请求会在第一轮模型调用前异步预热 owner 容器，`warm` 与 `exec`
共享 owner 级锁，因此首次 `bash` 通常面对的是已经启动的容器。

## 提示词与循环加固

系统提示词按有序、可独立替换的 section 组装（`preamble`、`rules`、`evidence`、
`execution`、可选工具引导、知识库、工具、技能、网页搜索、运行时与用户自定义），
采用 Pi 的分段布局。证据与沙箱指令按实际注册的工具生成：只有当前消息带附件时
才提示 `read_attachment`，只有 `bash` 或 `present_files` 可用时才出现沙箱引导。
新增的简短执行纪律要求模型只规划一次，不反复重审已经由工具确认的事实，并让
推理聚焦下一步行动而不是重复结论。提示词保持领域中性，不内置法律、文书或其他
专业工作流。当用户要求正式文档时，沙箱引导优先使用 `python-docx` 生成可编辑
DOCX，除非用户明确要求 TXT、Markdown、PDF 或其他格式；调用 `present_files`
之前必须在真实执行环境中验证结果。通用验证契约、完整输出落盘和进度合并规则见
[脚本优先的沙箱校验与有界输出证据](2026-12-29-script-first-sandbox-verification.zh.md)。
支持视觉的模型如何接收图片工具结果及其配置边界见
[视觉模型的图片工具结果输入](2026-12-29-tool-result-image-input.zh.md)。

当 provider 返回 `finish_reason=length` 时，被截断的工具调用绝不执行；每个调用
都会收到失败工具结果，让模型重新发起更小的调用。普通文本被截断时，如果还有
可用循环轮次，最多允许一次有界续写。仍然截断或没有产出时，引擎发出
`LLM_OUTPUT_LIMIT`，以 `finish_reason=length` 结束本轮，保留已有前缀并标记
degraded。该策略独立于模型配置：显式 `max_output_tokens` 仍然优先；未配置时
请求会使用一个有界的默认 `max_tokens`，让 provider 在预算耗尽时返回 `length`，
而不是无限输出 reasoning。

## Alternatives considered

**Kubernetes sandbox controller 加 gVisor。** 它能提供更强的隔离和调度能力，
但会在当前单机 Compose 部署之外增加集群控制面、运行时安装和运维成本。
`SandboxRuntime` seam 保留后续接入该方案的空间。

**把完整 AIO all-in-one 栈当作安全边界。** AIO 是产品镜像和工具载体，不是
强化隔离保证。首版把用户边界放在 owner 级容器和工作区挂载上，不把提示词当作
安全边界。

**暴露大量文件工具和 Office 工具。** 庞大的工具面会重复 AIO 镜像中已有的
shell、文件和 Office 能力。`bash` 保持模型接口很小，而技能和 Office 命令留在
沙箱中；`present_files` 保持显式，因为发布影响归属、存储和保留语义。

## Consequences

由于 `SANDBOX_ENABLED` 默认关闭，现有检索和聊天路径保持不变。启用 sandbox
会增加一个访问 Docker socket 的 `sandbox-manager` 进程、每个活跃 owner 一个
官方 AIO 容器、每个会话一个工作区，以及带鉴权的产物 API。容器丢失后可以从
持久化的 owner 映射和工作区恢复，最终产物在容器回收后仍可下载。

manager 不提供内核级隔离、多主机调度或完整交互终端。面向用户的服务端 Office
预览仍然延后；沙箱内已提供原生应用预览与 API 能力供 Agent 验证，交付仍走发布
与下载路径。

当 `SANDBOX_ENABLED=true` 时，沙箱工具作为基础设施能力注册，不受预设检索工具
白名单限制。开关为 false 时，两个工具都不会注册，提示词也不会宣称其可用；
运行时日志会记录实际开关值和工具列表，便于诊断。

## Testing

实现面通过 `sandbox-manager/tests` 以及后端的 sandbox/Ollama/Agent-loop 测试
验证。真实环境 E2E 使用官方 AIO 镜像、真实 Ollama 模型、真实
PostgreSQL/MinIO、真实 `sandbox-manager` 和真实前端：`bash` 在 AIO 容器中生成
DOCX，`present_files` 完成发布，下载 API 和浏览器下载得到相同的 SHA-256，前端
显示产物卡片。删除 AIO 容器后再次运行 `bash` 会重建容器，同时保留会话工作区。

三轮真实 Docker benchmark 的首次 `bash` 中位耗时为：官方 AIO 冷启动 1458 ms、
薄派生镜像未预热 528 ms、薄派生镜像预热后 203 ms。预热本身中位耗时 310 ms，
在 LLM 首轮推理期间后台完成。

提示词分段与 `length` 回归测试覆盖部分续写、截断工具拒绝、显式输出上限终止和
最后一轮预算。通过运行中的后端发起真实本地 chat 请求，确认开关开启时
`bash`、`present_files` 已注册，`bash` 在会话工作区执行，并由 `present_files`
成功发布文件。
