# Agent Note: Landing hero brand-first layout

Status: implemented

## Problem

落地页 hero 原先在同一个居中纵列里堆叠开源徽标、轮播标题、说明段落和主操作。叠加
全屏 Lightfall 背景后，首屏信息显得文字过密，Artoo 品牌本身反而没有足够的视觉重心。

## Decision

hero 背景已由
[Landing Heatwave background](2026-12-30-landing-heatwave-background.zh.md)
取代。下文中保留 Lightfall 的描述作为历史理由；以品牌字标为中心的 hero 布局仍然有效。

下文的底部 GitHub 操作与导航保持不变这一决策，已由
[Landing hero single primary action](2026-12-30-landing-hero-single-primary-action.zh.md)
取代。居中的字标与 `/login` 主操作仍然有效。

`frontend/src/pages/Landing.tsx` 将 hero 渲染为占满视口的纵向布局。动态 `Lightfall`
背景、其参数以及底部渐隐均保持不变。

hero 中央只保留一个大型 `Artoo` 字标，并作为页面的 `h1`。hero 移除开源徽标、说明
段落与轮播短语标题，因为下方的 `AgentDemo` 和能力区已经承载完整的产品说明。

主操作 `/login` 与 GitHub 仓库链接一起放在底部居中的胶囊按钮行中，并允许换行。
桌面与窄屏保持相同顺序，字标使用流式字号，让中央区域继续保持开阔。固定导航及其
GitHub star 数保持不变。

## Alternatives considered

**在字标下方保留轮播短语作为副标题。** 否决：这会在 hero 中央恢复第二层信息。
只保留品牌字标能为背景与主操作留出更清晰的角色分工。

**把主操作继续放在标题正下方。** 否决：将操作固定在底部可以还原参考图的构图，
在不改变路由的前提下把行动入口与视觉焦点分开。

**用单个发光圆球替换 Lightfall。** 否决：本次明确保留现有背景，只调整 hero 的信息
层级。

## Consequences

首屏以品牌为中心且更安静，产品能力仍在 hero 下方立即可见。hero 需要维护的文案更少，
也不再导入 `ShinyText` 或 `RotatingText`；这些共享组件本身仍可供其他场景使用。

导航目标、鉴权路由、GitHub 链接、star 数请求、背景效果以及 hero 下方各区均不变，
也不涉及存储、配置或后端契约。

## Testing

Vite 生产构建验证 TypeScript 与 Tailwind 改动。本地预览检查确认了居中的字标、底部
操作行以及窄屏换行效果。
