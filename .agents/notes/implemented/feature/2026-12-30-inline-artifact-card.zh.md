# Agent Note: Inline artifact card placement and generic publish failure copy

Status: implemented

## Problem

已发布产物此前渲染在助手消息所有正文分组之后，因此宣布文件已交付的卡片可能与回答
正文分离，并排在复制/重试操作行之后。发布失败时还会在对话中直接展示后端原始错误
（例如路径校验信息），暴露内部工具细节，而不是给用户可操作的恢复提示。

## Decision

助手消息中最后一个文本分组通过 `contentFooter` 槽位把 `ArtifactCard` 传给
`AssistantResponse`。该槽位渲染在回答正文之后、操作行之前。没有文本分组的消息保留
原有的消息末尾兜底卡片。

`ArtifactCard` 不再渲染单条目错误或模型原始错误。发布状态为失败时，只渲染一条通用
本地化提示（`文件发布失败，请重新生成或稍后重试。`），保留重试引导，并继续隐藏下载
操作。产物 API、SSE 事件和持久化数据均不变。

## Alternatives considered

**继续把卡片渲染在操作行之后。** 否决：卡片属于产出文件的回答，应位于复制/重试/反馈
控件之前。

**继续展示 `present_files` 的原始错误。** 否决：路径与校验细节属于内部工具输出；
用户需要的是恢复动作而非实现细节。原始工具结果仍可供模型与服务端日志排查。

## Consequences

产物卡片作为回答的一部分呈现，同时保留现有卡片组件与数据契约。展示的失败原因有意
更概括，因此排查依赖服务端日志与工具结果。

## Testing

`frontend/src/components/chat/MessageBubble.test.tsx` 验证卡片位于回答正文内且在复制
操作之前，并验证发布失败时展示通用提示而非后端原始错误。
