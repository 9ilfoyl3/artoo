# Agent Note: beUI component library

Status: implemented

## Problem

The frontend's shared primitives lived in hand-maintained shadcn-style
wrappers over Radix UI, Sonner, and custom CSS. The landing-page and chat
surfaces already had bespoke motion, but regular pages use mostly static
controls. That left two component conventions and duplicated interaction
logic for pressing, dialogs, selects, menus, switches, tooltips, and toasts.

## Decision

Adopt beUI as the shared interactive component source and keep the existing
import surface under `frontend/src/components/ui`:

- beUI is installed as copy-paste source through the shadcn registry
  (`@beui` in `frontend/components.json`), not as a runtime package. The
  installed source lives under `frontend/src/components/motion`, with its
  supporting motion, sound, i18n, focus, layer, and scroll-lock helpers under
  `frontend/src/lib`.
- `components/ui` is an adapter layer over beUI for components whose call
  sites already use repository contracts: `Button`, `Input`, `PasswordInput`,
  `Select`, `Switch`, `Slider`, `Tooltip`, `Badge`, `Card`, `Spinner`,
  `Toaster`, `DropdownMenu`, and `ContextMenu`. New code may import the beUI
  source directly.
- `Tabs`, `TabsList`, `TabsTrigger`, and `TabsContent` are also part of the
  shared adapter. Existing segmented controls for knowledge-base relation
  filters, retrieval mode, agent run mode, and grid/list view switches use
  beUI Tabs with its spring selection indicator.
- The adapters preserve the existing page-level contracts where beUI differs:
  `Input` and `PasswordInput` still emit DOM `ChangeEvent`s, password
  visibility keeps its value across the type toggle, `Button` keeps native
  form-submit behavior, `Select` keeps its string-valued `onValueChange`,
  `Slider` keeps its array-valued `onValueChange`, and `TooltipProvider`
  accepts the existing delay prop aliases.
- `ContextMenuTrigger` keeps beUI's native clone path for direct DOM
  elements and wraps custom component subtrees (such as the document grid's
  folder and file cards) in an event-delegating container, so right-click,
  long-press, and keyboard context menus continue to work after migration.
- Dialog uses beUI `CenterMorphModal` for its portal, focus trap, Escape
  handling, scroll lock, and exit motion while the adapter derives the
  accessible title and description from the existing `DialogTitle` and
  `DialogDescription` children. `Toaster` delegates to the beUI animated
  toast stack, and pages use its `toast` API directly.
- `DialogContent` sets a default `max-w-lg` (512px) width instead of the
  beUI modal's 26rem (416px) base, so create/edit forms that do not pass an
  explicit width are no longer cramped. Call sites that pass their own
  `max-w-*` class (e.g. `max-w-2xl`, `max-w-5xl`, `max-w-3xl`) still win
  because the caller `className` is merged after the default.
- Native form checkboxes in the settings/configuration pages use the beUI
  `Checkbox` source. Inline success, warning, and error feedback in the
  configuration pages uses the beUI `Alert` source.
- Chat uses beUI's agent components directly: `PromptInput` is the composer,
  `AgentProgress` is the streaming status at the top of the assistant
  message, `AgentActivity` renders the chronological reasoning/tool trace,
  and `StreamingResponse` wraps `Streamdown` for the answer body. The
  assistant response helper adds real external markdown links, inline
  `[n]` citation markers, and a source list with relevance scores, and it
  hides the built-in feedback buttons when the host message is not saved yet.
- The optimistic assistant message is created with an empty `segments`
  array, so the segmented render path (and therefore `AgentProgress`) mounts
  the moment the user sends, before the first SSE event arrives. The
  progress row lives at the very top of the assistant message for the whole
  run — thinking and tool execution alike — instead of being appended after
  the streamed content; it disappears when the run completes.
- `AgentActivity`'s trace rows are adapted to Artoo's conversation density:
  reasoning rows are icon-less, label-less single-line summaries with an
  expand chevron; tool rows render a wrench icon, a localized action label,
  and a muted target summary. Trace items accept optional `children` and
  `defaultOpen` so reasoning text and tool arguments/files/results expand in
  place.
- `AgentActivity` uses a real height animation (`AgentDisclosure push`) after
  a run completes, including capped long traces that were previously clipped
  at `maxHeight` and kept their old height when collapsed. The header, rows,
  and row padding are tightened so following answer content is pushed or
  pulled smoothly instead of jumping.
- A completed trace folds automatically once the run finishes (`collapseOnComplete`
  on the chat call sites) and can be reopened manually. The gap between the
  Activity block and the answer body is reduced to 8px by dropping the
  `py-3` wrapper and matching the parent's `space-y-2`.
- While a trace is `working`, `AgentActivity` no longer forces the panel
  open (`expanded = working || currentOpen`): a panel mounting while working
  starts open, its working header is now a real toggle button (with the live
  status inside a `role="status"` span), and stream updates do not reopen it
  after the user collapses it. The working viewport height is the measured
  `min(contentHeight, maxHeight)` instead of a fixed `maxHeight` — the old
  forced 320px viewport left a large blank block below short live traces
  and broke the spacing before the composer. Bottom-follow is now native
  `scrollTop` (paused by manual scroll and by any expanded trace row):
  expanding a row emits `onExpandedChange` to the activity, which pauses
  auto-follow and makes the capped viewport scrollable so the row header is
  never pushed out of reach; collapsing the row restores bottom-follow.
- Scrollbars are slim, transparent-track overlay-style thumbs defined once in
  `frontend/src/index.css` (6px webkit thumb, thin Firefox width, muted-foreground
  thumb color). Layout-bearing scroll containers (the app shell, the chat
  message list, the document list, dialogs, and dropdown panels) use the
  `scroll-stable` utility (`scrollbar-gutter: stable`), so the gutter width is
  reserved before content overflows and elements never shift horizontally when
  a scrollbar appears or disappears.
- Expanded tool traces show a `调用参数` block and a matching `输出` block
  (same monospace/bordered code-block style). The backend forwards the tool
  result text on the `tool_result` SSE event (`output`, falling back to the
  error message on failure) and persists it in `agent_steps` so history replay
  shows the same output. The document-count progress bar is no longer rendered
  in the trace detail, and non-document progress (e.g. sandbox `bash`) no
  longer shows `0/0 个文档` in the row summary; it shows the command summary
  instead.
- Tool trace rows put the tool name, a one-line detail (command / arg summary
  / file count) and the duration on the same line; only the trailing chevron
  sits at the end. Expanded trace rows render exactly two sections — `调用参数`
  and `输出` (plus the reasoning full text for reasoning rows). Completed tool
  labels use past-tense Chinese names (`已阅读文档清单`, `已召回知识`,
  `已运行命令`, `已读取附件`, …) via a tool-name map, while still-running
  tools use the present-tense map and unknown tools keep their raw name.
- The completed-trace summary omits zero counts: a trace with only reasoning
  shows `1 条消息` (no `0 次工具调用`), one with only tool calls shows
  `1 次工具调用`, and both parts are joined with `traceSummary` only when both
  counts are non-zero.
- The chat composer uses a taller default textarea (`minRows` 3 centered, 2 at
  the bottom), a spaced attachment/KB region (`mb-2.5`, `gap-2`), and one
  shared dropdown style for knowledge-base, agent-preset, and model
  selectors. KB and agent-preset selectors stay on the leading side, while
  the context-usage ring and model selector sit on the trailing side before
  the send button (ring to the left of the model); `PromptInput` exposes a
  `trailingAction` slot for the ring. The textarea text and its height
  measurement mirror use `text-base leading-7` (16px, one step above the
  previous 14px).
- Legacy `thoughts`, `toolCalls`, and `agentSteps` payloads are normalized
  into the same `AgentActivity` trace list instead of rendering the removed
  `ThinkingPanel`, `ToolCallsBlock`, `AgentStepsBlock`, or `LegacyStepRow`
  SSE cards. This also applies while replaying historical sessions.
- Assistant messages with `segments` are rendered in SSE arrival order: runs of
  consecutive reasoning/tool_call segments collapse into one `AgentActivity`
  block, every `text` segment renders as its own `AssistantResponse` at the
  exact point it arrived, and retry/error notices keep their stream position.
  The result is `正文 → 活动 → 正文 → 活动 → 正文` instead of a single activity
  block above the whole answer. The last text block owns the sources list,
  feedback buttons, and retry action; only the last activity block reflects
  the live `working` status, and `AgentProgress` stays pinned to the end of
  the stream.
- Whitespace-only `text` segments (models commonly emit `"\n\n"` between tool
  calls) are dropped before grouping, so they neither render an empty answer
  block nor split one activity run into two consecutive `AgentActivity`
  blocks. Only non-blank text closes the pending activity group.
- Artifact-publishing tool calls (`present_files`, or any `tool_call` carrying
  `structuredContent.kind === "artifact_published"`) are pulled out of
  `AgentActivity` without splitting contiguous activity runs. Within each
  assistant message, every such segment is collected and merged by
  `artifactCardModelFromSegments` into one `ArtifactCard` rendered at that
  message's end (after its interleaved activity/text groups), never moved to
  another message or the conversation end. The card shows each artifact as a
  row with per-row status/error (`running` shows pending basenames from
  `paths` + spinner, `failed` shows the error without download, `complete`
  has the download button via `artifactApi.download`), a 32px file-type icon
  with no background tile,
  filename and extension/size metadata. `PresentFilesTool` returns
  `data.artifacts` (array) when more than one file is published, keeping the
  legacy single-object shape for one file; the frontend accepts both, so one
  call can produce several rows in the same card. `ArtifactResultCard`
  delegates to the same card for the structured-result registry.
- The transcript column shares the composer's exact horizontal bounds:
  `MessageScroller` viewport gets `px-4 pb-44` (overriding the rail's
  automatic `pl-10` inset), the log wrapper is `max-w-[56rem] mx-auto py-6`
  without its own `px-4`, and message blocks / `AssistantResponse` /
  `ChatMessagesSkeleton` drop their additional horizontal padding (the
  skeleton also loses `max-w-3xl`). Measured at 1440px both the message column
  and composer are `416..1312` (896px), with user bubbles right-aligned to
  the same edge; the left rail now sits outside the centered column instead
  of shifting it.
- The chat detail view has a 48px, borderless top bar above the transcript
  with the current session title on the left. A single borderless,
  text-less lucide `Warehouse` icon button is positioned absolutely at the chat
  root's top-right (`right-3 top-2 z-30`, accessible name/title `会话产物`,
  `aria-expanded`): when the panel is closed it sits over the chat header,
  and when open it sits over the right panel's header at the same screen
  coordinates. `SessionArtifactsPanel` keeps the main area's `bg-background`
  with a `border-l border-border` divider (only the fixed toggle button wears
  the sidebar's active token `bg-sidebar-primary` + `text-sidebar-primary-foreground`
  while the panel is open) and mirrors the
  left sidebar's transition: width animates to/from 0 with `duration-200
  ease-in-out` while a fixed-width inner column fades opacity, so messages
  and the composer reflow smoothly. Its only header label is `产物`; below it
  is a quiet flat file list (file-type icon + one-line filename, no size/meta or row
  chrome, row click downloads via `saveArtifactFile`, states reduced to
  muted `加载中…` / `暂无产物` / error+retry lines, inert while closed).
  `MarqueeText` truncates overflowing text with ellipsis at rest and, while
  hovered, scrolls a single copy to its end, pauses, then scrolls back to the
  start (Codex-style bounce, `artifact-name-marquee`, disabled under reduced
  motion). The same component renders the sidebar conversation titles.
  `ArtifactService.list_for_session` returns the latest version's
  `version`, `size`, and `mime_type` alongside `id/session_id/name/kind`;
  the panel uses `version` for downloads (metadata is available for future
  surfaces).
- File-type icons are unified in `frontend/src/lib/fileTypeIcon.tsx`
  (`getFileTypeVisual` + `FileTypeIcon`), backed by the newly added
  `react-icons` dependency (Phosphor set `react-icons/pi`): Word, Excel and
  PowerPoint use `PiMicrosoftWordLogoFill`, `PiMicrosoftExcelLogoFill`, and
  `PiMicrosoftPowerpointLogoFill`; PDF, images, archives, CSV, code, audio,
  video and generic files use the corresponding `PiFile*Fill` icons. The
  mapping checks the filename extension first, then MIME type, and each
  type carries light/dark brand color classes (e.g. Word `#2b579a`, Excel
  `#217346`, PowerPoint `#c43e1c`, PDF `#dc2626`). The component is shared
  by artifact cards (the colored icon is enlarged to `size-8` with no
  background tile), the session-artifacts list, document cards, session-file
  chips, message attachment chips, and the preview panel header.
- The left navigation sidebar, the chat session-artifacts panel, and the
  right document preview panel share `useResizableSidebar` +
  `SidebarResizeHandle`: dragging the divider changes width live with the
  CSS width transition disabled while the pointer is down (otherwise the
  transition reapplies), clamps at each panel's maximum (left 420px,
  artifacts 480px, preview 860px), and collapses immediately once a drag
  crosses below its threshold (left 160px → 48px icon rail, artifacts
  160px and preview 260px → closed). A drag-collapse restores the width the
  gesture started from so reopening returns to a comfortable size; the
  width persists in component state across close/reopen. The 6px hit area
  sits inside the sidebar edge (so `overflow-hidden` panels keep it
  reachable); the existing divider border stays, with a 2px primary accent
  line shown on hover/focus/drag. The handle is a focusable
  `role="separator"` with `aria-valuenow/min/max` and Arrow/Shift+Arrow
  keyboard steps (16/48px). Once the left sidebar is collapsed to its 48px
  rail, the divider remains as a `role="button"` handle that re-expands the
  sidebar on click or Enter/Space. Collapsed right panels drop their
  `border-l` (border applies only while open) so they measure exactly zero
  width.
- The chat route's outer Layout wrapper no longer applies `scroll-stable` or
  `overflow-y-auto` (it uses `overflow-y-hidden`): Chat owns its own
  `MessageScroller`, and the reserved `scrollbar-gutter: stable` slot was
  showing as an ~11px blank strip at the right edge even with both right
  panels closed. Non-chat pages keep `scroll-stable overflow-y-auto p-6`.
- beUI source that uses React 19 `inert` semantics receives a small React 18
  compatibility shim (`presence-gate`, `agent-disclosure`, `menu-panel`,
  `center-morph-modal`, `tooltip/positioner`, and `select`) and
  `PromptInput`'s add button forwards its ref to the wrapped button so the
  tooltip and dropdown triggers do not warn.
- `Input` exposes beUI's `leftIcon` and `rightIcon` slots instead of relying
  on absolutely positioned icons in page markup. Badges with icons pass the
  icon through beUI's `icon` prop so icon and label remain on one horizontal
  row.
- beUI's extra tokens, easing curves, glass utilities, and press utility are
  added to `frontend/src/index.css`. Artoo's semantic palette and existing
  theme variables remain authoritative; the beUI additions only supply
  optional tokens and utilities used by copied components.
- A single radius scale is declared in the active `@theme inline` block in
  `frontend/src/index.css`: `xs` 4px, `sm` 6px, `md` 10px, `lg` 12px,
  `xl` 16px, `2xl` 20px, `3xl` 24px, plus `full`. It gives the tokens
  explicit values instead of deriving them from `--radius`, so the scale no
  longer mixes Tailwind's defaults with the app's 1rem base. The scale was
  later stepped down one notch because the first pass read as too round:
  surfaces use `2xl` (20px — beUI Card, dialog, dropdown/context menu
  panels, select panel, page cards, popovers, skeletons), nested items and
  tooltips use `lg` (12px) so panel padding is concentric (20px panel − 8px
  padding = 12px item), inline badges use `md`/`xs`, and interactive
  controls (beUI Button, `Input`, Tabs pills, sidebar history rows,
  composer chips, send/add buttons) use `xl` (16px) instead of
  `rounded-full`, so nothing reads as a full capsule. Hard-coded radii
  (`tooltip 13px`, `toast/landing 20/22px`, `MagicBento 20px`, select panel
  16px) were replaced by scale tokens.
- `MenuPanel` no longer carries `scroll-stable` (`scrollbar-gutter:
  stable`); the reserved gutter sat to the right of the menu content inside
  the panel and showed up as an empty strip beside a single-row menu. The
  panel keeps `[scrollbar-gutter:auto]` so the measured item width matches
  the panel's inner width.
- The active light/dark palette in `frontend/src/index.css` is now the
  neutral "Default Light / Default Dark" scheme: light background `#FFFFFF`,
  foreground `#0A0A0C`, accent `#2F75C3`; dark background `#070708`,
  foreground `#FFFFFF`, accent `#2F71E3`. Secondary tokens are derived from
  that scheme and from grays sampled from the reference app: sidebar
  `#FAFAFA` on a `#FFFFFF` canvas, active nav `#EAEAEA`, muted surface
  `#F4F4F5`, search/secondary controls `#E7E7E9`/`#E3E3E5`, light text
  `#0A0A0C`, muted text `#6E6E76`; the dark side uses `#101012` cards,
  `#232327` borders, `#9A9AA3` muted text. Surface/accent contrast stays
  WCAG AA (`#2F75C3` on white 4.72:1, muted text 5.05:1 on white and
  4.84:1 on the sidebar). Shadows were flattened to match the reference
  (1–4px subtle elevation instead of 8–20px blur). The chat column and
  composer both use a `56rem` (896px) container, user bubbles use
  `bg-accent` (`#EAF2FC` / `#172A45` in dark) with dark/light text instead
  of a saturated primary fill, and sidebar navigation rows are 13px with
  lighter iconography and a quiet `历史对话` group label.
- The new-conversation screen no longer renders the suggested-question list
  (`SuggestedQuestions` component removed). It shows only the centered title
  and composer, matching the reference layout.
- The new-conversation title is now a time-of-day greeting
  (`上午好 / 下午好 / 晚上好，我们今天要处理什么？`, threshold 12:00 / 18:00)
  instead of the Artoo product heading, and the model selector chip no longer
  renders a leading `Cpu` icon (the dropdown chevron stays).
- Sidebar polish: the persistent navigation buttons (new-conversation and
  nav links) keep a constant `py-2` (36px) in both active and inactive states
  so switching pages no longer causes a vertical jump; the expanded sidebar
  is 288px (`w-72`) and its text is one step larger (nav and
  history items `text-sm`, `历史对话` group label `text-xs`). The collapsed
  rail stays 48px. The history list uses `px-3` (was `px-2`) so its rows share
  the navigation rows' 12px background edge and the history text/group label
  starts at the same 24px as the nav icons.
- Chat stops owning its own scroll engine. `ChatAnchorRail` and the manual
  `stickToBottomRef` / `programmaticScrollRef` / `activeAnchorIndex` /
  `messageRefs` logic are removed and replaced by beUI `MessageScroller`
  wrapped around the transcript. `MessageScroller` owns the scroll viewport
  (live-edge following with a `followThreshold`, release on wheel/touch/key,
  resume at the edge) and the `navigation="rail"` `PreviewRail`, whose ticks
  are derived from rendered rows carrying `data-slot="message"` and
  `data-from="user" | "assistant"`; the built-in jump-to-latest button renders
  at the consumer's bottom inset (`bottom-32`) so it clears the floating
  composer. `MessageScroller` uses `smooth={false}` on the chat surface: the
  streamed markdown/code-highlight pass shrinks content height after each
  frame, and a non-animated pin cannot stop halfway. `Chat` remounts the
  message wrapper on session switch / new turn so following re-pins to the
  end. The source carries the repository's React 18 / ES2020 compatibility
  patches (`inert` removed where not needed, `.at()` replaced by index access,
  `viewportRef` type widened for `RefObject`, `AnimatePresence` switched to
  `mode="wait"` where `popLayout` read a child `ref` on React 18). The rail's
  `pr-10` viewport slot is reserved whenever `navigation="rail"` is on (not
  only while ticks overflow), and the rail wrappers use `overflow-x-clip`
  rather than `overflow-hidden` so a focused tick cannot make the wrapper
  scroll sideways and shift the message column. The rail keeps its default
  `right-1` placement inside the scroll root: an earlier `railClassName="-right-2"`
  pushed the ticks 8px past the root's clipped edge and made half of each
  tick invisible. The composer's three selectors (knowledge base, agent,
  model) share one trigger (`text-sm` 14px to match the input text, `size-4`
  chevron) so the model label no longer reads and renders smaller than its
  neighbors. `MessageScroller` gains an opt-in `navigationTargets="user"`
  prop (default `"all"`): only rows with `data-from="user"` become rail
  ticks, and the user-message ordinal in each tick's label counts those
  ticks, not every rendered row. Chat passes it so the rail is one tick per
  user turn, matching the old `ChatAnchorRail` behavior; the user row's
  preview card still pulls the following assistant text as its description
  and the subject row keeps its `data-slot="message-bubble-content"` text.
  `MessageScroller` also gains `navigationSide?: "right" | "left"` (default
  `"right"`): with `"left"` the rail hugs the left edge, the viewport
  reserves its slot with `pl-10` instead of `pr-10`, the preview card opens to
  the right (`previewSide="after"`), and the tick/justify/origin utilities
  flip to match. Chat renders the user rail on the left.
- The sidebar account footer drops its `border-t` and replaces it with a
  light 28px fade band above the footer: a single `1.5px` `backdrop-blur`
  masked from transparent to opaque plus a `transparent → sidebar` gradient
  overlay, so history scrolls out softly instead of ending at a hard line
  (an earlier 40px three-layer 2/5/8px stack was too heavy and smeared the
  text into gray). The history list keeps `pb-7` (28px), matching the fade
  band's height, so at the bottom of the scroll the last session row sits
  completely above the fade instead of being half-faded. The default letter
  avatar uses `bg-accent` instead of `bg-sidebar-primary/15`.
- `ContextUsageRing` is replaced by beUI `ContextMeter` (`context-meter` +
  `motion/animated-number`). The composer passes the conversation tokens as
  one `context` segment and the model window size as `limit`; the pill shows
  the ring + percent and morphs into a breakdown with used/limit totals,
  segment row, free room, warning/danger guidance (`warnAt` 0.8, `dangerAt`
  0.95). The meter is hidden while `max` is 0. The active theme adds
  `--border-strong` (`#d4d4d8` / `#3a3a41`) and `--warning`
  (`#c27803` / `#e3a008`) for the beUI token set. `compact` is not wired
  because the backend has no compaction action.
- The Radix UI primitives, `class-variance-authority`, and `sonner` that were
  only used by the replaced wrappers are removed. `motion` and
  `@floating-ui/dom` are explicit dependencies for the beUI source, and
  `react-icons` is an explicit dependency for the unified file-type icons.

## Alternatives considered

**Add beUI as an npm runtime dependency.** beUI has no npm runtime package:
its distribution model is the shadcn registry, which writes source into the
application. Keeping the source local makes upgrades reviewable and avoids a
second component runtime.

**Replace every page with direct beUI imports.** Rejected because many beUI
APIs intentionally differ from the repository's existing forms and layout
contracts. A small adapter keeps the migration focused and prevents
unrelated page changes.

**Replace tables and skeletons with beUI equivalents.** Rejected because the
beUI table is a virtualized data-table primitive and has no lightweight
skeleton counterpart. The existing semantic tables and skeleton components
remain the right fit for the current pages.

## Consequences

- Interactive primitives now share beUI's spring press, focus, portal,
  reduced-motion, and accessibility behavior from one local source tree.
- The build grows by the beUI source and Motion runtime; the bundle still
  builds successfully. The source files are editable and updates require
  re-running the registry installer and reviewing the local React 18
  compatibility patches.
- Some existing custom CSS classes remain on page-specific surfaces. Those
  classes are intentionally not replaced where the component's beUI default
  would change business-page layout.
- The Radix, CVA, and Sonner dependencies are gone from the frontend
  manifest, reducing duplicate UI runtimes.

## Testing

`frontend` TypeScript (`npx tsc --noEmit`), Vitest (`npx vitest run`), and
Vite production build (`npm run build`) are the verification commands for
this change. `frontend/src/components/ui/beui-migration.test.tsx` covers the
adapter contracts for native form submit, DOM input events, password
visibility, input icon slots, badge icons, checkboxes, controlled Tabs,
controlled dialogs, multi-select dropdowns, and the toast facade.
