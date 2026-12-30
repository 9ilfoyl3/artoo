# Agent Note: Landing scroll-reveal statement

Status: implemented

## Problem

landing 页面此前从品牌 hero 直接进入 Agent 演示，缺少一个安静的全屏过渡屏。这个
过渡屏需要在进入详细产品区块前陈述 Artoo 的 evidence-first 定位，并通过滚动联动
提供视觉节奏。

参考行为要求句子在滚动期间保持居中，并让每个字符逐渐从暗色变为白色。该声明还必须
在用户偏好减少动态效果时保持可读，并且能在 landing 现有的横向裁切环境内工作。

## Decision

`ScrollRevealText` 在 hero 之后、`AgentDemo` 之前增加一个全屏声明屏，文案为：

> 让每一个复杂问题，都沿着可验证的证据，抵达值得信赖的答案。

组件使用 `200svh` 的相对定位外层和 `100svh` 的 sticky 内层视口。Motion 的
`useScroll` 从外层顶部到达视口顶部开始跟踪进度，直到外层底部到达视口底部。

文本通过 `Array.from` 拆成逐字符 span。每个字符都是 `motion.span`，由
`useTransform` 将它对应的 `scrollYProgress` 区间映射为透明度 `0.22` 到 `1`，在句子
固定于视口期间形成从左到右的连续过渡。
段落通过 `aria-label` 保留完整句子，装饰性的逐字符 span 对辅助技术隐藏。

声明使用平衡居中、`max-w-5xl` 行宽与流式 `clamp(2rem, 4.2vw, 4.25rem)` 字号，使桌面
端形成简短的两行文本块，并在窄屏上保持可读。

当 `prefers-reduced-motion: reduce` 生效时，进度固定为 1，句子直接完整显示为白色，
不执行滚动联动。组件挂载期间该偏好发生变化时也会即时响应。

landing 根节点从 `overflow-x-hidden` 改为 `overflow-x-clip`。`hidden` 会创建祖先滚动
容器并阻止 sticky 定位；`clip` 在保留横向裁切的同时不破坏 sticky 声明屏。

## Alternatives considered

**使用普通 `min-h-screen` 区块，在文本滚出时完成点亮。** 否决：句子会在完整过渡完成
前离开视口。sticky 视口能让声明在整个揭示过程中保持居中。

**只使用 CSS scroll-driven animations。** 否决：受浏览器支持与测试条件限制，逐字符
颜色映射的可预测性不如 Motion 的显式进度区间，而且减少动态效果还需要另一套回退。
Motion 已经是项目现有依赖。

**按整个词而不是字符做动画。** 否决：需求中的参考行为是字符级颜色过渡。逐字符 span
也能通过统一 `aria-label` 保持完整句子的可访问性。

## Consequences

landing 在 hero 与 AgentDemo 之间增加一个视觉上的全屏过渡屏，并增加一屏滚动距离。
声明在字符逐渐变白时保持居中，随后自然释放到下一区块。

组件不增加依赖、持久化、后端契约或配置。偏好减少动态效果的用户会立即看到完整声明，
辅助技术也会把句子作为单个段落读取。

声明屏的 sticky 行为依赖 landing 祖先不使用 `overflow: hidden`。根节点有意采用
`overflow-x-clip`。

## Testing

`ScrollRevealText.test.tsx` 验证可访问的完整句子、逐字符渲染、初始暗色透明度，以及
减少动态效果下的立即完整显示。

`npm run build` 验证 TypeScript 与生产构建，`git diff --check` 验证补丁。窄屏与桌面
宽度的本地预览确认 sticky 声明保持居中，在滚动进度中从全暗进入部分白色，再到完整
白色，并释放到 AgentDemo。
