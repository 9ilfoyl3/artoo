# Agent Note: Landing accent tokens and scroll-away navigation

Status: implemented

## Problem

系统 accent 已切换为蓝色主题 token 后，若干仅用于 landing 的表面仍保留旧绿色字面量。
`Landing`、`AgentDemo`、`GradientText`、`StarBorder` 与 `MagicBento` 因此同时出现绿色
高亮和系统蓝色色板。`MagicBento` 还要求以逗号分隔的 RGB 通道字符串，无法直接使用 CSS
主题变量。

landing 导航此前固定于视口，hero 滚走之后仍会覆盖后续所有区块。

## Decision

landing 导航改为绝对定位在 landing 根节点顶部，而不是固定于视口。它在静止时仍覆盖
hero，但会随页面自然滚走。

Landing 与 `AgentDemo` 的高亮统一使用现有语义主题 class：`text-primary`、
`bg-primary`、`border-primary`、`text-primary-foreground` 及其透明度变体。
AgentDemo 用户气泡使用 primary 背景与前景组合。

`GradientText` 接收 `var(--primary)`、`var(--chart-2)`、`var(--chart-3)` 与
`var(--primary)` 作为流动渐变，默认色表也使用相同变量。`StarBorder` 的边框渐变接收
`var(--primary)`。

`MagicBento` 现在把 `glowColor` 当作 CSS 颜色，而不是 RGB 通道三元组。其默认值为
`var(--primary)`，透明度变体由
`color-mix(in srgb, <color> <alpha>, transparent)` 组合。landing 显式传入
`var(--primary)`，用于粒子、聚光灯、边框光效、悬停阴影、点击波纹与粒子光晕。

CSS 主题仍是唯一事实来源。浅色与深色模式各自选择蓝色 `--primary`、`--chart-*` 与
accent 值，landing 不再维护重复色值。

## Alternatives considered

**在每个 landing 组件中硬编码当前蓝色 hex 值。** 否决：浅色与深色主题定义不同的蓝色。
CSS 变量能在线条或主题变化时自动同步 landing。

**保留 MagicBento 的 RGB 通道 prop 并在 JavaScript 中解析变量。** 否决：这会重复实现
主题解析，并在主题 class 变化时要求额外更新。直接接收 CSS 颜色并通过 `color-mix`
组合透明度，可以把解析留在浏览器 CSS 引擎中。

**保持导航固定，但滚动后隐藏。** 否决：需求是回到普通页面流，而不是再增加一层由滚动
驱动的可见性状态。绝对定位可以保留首屏 hero 覆盖效果，同时减少运行时行为。

## Consequences

landing 的渲染品牌高亮全部跟随蓝色主题 accent，包括 AgentDemo、能力卡片交互、共建
渐变与 GitHub 贡献按钮边框。更新主题 token 即可更新这些表面，无需修改 landing 页面。

`MagicBento.glowColor` 发生语义变更：调用方必须传入 CSS 颜色，而不是逗号分隔的 RGB
通道。`Landing` 是当前唯一调用方，其默认值现在使用 `var(--primary)`。

滚过 hero 后导航不再可用。Heatwave 色板、hero 布局、路由、star 数请求、状态、存储、
后端契约与配置均不变。

## Testing

`npm run build` 验证 TypeScript 与 CSS 生成，`git diff --check` 验证补丁。本地预览确认
导航会滚走、共建渐变与 AgentDemo 使用主题蓝色，并确认 MagicBento 的聚光灯与边框光效
通过 `color-mix` 正确解析 `var(--primary)`。
