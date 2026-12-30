# Agent Note: Landing Heatwave background

Status: implemented

## Problem

以品牌字标为中心的落地页 hero 仍在使用 Lightfall，而新的视觉方向切换为带中心环形
构图的 ReactBits Heatwave。参考 URL 在查询串中编码了演示参数，其中还包含只属于演示
配置的 preset 标记，因此落地页必须显式映射这些值，而不能改变组件的公开 props。参考
配置的中性灰白配色也需要适配 Artoo 的系统蓝色 accent。

## Decision

`frontend/src/components/reactbits/Heatwave.tsx` 与 `Heatwave.css` 将官方 ReactBits
Heatwave 的 WebGL2 shader 与运行时行为加入前端。实现保留画布尺寸上限、DPR 上限、
减少动态效果处理、不可见时暂停、指针热区、拖拽响应与点击波纹。

`frontend/src/pages/Landing.tsx` 在现有绝对定位背景层中用 Heatwave 替换 Lightfall。
hero 布局、字标、底部操作与底部渐隐均不变。颜色是唯一相对参考 URL 修改的值：
`['#172a45', '#2f71e3', '#8fb3ff']` 将环带映射到系统深色主题的 `--accent`、
`--primary` 与浅色图表蓝，而不是中性灰白。

其余参考值均显式传入：`source="center"`、`spread={4}`、`stretch={1.2}`、
`fill={0}`、`tilt={-6}`、`spacing={2.1}`、`heat={1.3}`、`haze={0.44}`、
`grain={0.27}`、`speed={0.4}` 与 `shimmer={1.3}`。`preset=rings` 是 ReactBits
演示/游乐场标记而不是 Heatwave prop；URL 已覆盖该预设中不同的值，其余值使用组件默认值。

## Alternatives considered

**保留 Lightfall，只修改颜色。** 否决：需求中的环形构图、运动、颗粒、热浪抖动与点击
波纹都来自 Heatwave 的 shader，无法通过替换色板得到。

**保留参考配置的中性灰白配色。** 否决：浅色环带会冲淡固定导航，也与产品使用的系统蓝色
体系缺少视觉联系。将色带映射到 `--accent`、`--primary` 与浅色图表蓝，
可以保留对比度并延续既有 accent。

**在本地组件上增加 `preset` prop。** 否决：官方 Heatwave 组件没有该 prop。preset
属于演示配置；落地页已经提供完整、显式的配置。

## Consequences

hero 背景采用需求指定的 ReactBits 构图与行为，同时保留品牌优先的布局。Heatwave 组件
增加本地 WebGL2 渲染器与可配置 props；不支持 WebGL2 的浏览器会保留页面背景，但不会
获得动态画布。

实现依赖上游 Heatwave shader，后续更新需要同时同步组件与 CSS。hero 路由、状态、存储、
后端契约与配置均不受影响。

## Testing

`npm run build` 验证 TypeScript 与生产构建，`git diff --check` 验证补丁。本地预览确认
中心发源的环带以 accent 色板渲染、位于 hero 内容后方，并保持字标、导航与底部操作清晰可读。
