# Agent Note: beUI component library

Status: implemented

## Problem

前端共享基础组件此前由基于 Radix UI、Sonner 和自定义 CSS 的 shadcn 风格封装
组成。落地页和对话页已经有定制动效，但常规业务页面主要使用静态控件，导致
项目里存在两套组件约定，并且按压、弹窗、选择器、菜单、开关、Tooltip 和
Toast 的交互逻辑重复维护。

## Decision

采用 beUI 作为共享交互组件来源，同时保留
`frontend/src/components/ui` 下已有的导入入口：

- beUI 不提供 npm 运行时包，因此通过 shadcn registry
  （`frontend/components.json` 中的 `@beui`）按源码方式安装。安装后的源码
  位于 `frontend/src/components/motion`，配套的 motion、sound、i18n、焦点、
  层级和滚动锁定工具位于 `frontend/src/lib`。
- `components/ui` 作为 beUI 的适配层，保留页面已经使用的仓库契约：
  `Button`、`Input`、`PasswordInput`、`Select`、`Switch`、`Slider`、
  `Tooltip`、`Badge`、`Card`、`Spinner`、`Toaster`、`DropdownMenu` 和
  `ContextMenu`。新代码也可以直接导入 beUI 源码。
- `Tabs`、`TabsList`、`TabsTrigger` 和 `TabsContent` 也纳入共享适配层。
  知识库关系筛选、检索模式、智能体运行模式以及网格/列表视图切换等现有分段
  控件，统一改用带弹簧选中指示器的 beUI Tabs。
- 适配层在 beUI API 与现有页面契约不同的地方保持一致：`Input` 和
  `PasswordInput` 仍发出 DOM `ChangeEvent`；口令显隐切换不丢值；`Button`
  保留原生表单提交语义；`Select` 继续使用字符串值的 `onValueChange`；
  `Slider` 继续使用数组值的 `onValueChange`；`TooltipProvider` 接受旧的
  延迟属性别名。
- `ContextMenuTrigger` 对直接 DOM 子元素保留 beUI 原生 clone 路径，对自定义
  组件子树（例如文档网格中的文件夹和文件卡片）使用事件代理容器，确保迁移后
  右键、长按和键盘上下文菜单仍可正常工作。
- Dialog 使用 beUI `CenterMorphModal` 的 portal、焦点陷阱、Escape 处理、
  滚动锁定和退场动效；适配层从现有 `DialogTitle` 与 `DialogDescription`
  子节点派生出可访问标题和描述。`Toaster` 委托给 beUI 动画 Toast 栈，页面
  直接使用其 `toast` API。
- `DialogContent` 把默认宽度设为 `max-w-lg`（512px），不再沿用 beUI 模态框
  的 26rem（416px）基线，未显式传宽度的新建/编辑表单不再显得局促。显式传入
  `max-w-*` 的调用点（如 `max-w-2xl`、`max-w-5xl`、`max-w-3xl`）仍以调用方
  为准，因为调用方 `className` 合并在默认值之后。
- 设置和配置页面中的原生表单复选框迁移到 beUI `Checkbox`；配置页面中的
  内联成功、警告和错误提示迁移到 beUI `Alert`。
- 对话页直接使用 beUI 的 agent 组件：`PromptInput` 作为输入框，
  `AgentProgress` 作为助手消息顶部的流式状态，`AgentActivity` 按时间顺序
  渲染推理与工具 Trace，`StreamingResponse` 包裹 `Streamdown` 渲染回答正文。
  助手回答封装补充了真实外链、正文内 `[n]` 引用标记和带相关度的来源列表，
  并在消息尚未落库时隐藏内置反馈按钮。
- 发送时创建的乐观助手消息就带上空的 `segments` 数组，使分段渲染路径（以及
  `AgentProgress`）在用户按下发送的瞬间就挂载，不等首个 SSE 事件到达。
  进度行在整个执行期间（思考与工具调用阶段）都固定在助手消息的最顶部，
  而不是追加在流式内容末尾；本轮结束后消失。
- `AgentActivity` 的 Trace 行按 Artoo 的对话密度做了适配：推理行不显示图标
  和 `Reasoning` 标签，只保留单行摘要和展开箭头；工具行显示扳手图标、中文
  动作标签和弱化的目标摘要。Trace 项支持可选的 `children` 与 `defaultOpen`，
  可以在行内展开推理全文和工具参数、文件、结果。
- `AgentActivity` 在运行结束后使用真正的高度动画（`AgentDisclosure push`），
  包括此前按 `maxHeight` 裁切、收起后仍保留旧高度的长 Trace。头部、行高与
  行内边距同步收紧，后续正文会被平滑推动或拉回，而不是瞬移。
- 执行完成后 Trace 自动收起（对话页传入 `collapseOnComplete`），可手动再次
  展开。去掉外层 `py-3` 并与父级 `space-y-2` 对齐后，Activity 区块与正文
  之间的间距缩小到 8px。
- 运行中（`working`）的 `AgentActivity` 不再强制展开（`expanded =
  working || currentOpen` 已移除）：工作中挂载时默认展开，工作态标题改为
  真正的切换按钮（实时状态放在 `role="status"` 的内层 span 中），用户收起后
  流式更新不会把它重新打开。工作态视口高度改为实测的
  `min(contentHeight, maxHeight)`，不再固定为 `maxHeight`——原先强制 320px
  会在短的活动块下方留下大块空白，并影响与输入框之间的间距。贴底改由原生
  `scrollTop` 完成（手动滚动或展开任意 Trace 行时暂停）：展开行通过
  `onExpandedChange` 通知活动组件，暂停自动跟随并让达到上限的视口可滚动，
  行头不会被推出视野；收起行后恢复贴底。
- 滚动条在 `frontend/src/index.css` 中统一定义为细窄、透明轨道的悬浮式滑块
  （webkit 6px 滑块、Firefox thin 宽度、muted-foreground 配色）。承载布局的
  滚动容器（应用外壳、对话消息列表、文档列表、弹窗和下拉面板）使用
  `scroll-stable` 工具类（`scrollbar-gutter: stable`），内容溢出前就预留
  滚动条槽位，滚动条出现或消失时元素不会横向位移。
- 展开工具 Trace 后显示「调用参数」与「输出」两块（输出沿用参数相同的等宽
  边框代码块样式）。后端在 `tool_result` SSE 事件中下发工具结果文本
  （`output`，失败时回退错误信息），并随 `agent_steps` 落库，使历史回放也能
  看到同样的输出。Trace 详情不再渲染文档计数进度条；非文档类进度（如沙箱
  `bash`）的摘要里不再出现 `0/0 个文档`，而是显示命令摘要。
- 工具 Trace 行把工具名、单行摘要（命令、参数摘要或文件数）和耗时并到同一
  行，只有末尾留展开箭头；展开后仅渲染「调用参数」和「输出」两块（推理行
  仍是推理全文）。已结束的工具通过工具名映射使用过去式中文名（如
  「已阅读文档清单」「已召回知识」「已运行命令」「已读取附件」），运行中
  仍使用进行时标签，未知工具保留原始工具名。
- 完成态 Trace 摘要在计数为 0 时省略对应文本：只有推理时仅显示 `1 条消息`
  （不出现 `0 次工具调用`），只有工具调用时仅显示 `1 次工具调用`，两者都
  非零时才用 `traceSummary` 拼接。
- 对话输入框提高默认高度（居中态 `minRows` 3，底部态 2），附件区域与输入框
  之间增加间距（`mb-2.5`、`gap-2`）；知识库、智能体、模型三个选择器统一使用
  同一套下拉触发器样式。知识库与智能体选择器留在左侧工具栏，上下文占用圆环
  与模型选择器放到右侧、发送按钮之前（ring 在模型左边），`PromptInput` 新增
  `trailingAction` 槽位承接圆环。输入框正文及高度测量镜像层使用
  `text-base leading-7`（16px，比原先 14px 大一档）。
- 旧的 `thoughts`、`toolCalls`、`agentSteps` 数据统一转换为同一份
  `AgentActivity` Trace，不再渲染已删除的 `ThinkingPanel`、`ToolCallsBlock`、
  `AgentStepsBlock` 或 `LegacyStepRow` SSE 卡片；回放历史会话时同样如此。
- 带 `segments` 的助手消息按 SSE 到达顺序渲染：连续的 reasoning/tool_call
  合并为一个 `AgentActivity` 块，每个 `text` 在它实际到达的位置单独渲染为
  `AssistantResponse`，retry/error 提示保留其在流中的位置，最终形成
  「正文 → 活动 → 正文 → 活动 → 正文」的交错结构，而不是把全部活动堆到回答
  顶部。来源列表、反馈按钮和重试操作挂在最后一个正文块上；只有最后一个活动
  块反映实时的 `working` 状态，`AgentProgress` 固定在流的末尾。
- 纯空白的 `text` 段（模型常在工具调用之间输出 `"\n\n"`）在分组前直接丢弃，
  既不渲染空正文块，也不会把同一段活动拆成两个连续的 `AgentActivity` 块；
  只有非空白正文才会结束当前的活动组。
- 发布产物的工具调用（`present_files`，或带
  `structuredContent.kind === "artifact_published"` 的 `tool_call`）会从
  `AgentActivity` 中提出来，且不打断连续的活动段。在**每条助手消息内部**，
  这类 segments 会被统一收集并由 `artifactCardModelFromSegments` 合并成一张
  `ArtifactCard`，渲染在该条消息的末尾（交错的活动/正文组之后），不会挪到
  其他消息或整个会话末尾。卡片把每个产物显示为一行，带逐行状态/错误
  （`running` 用 `paths` 里的文件名占位 + spinner，`failed` 显示错误且无
  下载，`complete` 有基于 `artifactApi.download` 的下载按钮）、文件类型
  彩色文件类型图标（32px，无背景底块）、文件名与扩展名/大小。`PresentFilesTool` 在发布多个文件时返回
  `data.artifacts` 数组，单个文件保持旧单对象形状；前端兼容两者，因此一次
  调用可产出同一卡片里的多行。`ArtifactResultCard` 继续复用该卡片。
- 消息列与输入框左右边界完全一致：`MessageScroller` 视口使用
  `px-4 pb-44`（覆盖 rail 自动加的 `pl-10` 缩进），日志包裹层为
  `max-w-[56rem] mx-auto py-6` 且自身不再加 `px-4`，消息块 /
  `AssistantResponse` / `ChatMessagesSkeleton` 去掉额外的横向内边距
  （骨架屏也去掉 `max-w-3xl`）。在 1440px 实测消息列与输入框均为
  `416..1312`（896px），用户气泡右缘对齐同一边界；左侧 rail 现在位于居中
  列之外，不再偏移消息列。
- 对话详情页在消息区上方有 48px 无边框顶栏，左侧只放当前会话标题。
  唯一的 lucide `Warehouse` 图标按钮（无边框无文字，无障碍名称/title 为「会话
  产物」，`aria-expanded`）绝对定位在对话根容器右上角（`right-3 top-2
  z-30`）：侧栏收起时在会话顶栏右侧，展开后落在右侧面板右上角，屏幕坐标
  不变。`SessionArtifactsPanel` 保持主区域的 `bg-background` 并保留
  `border-l border-border` 分割线（只有固定开合按钮在面板展开时使用侧栏
  激活态 token `bg-sidebar-primary` + `text-sidebar-primary-foreground`），
  过渡与左侧边栏一致：宽度在 0 与
  当前宽度之间动画（`duration-200 ease-in-out`）+ 固定宽度内层淡入淡出，
  消息与输入框在动画期间平滑重排。面板头部只有「产物」标题，下方是安静的
  扁平文件列表
  （文件类型图标 + 单行文件名，不显示大小/元信息、无行卡片边框，点击整行
  通过 `saveArtifactFile` 下载；状态收敛为低对比的 `加载中…` / `暂无产物`
  / 错误+重试，关闭时 inert）。`MarqueeText` 默认用省略号截断溢出文本，
  悬浮时让单份文本滚动到末尾、停顿，再滚回开头（Codex 风格往返滚动，
  `artifact-name-marquee`，reduced motion 下停用）；同一组件也用于侧边栏
  历史对话标题。
  `ArtifactService.list_for_session` 返回最新版本的 `version`、`size`、
  `mime_type` 与 `id/session_id/name/kind`，面板用 `version` 下载（元数据
  留给后续界面使用）。
- 文件类型图标统一在 `frontend/src/lib/fileTypeIcon.tsx`
  （`getFileTypeVisual` + `FileTypeIcon`），基于新增的 `react-icons` 依赖
  （Phosphor 集 `react-icons/pi`）：Word、Excel、PowerPoint 分别使用
  `PiMicrosoftWordLogoFill`、`PiMicrosoftExcelLogoFill`、
  `PiMicrosoftPowerpointLogoFill`；PDF、图片、压缩包、CSV、代码、音频、
  视频与通用文件使用对应的 `PiFile*Fill`。映射先看文件名扩展名再看 MIME，
  每个类型带浅/深色品牌色 class（Word `#2b579a`、Excel `#217346`、
  PowerPoint `#c43e1c`、PDF `#dc2626` 等）。该组件统一用于产物卡片
  （彩色图标放大到 `size-8` 且取消背景底块）、会话产物列表、文档卡片、
  会话文件 chip、消息附件 chip 和预览面板头部。
- 左侧导航栏、会话产物侧栏和右侧文档预览面板共用
  `useResizableSidebar` + `SidebarResizeHandle`：拖拽分割线实时改变宽度
  （指针按下期间禁用宽度过渡，松开后恢复），按各自上限夹紧（左 420px、
  产物 480px、预览 860px），拖到阈值以下立即折叠（左 160px → 48px 图标
  栏，产物 160px、预览 260px → 关闭）。拖拽折叠会把宽度恢复到本次手势
  开始前的值，重新打开时保持舒适宽度；宽度在组件状态中跨开合保留。6px
  命中区位于侧栏边缘内侧（`overflow-hidden` 面板内仍可拖拽）；分割线
  保留，hover/focus/drag 时显示 2px 主色高亮线。手柄是可聚焦的
  `role="separator"`，带 `aria-valuenow/min/max` 与 Arrow/Shift+Arrow
  键盘步进（16/48px）。左侧栏收缩为 48px 图标栏后，分割线保留为
  `role="button"` 手柄，点击或 Enter/Space 可重新展开。右侧面板收起时移除
  `border-l`（仅展开时保留边框），折叠后宽度精确为 0。
- 对话路由的 Layout 外层不再使用 `scroll-stable` 与 `overflow-y-auto`（改为
  `overflow-y-hidden`）：Chat 自带 `MessageScroller`，外层预留的
  `scrollbar-gutter: stable` 槽位会在右侧面板都收起时留下约 11px 空白条。
  非对话页面继续使用 `scroll-stable overflow-y-auto p-6`。
- beUI 源码中依赖 React 19 `inert` 语义的位置增加了 React 18 兼容补丁
  （`presence-gate`、`agent-disclosure`、`menu-panel`、`center-morph-modal`、
  `tooltip/positioner` 和 `select`），`PromptInput` 的添加按钮也把 ref 转发
  给被包裹的按钮，避免 Tooltip 和下拉菜单触发器产生 ref 警告。
- `Input` 暴露 beUI 的 `leftIcon` 和 `rightIcon` 槽位，不再依赖页面里绝对
  定位的图标。带图标的 Badge 通过 beUI 的 `icon` prop 传入图标，保证图标与
  文本保持同一水平行。
- beUI 的扩展 token、缓动曲线、glass 工具类和按压工具类添加到
  `frontend/src/index.css`。Artoo 的语义配色和既有主题变量仍是权威来源，
  beUI 新增 token 只用于已安装源码组件使用的可选能力。
- 在 `frontend/src/index.css` 生效的 `@theme inline` 中声明单一圆角刻度：
  `xs` 4px、`sm` 6px、`md` 10px、`lg` 12px、`xl` 16px、`2xl` 20px、
  `3xl` 24px，以及 `full`。这些 token 直接写明确数值，不再基于
  `--radius` 推导，因此不会再把 Tailwind 默认值与项目 1rem 基准混在一起。
  首版刻度视觉上偏圆润，随后整体下调一档：表面容器统一用 `2xl`（20px —
  beUI Card、弹窗、下拉/右键菜单面板、Select 面板、页面卡片、浮层、骨架屏），
  嵌套项与提示条用 `lg`（12px），使面板内边距与圆角同心（20px 面板 − 8px
  内边距 = 12px 项）；行内徽标用 `md`/`xs`；交互控件（beUI Button、`Input`、
  Tabs 胶囊、侧栏历史会话项、输入框 chip、发送/添加按钮）由 `rounded-full`
  改为 `xl`（16px），不再呈现完整胶囊形。原先的硬编码圆角（tooltip 13px、
  toast/落地页 20/22px、MagicBento 20px、Select 面板 16px）均改为刻度 token。
- `MenuPanel` 不再带 `scroll-stable`（`scrollbar-gutter: stable`）：预留的
  滚动槽会出现在面板内容右侧，单行菜单旁看起来像多出一块空白。面板保留
  `[scrollbar-gutter:auto]`，使菜单项实测宽度与面板内宽一致。
- `frontend/src/index.css` 生效的浅色/深色配色改为中性的 "Default Light /
  Default Dark" 方案：浅色背景 `#FFFFFF`、前景 `#0A0A0C`、强调色 `#2F75C3`；
  深色背景 `#070708`、前景 `#FFFFFF`、强调色 `#2F71E3`。次级 token 基于该方案
  与参考应用采集到的灰色派生：`#FFFFFF` 画布上的侧栏 `#FAFAFA`、选中导航
  `#EAEAEA`、弱化表面 `#F4F4F5`、搜索/次级控件 `#E7E7E9`/`#E3E3E5`、浅色
  文字 `#0A0A0C`、弱化文字 `#6E6E76`；深色侧为 `#101012` 卡片、`#232327`
  边框、`#9A9AA3` 弱化文字。表面对比度保持 WCAG AA（`#2F75C3` 上白字
  4.72:1，弱化文字在白色上 5.05:1、在侧栏上 4.84:1）。阴影压平以匹配参考
  应用（1–4px 轻度层级，取代 8–20px 模糊）。对话列与输入框统一为
  `56rem`（896px）容器；用户气泡改用 `bg-accent`（浅色 `#EAF2FC` / 深色
  `#172A45`）配深/浅文字，不再使用高饱和主色填充；侧栏导航 13px、图标更轻，
  `历史对话` 分组标题也更克制。
- 新对话空状态不再渲染推荐问题列表（已删除 `SuggestedQuestions` 组件），
  只保留居中标题与输入框，与参考布局一致。
- 新对话标题改为按时间变化的问候语（`上午好 / 下午好 / 晚上好，我们今天要
  处理什么？`，以 12:00、18:00 为界），不再显示 Artoo 产品标题；模型选择器
  chip 去掉前置 `Cpu` 图标（保留下拉箭头）。
- 侧栏细节：常驻按钮（新对话与导航项）在激活/非激活态都保持 `py-2`
  （36px），切换页面时不会发生纵向跳动；展开侧栏宽度为 288px
  （`w-72`），文本整体大一档（导航与历史对话 `text-sm`、
  `历史对话` 分组标题 `text-xs`）。收起后的窄栏仍为 48px。历史列表改用
  `px-3`（原 `px-2`），与导航行的 12px 背景左边界一致，历史文字/分组标题
  与导航图标同为 24px 起始。
- 对话页不再维护自己的滚动引擎：移除 `ChatAnchorRail` 以及手写的
  `stickToBottomRef` / `programmaticScrollRef` / `activeAnchorIndex` /
  `messageRefs` 逻辑，改用 beUI `MessageScroller` 包裹消息列表。滚动视口
  的流式贴底（`followThreshold` 内保持跟随、滚轮/触摸/键盘立即释放、回到
  底部恢复）与 `navigation="rail"` 的 `PreviewRail` 都交给组件；rail 的
  刻度由带 `data-slot="message"` 与 `data-from="user" | "assistant"` 的
  消息行生成，内置「回到底部」按钮通过 `bottom-32` 让位给浮动输入框。
  对话页传入 `smooth={false}`：流式 markdown/代码高亮会在每帧后收缩高度，
  非动画贴底才不会停在半路。切换会话/发起新一轮时通过重挂载消息容器让
  `MessageScroller` 重新钉到底部。源码带有本仓库的 React 18 / ES2020
  兼容修补（去掉不必要的 `inert`、用下标访问替代 `.at()`、放宽
  `viewportRef` 类型以接受 `RefObject`、在 `popLayout` 会读取子元素 `ref`
  的 React 18 场景把 `AnimatePresence` 改为 `mode="wait"`）。rail 模式下
  视口的 `pr-10` 占位在开启 rail 时即保留（而非仅在刻度溢出时），rail 外层
  用 `overflow-x-clip` 替代 `overflow-hidden`，避免获得焦点的刻度让外层横向
  滚动、把消息列整体左移。rail 保持在滚动根容器内的默认 `right-1` 定位：
  之前用 `railClassName="-right-2"` 会让刻度超出根容器 8px、被裁剪掉一半、
  几乎不可见。输入框的三个选择器（知识库、智能体、模型）统一同一触发器
  （`text-sm` 14px 与输入正文一致、`size-4` 箭头），模型名称不再比相邻控件
  显得更小。`MessageScroller` 新增可选 prop `navigationTargets="user"`
  （默认 `"all"`）：只有带 `data-from="user"` 的行成为 rail 刻度，且每个
  刻度无障碍标签里的「第 N 条用户消息」序号按刻度数计，而不是全部消息行。
  对话页开启该选项，使 rail 每轮用户提问对应一个刻度，与旧 `ChatAnchorRail`
  行为一致；user 行的预览卡仍以紧随其后的 assistant 文本作为描述，主体
  文本取自该行的 `data-slot="message-bubble-content"`。`MessageScroller`
  还新增 `navigationSide?: "right" | "left"`（默认 `"right"`）：设为
  `"left"` 时 rail 贴左缘，视口改用 `pl-10` 保留占位，预览卡向右展开
  （`previewSide="after"`），刻度对齐与 transform origin 同步翻转。对话页
  将用户导航 rail 渲染在左侧。
- 侧栏底部账号栏去掉 `border-t`，改为在栏上方放一条 28px 的轻量渐隐带：
  单层 `1.5px` `backdrop-blur`（蒙版从透明渐到不透明）加一层
  `transparent → sidebar` 的渐变遮罩，历史对话滚过时柔和淡出，不再以一条
  硬线截断（此前 40px、2/5/8px 三层叠加过重，把文字抹成灰团）。默认字母
  头像背景由 `bg-sidebar-primary/15` 改为 `bg-accent`。历史列表保留
  `pb-7`（28px，与渐隐带同高），滚到底时最后一条完整落在渐隐带之上，不会
  被半透明遮住。
- `ContextUsageRing` 替换为 beUI `ContextMeter`（`context-meter` 与
  `motion/animated-number`）：输入框把对话 token 作为单个 `context`
  segment、模型窗口上限作为 `limit` 传入；胶囊显示圆环与百分比，点击后
  morph 为明细面板（已用/上限、分段行、剩余空间、接近上限时的提示，
  `warnAt` 0.8、`dangerAt` 0.95）。`max` 为 0 时不渲染。主题新增
  `--border-strong`（`#d4d4d8` / `#3a3a41`）与 `--warning`
  （`#c27803` / `#e3a008`）补齐 beUI token；后端暂无压缩动作，因此不接
  `compact`。
- 只被旧封装使用的 Radix UI 原语、`class-variance-authority` 和
  `sonner` 已移除；`motion` 与 `@floating-ui/dom` 作为 beUI 源码的显式
  依赖保留，新增 `react-icons` 作为统一文件类型图标的显式依赖。

## Alternatives considered

**把 beUI 作为 npm 运行时依赖引入。** beUI 没有 npm 运行时包，它通过
shadcn registry 将源码写入应用。保留本地源码可以让升级过程可审查，并避免
引入第二套组件运行时。

**把每个页面都改成直接导入 beUI。** 否决：许多 beUI API 有意不同于仓库
现有表单和布局契约。小型适配层可以让迁移聚焦，避免不必要的页面改动。

**把表格和骨架屏也替换成 beUI 等价组件。** 否决：beUI 的 table 是虚拟化
数据表原语，而且没有轻量级骨架屏对应物。现有语义化表格和骨架屏仍是当前
页面更合适的选择。

## Consequences

- 交互基础组件现在从同一份本地源码共享 beUI 的按压弹簧、焦点、portal、
  reduced-motion 与无障碍行为。
- 构建体积会增加 beUI 源码和 Motion 运行时，但构建仍可成功完成。这些源码
  可直接编辑；升级时需要重新运行 registry 安装器并审查本地 React 18 兼容
  补丁。
- 页面自定义表面仍保留部分已有 CSS 类。若 beUI 默认样式会改变业务页面
  布局，就不强行替换这些类。
- 前端 manifest 中不再包含 Radix、CVA 和 Sonner，减少了重复 UI 运行时。

## Testing

本次改动的验证命令为 `frontend` 下的 TypeScript（`npx tsc --noEmit`）、
Vitest（`npx vitest run`）和 Vite 生产构建（`npm run build`）。
`frontend/src/components/ui/beui-migration.test.tsx` 覆盖适配层契约，包括
原生表单提交、DOM 输入事件、口令显隐、输入框图标槽位、Badge 图标、复选
框、受控 Tabs、多选下拉和 Toast facade。
