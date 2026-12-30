# Agent Note: Tool-result image input for vision-capable models

Status: implemented

## Problem

沙箱预览可以通过虚拟显示生成截图，但 Agent 工具契约只有文本。即使模型支持视觉，
也无法观察生成的预览；反过来，纯文本模型可能被告知已有截图，却错误声称已经看过。

## Decision

`ToolResult` 增加可选的不可变 `ToolImage` 列表，保存字节、MIME 类型和展示名称。
工具 registry 在截断长文本或追加错误提示时都会保留这些图片值。

启用 sandbox 工具时，Artoo 注册通用的 `view_image`。它通过 sandbox-manager 的
工作区文件接口读取当前会话 `work` 目录中的 PNG、JPEG、GIF 或 WebP，嗅探格式、
限制 10 MiB，并返回一个 `ToolImage`。它不是文档校验器，而是 Pi 图片感知 `read`
工具在 Artoo sandbox 中的对应能力。

`LLMConfig.supports_image_input` 是默认关闭的显式布尔值，由模型配置 API 和管理
界面暴露，并通过幂等启动迁移增加数据库列。该值复制到 `AgentConfig` 和 provider
实例。

启用图片输入且工具返回图片时，Agent loop 先保留正常的文本 `role=tool` 消息，
随后增加一条 user 消息，其 content 包含说明文本和真实的 `image_url` data URL
内容块。图片块不直接放进 tool-role 消息，以避免不同 provider 对工具消息多模态
内容支持不一致。vLLM/OpenAI 兼容 provider 原样传递这些块；Ollama adapter 将它们
转换为消息的 `images` 数组。

关闭图片输入时，任何图片字节都不会进入模型请求。对应工具消息只追加明确的省略
提示，系统提示词也要求模型不得声称已经进行视觉检查；同时提示词会说明当前配置：
开启时要求模型生成预览后调用 `view_image`，关闭时要求使用程序化检查。

图片负载只存在于当前请求内存。SSE `tool_result`、持久化 `agent_steps` 与压缩
checkpoint 只保留名称/MIME/数量元数据或省略标记，绝不保存 base64 字节。checkpoint
加载时也会防御性剥离旧图片负载，避免数据库膨胀并保持持久化历史与 provider 无关。

该能力扩展了
[按用户隔离的 AIO 沙箱与产物交付](../architecture/2026-12-25-user-scoped-aio-sandbox.zh.md)
定义的执行面。

## Alternatives considered

**把图片直接放入 `role=tool` 消息。** 拒绝，因为 OpenAI 兼容 provider 对 tool 消息
是否接受 multipart content 并不一致；在工具结果后追加 user 图片消息可兼容当前
vLLM 与 Ollama 路径，并保持工具调用协议。

**向所有模型配置发送图片。** 拒绝，因为纯文本 provider 会拒绝多模态请求，或只能
把图片降级为容易误导的占位。能力必须显式配置，而不是按模型名子串猜测。

**把图片字节持久化到 SSE、agent steps 或 checkpoint。** 拒绝，因为 base64 会显著
放大持久化记录和 SSE 回放流量；模型只在处理当前工具结果时需要图片。

**增加专用渲染校验器。** 仍然拒绝：`view_image` 与格式无关，只负责传递真实图片
结果；具体领域的生成、渲染与断言仍由脚本和提示词负责。

## Consequences

运维者必须先把模型配置标记为支持图片，截图才会送入模型；漏标时退回程序化检查，
误标则可能让纯文本端点拒绝多模态请求。界面用显式复选框控制，不依赖模型名启发式。

当前传输支持内联 base64 data URL，每张图片限制 10 MiB；更大图片需要脚本先缩放。
图片负载不会保留到后续用户轮次，持久化历史只保存元数据和此前的文本观察。

## Testing

测试覆盖 `view_image` 的 MIME 检测与拒绝、registry 文本截断时保留图片、视觉启用时
以 `image_url` user content block 传递、非视觉配置的显式省略、vLLM 原样传递以及
Ollama `images` 数组转换。提示词测试覆盖启用与禁用两种能力声明。
