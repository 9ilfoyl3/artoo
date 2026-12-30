# Agent Note: Landing hero single primary action

Status: implemented

## Problem

落地页 hero 在两个位置暴露了 GitHub：固定导航中使用带发光效果的 `StarBorder`，底部
操作行又把它与 `/login` 按钮并排放置。重复入口削弱了主操作，动态边框也让 GitHub 与
其他半透明胶囊控件看起来不一致。居中的衬线字标还使用中等字重，在全屏 Heatwave 前
无法给品牌足够的视觉分量。

## Decision

下文的固定导航定位已由
[Landing accent tokens and scroll-away navigation](2026-12-30-landing-accent-tokens-and-navigation.zh.md)
取代。单一主操作与 GitHub 胶囊按钮样式仍然有效。

居中的 `Artoo` `h1` 改用 `font-bold`，同时保留流式字号、紧凑字距、白色填充与阴影。

hero 底部操作行只保留 `/login` 主操作，移除并排的 GitHub 链接。

固定导航中的 GitHub 链接改为普通 anchor，采用刚移除的底部 GitHub 按钮所用无发光
半透明胶囊样式：全圆角边框、白色 20% 边框、白色 8% 填充、背景模糊、白色文字与白色
15% 悬停填充。它保留紧凑的 `h-10` 与 `px-4` 导航尺寸、GitHub 图标、
`Star on GitHub` 标签以及可选的 star 数徽章。

## Alternatives considered

**在导航与底部操作行同时保留 GitHub。** 否决：两个链接目标相同；导航中保留一个常驻
入口已经足够，也让 hero 聚焦于 `/login`。

**保留 `StarBorder` 但只关闭动画。** 否决：该组件没有无发光变体，专门为单个导航链接
增加一种模式会维护第二套样式路径。普通 anchor 可以直接匹配现有半透明胶囊表面。

**衬线字标继续使用 semibold。** 否决：居中的 Georgia 字标看起来仍接近常规字重；
bold 能在不改变字体家族的前提下提供需求中的品牌强调。

## Consequences

hero 现在只有一个视觉主操作和一个常驻 GitHub 入口。导航不再围绕 GitHub 持续播放发光
动画，减少动态效果，并让导航处理与产品的半透明控件保持一致。

`/login` 路由、GitHub 目标、star 数请求、字标字号、Heatwave 背景与 hero 下方各区均
不变，也不涉及状态、存储、后端契约或配置变更。

## Testing

`npm run build` 验证 TypeScript 与 Tailwind 改动，`git diff --check` 验证补丁。本地
预览确认桌面与窄屏下的粗体字标、单一底部主操作以及无发光的导航 GitHub 按钮。
