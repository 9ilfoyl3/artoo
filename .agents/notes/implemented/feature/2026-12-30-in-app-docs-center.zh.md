# Agent Note: In-app documentation center

Status: implemented

## Problem

Artoo 文档此前分散在仓库 Markdown 文件中，产品站点没有公开入口。landing 导航无法让
用户直接了解当前运行时、检索模型、部署拓扑与能力边界，而必须离开产品站点。

可以使用 Docusaurus、VitePress、Mintlify、Fumadocs 或 Nextra 等专门文档框架，但本次
只需要一个聚焦的 docs 表面，并应复用现有 Vite/React SPA 的主题、路由和 beUI 组件，
而不是增加第二套应用与构建链路。

检查到的 `orca.dev/docs` 响应标识为 Next.js，没有暴露 Mintlify、Docusaurus、
VitePress、Fumadocs 或 Nextra 标识。beUI 是组件库，不是文档框架。

## Decision

公开 SPA 增加 `/docs` 与 `/docs/:slug` 路由，由 `Docs.tsx` 渲染。landing 导航增加
`Docs` 链接。无效 slug 会重定向到 `/docs`。

landing 导航被提取为共享 `SiteNav`。Landing 将其渲染为顶部绝对定位覆盖层，Docs 将其
渲染为顶部 sticky；二者共用相同的 `#070708` 背景、边框、品牌、Docs 入口与 GitHub
操作。在 Docs 页面中，Docs 入口的 active 状态只调整文字对比度，不添加背景或边框。

文档内容位于 `frontend/src/content/docs/` 下的可维护 Markdown 文件。
`frontend/src/content/docs/index.ts` 维护文档顺序、分组、摘要与阅读时间元数据。
Markdown 使用现有 Streamdown 渲染器与 CJK 插件，因此编辑指南不需要修改页面 JSX。

docs 壳层使用仓库现有 beUI 组件：

- 官方 beUI `AnimatedSidebar` 包提供可折叠桌面侧栏与图标轨。
- 在移动端，同一个 `AnimatedSidebar` 切换为带焦点管理的抽屉，并由
  `AnimatedSidebarTrigger` 打开。
- 侧栏面板透明且无边框、无阴影；只有当前项使用共享的动效 active 胶囊。
- `Button` 驱动右侧 “On this page” 目录。
- `Card` 与 `ButtonLink` 构建概览入口卡和上一篇/下一篇导航。

初始注册表包含五篇指南：概览、快速开始、ReAct Agent、检索与证据、部署与安全。概览
明确保留当前能力边界：不宣称跨会话长期记忆、子智能体委派或可恢复状态图。

官方侧栏源码面向 React 19 类型，而当前仓库使用 React 18。本地副本只调整两处类型
边界：`triggerRef` 使用可变 ref，关闭的移动抽屉通过兼容类型传入运行时 `inert` 属性。

## Alternatives considered

**现在采用 Docusaurus、VitePress、Fumadocs 或 Nextra。** 本次否决：五篇短指南不足以
证明需要另一套路由、构建与主题层。现有 SPA 已具备 Markdown 渲染、主题 token、图标、
动效与所需 UI 基础组件。

**只提供仓库 Markdown 的外部链接。** 否决：这会使用户离开产品站点，并失去结构化导航、
响应式侧栏和中文排版。

**手写静态侧栏而不是使用 beUI。** 否决：项目共享 UI 已迁移到 beUI。复用 Card、动效
按钮与 Tabs 可以让键盘行为、触控尺寸和主题处理与 Artoo 其他部分保持一致。

## Consequences

文档内容在前端源码树中以 Markdown 维护，并随 Web bundle 发布。内容变更需要正常的前端
构建与部署。目前没有独立文档搜索索引、版本切换或本地化流水线。

docs 页面公开、具备响应式布局，并有意图地固定为与 landing 相同的 `#070708` 深色画布。
桌面端显示可折叠、无容器表面的 beUI AnimatedSidebar 与右侧目录；移动端使用该组件的
深色焦点管理抽屉。侧栏也可以通过拖柄或组件内置键盘快捷键切换。
Docs 内容容器居中并限制最大宽度为 `1440px`，左右使用相同的响应式水平内边距，使侧栏
不会贴住视口边缘，也不会产生不对称的左侧边距。

文档链接、部署路由、landing 导航与 docs 注册表现在只有一个维护位置。后端 API、存储、
模型或部署配置均不变。

## Testing

`npm run build` 验证 Markdown 导入、TypeScript 与生产 bundle。本地浏览器检查验证共享
深色导航、Docs active 按钮、无底色桌面侧栏的展开与折叠态、右侧目录、概览卡片、移动
抽屉开关行为，以及 `/docs` → `/docs/agent` 路由。`ScrollRevealText.test.tsx` 在共享
前端构建后继续通过。
