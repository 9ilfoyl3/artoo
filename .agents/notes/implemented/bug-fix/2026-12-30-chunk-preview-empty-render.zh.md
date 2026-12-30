# Agent Note: Chunk preview renders empty inside dialog

Status: implemented

## Problem

知识库文档的切片预览弹窗显示了切片头部信息（字符数与子块数量），但正文区域
为空，而接口返回的父块内容是正确的。共享 UI 迁移到 beUI 之后，
`DialogContent` 会遍历 children 并重建每个有效元素，把
`React.Children.map` 返回的数组作为 `props.children` 传下去，导致原始文本
children 变成单元素数组。`Streamdown` 的 `static` 模式只接受字符串 children
（`typeof children !== "string"` 时渲染空 div），因此 `ChunkViewer` 传入的
高亮 Markdown 字符串即使数据存在也会被丢弃。

## Decision

`DialogContent` 现在会追踪某个子树是否真的需要注入
`DialogTitle`/`DialogDescription` 的 id。未发生变化的节点（包括原始文本
children 以及只包含它们的元素）按原引用返回，不再被包装成新数组或重建。
标题与描述的 id 注入及可读名称推导保持不变。

`frontend/src/components/ui/beui-migration.test.tsx` 中新增回归测试：打开一个
同时包含 `DialogTitle` 和同级探针组件的对话框，断言探针收到的仍然是字符串
children 而不是数组。

## Alternatives considered

**让 `ChunkViewer` 在 Streamdown 外部预渲染 Markdown，或适配它的 children
形态。** 拒绝，因为这只是在掩盖共享 `DialogContent` 的契约破坏；任何位于
beUI 对话框内、要求字符串 children 的组件（Markdown 渲染器、语法高亮、动画
包装等）仍会继续出问题。

**完全移除 `DialogContent` 的 children 装饰逻辑。** 拒绝，因为对话框适配层
依赖向 `DialogTitle`、`DialogDescription` 注入 id 来提供无障碍名称与描述；
只需要避免重建无关分支。

## Consequences

`ChunkViewer` 恢复正常渲染接口返回的父块内容，其他要求字符串 children 的组件
在 beUI 对话框内也不再被破坏。嵌套的标题/描述元素仍会获得生成的 id；不包含
它们的子树现在保持引用相等，也避免了不必要的子节点重渲染。接口与持久化结构
均无变化。

## Testing

`cd frontend && npx vitest run src/components/ui/beui-migration.test.tsx`
验证对话框契约，包括原始文本 children 的回归用例。
