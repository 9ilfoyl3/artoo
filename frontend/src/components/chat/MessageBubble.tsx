import { AlertTriangle, FileText, RefreshCw } from 'lucide-react'
import { AgentActivity, type AgentActivityItem } from '@/components/agents/agent-activity'
import type { CitationItem } from '@/components/agents/citations'
import { AgentProgress } from '@/components/agents/loading-states/agent-progress'
import { AssistantResponse } from '@/components/chat/AssistantResponse'
import { ArtifactCard, artifactCardModelFromSegments } from '@/components/chat/ArtifactCard'
import { cn } from '@/lib/utils'
import { Tooltip, TooltipTrigger, TooltipContent, TooltipProvider } from '@/components/ui/tooltip'
import { isImageFilename } from '@/components/chat/SessionFileList'
import { summarizeStructuredResult } from '@/components/chat/structuredResultRegistry'
import type { MessageAttachment } from '@/lib/api'
import { FileTypeIcon } from '@/lib/fileTypeIcon'
import type { StructuredToolContent } from '@/lib/structuredResult'
import { isPreviewable, useArtifactStore } from '@/stores/artifactStore'

const ACTIVITY_LABELS = {
  workingTrace: '正在执行…',
  toolCallsOne: '{count} 次工具调用',
  toolCallsOther: '{count} 次工具调用',
  messagesOne: '{count} 条消息',
  messagesOther: '{count} 条消息',
  traceSummary: '{toolCalls}，{messages}',
  read: '读取',
  edit: '编辑',
  write: '写入',
  run: '运行',
}

function buildLegacyActivityItems(msg: Message): AgentActivityItem[] {
  const items: AgentActivityItem[] = []
  msg.thoughts?.forEach((thought, index) => {
    if (!thought.trim()) return
    items.push({
      id: `legacy-thought-${index}`,
      type: 'trace',
      kind: 'thinking',
      label: 'Reasoning',
      detail: firstLine(thought),
      children: (
        <div className="whitespace-pre-wrap text-muted-foreground">{thought}</div>
      ),
    })
  })
  msg.toolCalls?.forEach((toolCall, index) => {
    items.push({
      id: `legacy-tool-${toolCall.tool_call_id || index}`,
      type: 'trace',
      kind: TOOL_TRACE_KIND[toolCall.tool_name] ?? 'run',
      label: TOOL_LABELS[toolCall.tool_name] || toolCall.tool_name || '工具调用',
      detail:
        toolCall.duration_ms !== undefined
          ? formatDuration(toolCall.duration_ms)
          : undefined,
    })
  })
  msg.agentSteps?.forEach((step, index) => {
    const isToolStep = step.step in TOOL_TRACE_KIND
    const label = TOOL_LABELS[step.step] || step.step || '执行步骤'
    items.push({
      id: `legacy-step-${index}`,
      type: 'trace',
      kind: isToolStep ? (TOOL_TRACE_KIND[step.step] ?? 'run') : 'thinking',
      label: isToolStep ? label : 'Reasoning',
      detail: firstLine(step.detail),
      children: (
        <div className="whitespace-pre-wrap text-muted-foreground">{step.detail}</div>
      ),
    })
  })
  return items
}

// 工具读到的文件（检索/附件类工具带出）：用于在步骤行内联展示可点击预览。
export interface ToolFile {
  id: string
  filename: string
  source: 'document' | 'session-file'
}

export interface ToolProgress {
  phase: 'start' | 'heartbeat' | 'document' | 'complete' | 'output' | 'running'
  completed: number
  total: number
  filename?: string
  success?: boolean
  cache_hit?: boolean
  elapsed_ms?: number
  message?: string
  stream?: string
  chunk?: string
  sequence?: number
}

// 内容段落类型：思考、回答、工具调用、工具结果按 SSE 顺序交错排列
export interface ContentSegment {
  type: 'reasoning' | 'text' | 'tool_call' | 'retry' | 'error'
  content: string  // reasoning/text: 文本内容; tool_call: 工具名
  toolCallId?: string
  toolName?: string
  // 工具调用参数（如 read_skill 的 skill_name、检索的 query），用于在步骤行展示更具体的信息
  toolArgs?: Record<string, unknown>
  success?: boolean
  durationMs?: number
  // 本次工具读到的文件（检索类工具解析 doc_id→文件名/来源），用于步骤行内联可点击预览
  files?: ToolFile[]
  // MCP structuredContent 经后端通用校验后的宿主渲染数据；原始工具文本不在此通道。
  structuredContent?: StructuredToolContent
  // 工具输出（成功时的 stdout/结果文本，失败时为错误信息）；仅用于 Trace 展开后的展示。
  output?: string
  // 长工具调用的有界进度；仅用于运行中展示，不包含工具正文。
  progress?: ToolProgress
  // Provider 自动重试事件；前端只展示状态，不参与答案拼接。
  retry?: {
    attempt: number
    nextAttempt: number
    maxAttempts: number
    delayMs: number
  }
  code?: string
  stage?: string
}

// 消息类型
export interface Message {
  role: 'user' | 'assistant'
  content: string
  // 已落库消息的 DB ID（assistant 消息流式结束后由 message_saved 事件回填；历史消息加载时带上）。
  // 用于反馈（点赞/踩）定位；为空表示尚未落库（如流式进行中或保存失败）。
  id?: string
  // 用户对本条 AI 回答的反馈：'like' | 'dislike' | null
  feedback?: 'like' | 'dislike' | null
  // 标记本条 assistant 消息为错误结果（请求异常）：动作栏仅显示重试
  isError?: boolean
  // 标记本条 assistant 消息被用户中途停止：保留已生成内容，气泡尾部展示「已停止」提示
  stopped?: boolean
  references?: Reference[]
  agentSteps?: AgentStep[]
  // 用户消息绑定的会话文件附件（发送时从已上传文件中选取，随消息进入历史）
  attachments?: MessageAttachment[]
  // 新格式：交错流式段落
  segments?: ContentSegment[]
  // Agent 执行整体耗时（毫秒），来自 complete 事件
  totalDurationMs?: number
  // 旧格式兼容
  thoughts?: string[]
  toolCalls?: ToolCallStatus[]
  // 检索降级提示（session-file-upload Req 2.x）：区分会话文件源 / 知识库源失败。
  // 来自 SSE meta 事件的 metadata，渲染"部分来源检索失败、结果可能不完整"的分类提示。
  sessionSourceFailed?: boolean
  kbSourceFailed?: boolean
}

// 旧格式兼容
export interface AgentStep {
  step: string
  detail: string
}

// 新格式：工具调用状态
export interface ToolCallStatus {
  tool_call_id: string
  tool_name: string
  status: 'calling' | 'success' | 'failed'
  duration_ms?: number
}

export interface Reference {
  doc_id: string
  chunk_id: string
  filename: string
  /** 命中来源：知识库文档或当前会话附件，决定原件预览接口。 */
  source_type?: 'knowledge_base' | 'session'
  content: string
  child_content: string
  score: number
}

interface MessageBubbleProps {
  message: Message
  index: number
  isStreaming: boolean
  isLast: boolean
  expandedRefs: Set<number>
  onToggleRef: (index: number) => void
  /** 文件名 → 图片预览 URL（本会话内上传的图片，用于附件 chip 缩略图/放大预览） */
  imagePreviewUrls?: Record<string, string>
  /** 当前会话 ID（用于附件在 Artifact 面板按会话拉取原件预览） */
  sessionId?: string | null
  /** 设置/取消反馈（点赞/踩）。仅 assistant 且已落库（有 id）时可用。 */
  onFeedback?: (message: Message, feedback: 'like' | 'dislike' | null) => void
  /** 重试本轮对话。仅最新一条 assistant 消息可用。 */
  onRetry?: () => void
  /** 本条是否为最新一条 assistant 消息（决定是否显示重试按钮）。 */
  isLastAssistant?: boolean
}

function MessageBubble({
  message: msg,
  index: idx,
  isStreaming,
  isLast,
  imagePreviewUrls = {},
  sessionId = null,
  onFeedback,
  onRetry,
  isLastAssistant = false,
}: MessageBubbleProps) {
  if (msg.role === 'user') {
    return (
      <div className="flex flex-col items-end gap-1.5 animate-in fade-in-0 slide-in-from-bottom-2 duration-300">
        {msg.attachments && msg.attachments.length > 0 && (
          <MessageAttachments attachments={msg.attachments} imagePreviewUrls={imagePreviewUrls} sessionId={sessionId} />
        )}
        <div className="max-w-[75%]">
          <div className="rounded-2xl rounded-br-md bg-accent text-foreground px-4 py-3 text-sm leading-relaxed">
            <p className="whitespace-pre-wrap">{msg.content}</p>
          </div>
        </div>
      </div>
    )
  }

  const responseStatus = msg.isError
    ? 'error'
    : isStreaming && isLast
      ? 'streaming'
      : 'complete'
  const references = msg.references ?? []
  const sourcePrefix = `message-${idx}-source`
  const sources: CitationItem[] = references.map((ref, refIndex) => ({
    id: `ref-${refIndex + 1}`,
    title: ref.filename || `来源 ${refIndex + 1}`,
    domain: `${ref.source_type === 'session' ? '会话文件' : '知识库'} · 相关度 ${(ref.score ?? 0).toFixed(2)}`,
    icon: <FileText className="size-3.5" />,
  }))
  // 当消息带有 segments 时，正文按 segment 顺序在 AgentStreamContent 内交错渲染，
  // 不再单独拼成末尾的 AssistantResponse。
  // 空 segments 也可能处于流式「正在思考」阶段，因此只要字段存在就走段渲染路径。
  const hasSegments = Boolean(msg.segments)
  const content = hasSegments
    ? ''
    : msg.content
  const showActions = !(isStreaming && isLast)
  // segments 模式下正文已经在 AgentStreamContent 内按序交错渲染。
  const hasBody = !hasSegments && Boolean(content || msg.isError)
  const canFeedback = showActions && !msg.isError && Boolean(msg.id) && Boolean(onFeedback)
  const liveProgress = isStreaming && isLast
    ? [...(msg.segments ?? [])]
        .reverse()
        .find((segment) => segment.type === 'tool_call' && segment.progress)
        ?.progress
    : undefined
  const legacyActivityItems = buildLegacyActivityItems(msg)

  return (
    <div className="group animate-in fade-in-0 slide-in-from-bottom-2 duration-300">
      <div className="flex-1 min-w-0 space-y-2">
        {/* 流式处理中：进度状态固定在助手消息最上方，发送后立即出现，
            直到本轮结束（含工具执行阶段）持续可见。 */}
        {isStreaming && isLast && (
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1 pt-2">
            <AgentProgress
              label={liveProgress ? '正在执行' : '正在思考'}
              running
              labels={{ inProgress: '{label}' }}
            />
            {liveProgress && (
              <span className="max-w-64 truncate font-mono text-xs text-muted-foreground/75">
                {formatToolProgress(liveProgress)}
              </span>
            )}
          </div>
        )}

        {/* 新格式：交错流式段落渲染 */}
        {hasSegments ? (
        <AgentStreamContent
            segments={msg.segments!}
            isStreaming={isStreaming}
            isLast={isLast}
            sources={sources}
            sourcePrefix={sourcePrefix}
            responseStatus={responseStatus}
            showFeedback={canFeedback}
            feedback={
              msg.feedback === 'like' ? 'up' : msg.feedback === 'dislike' ? 'down' : null
            }
            onFeedbackChange={(next) =>
              onFeedback?.(msg, next === 'up' ? 'like' : next === 'down' ? 'dislike' : null)
            }
            onRetry={isLastAssistant && showActions ? onRetry : undefined}
          />
        ) : legacyActivityItems.length > 0 ? (
          <div className="pt-2 pb-0">
            <AgentActivity
              items={legacyActivityItems}
              contentType="trace"
              status={isStreaming && isLast ? 'working' : 'complete'}
              duration={0}
              collapseOnComplete
              maxHeight={320}
              labels={ACTIVITY_LABELS}
            />
          </div>
        ) : null}

        {hasBody && (
          <AssistantResponse
            content={content}
            status={responseStatus}
            streaming={responseStatus === 'streaming'}
            sources={sources}
            sourcePrefix={sourcePrefix}
            showFeedback={canFeedback}
            feedback={msg.feedback === 'like' ? 'up' : msg.feedback === 'dislike' ? 'down' : null}
            onFeedbackChange={(next) =>
              onFeedback?.(msg, next === 'up' ? 'like' : next === 'down' ? 'dislike' : null)
            }
            onRetry={isLastAssistant && showActions ? onRetry : undefined}
          />
        )}

        {/* 检索降级提示（session-file-upload Req 2.x）：区分会话文件源 / 知识库源失败。
            会话源与知识库源可能其一失败、其一成功，分类提示让用户知道结果可能不完整及缺失来源。 */}
        {(msg.sessionSourceFailed || msg.kbSourceFailed) && (
          <div className="mx-1 flex items-start gap-2 rounded-lg border border-amber-300/60 bg-amber-50 px-3 py-2 text-xs text-amber-700 dark:border-amber-700/50 dark:bg-amber-950/30 dark:text-amber-400">
            <AlertTriangle className="h-3.5 w-3.5 shrink-0 mt-0.5" />
            <span>
              {msg.sessionSourceFailed && msg.kbSourceFailed
                ? '会话文件与知识库检索均部分失败，本次回答可能不完整。'
                : msg.sessionSourceFailed
                  ? '会话文件检索失败，本次回答未纳入本会话上传文件的内容。'
                  : '知识库检索部分失败，本次回答可能遗漏部分知识库内容。'}
            </span>
          </div>
        )}

        {/* 用户中途停止：保留已生成内容，气泡尾部展示「已停止」轻量提示 */}
        {msg.stopped && !(isStreaming && isLast) && (
          <div className="mx-1 flex items-center gap-1.5 px-1 text-xs text-muted-foreground">
            <span className="flex h-3.5 w-3.5 items-center justify-center rounded-full border border-current">
              <span className="h-1.5 w-1.5 rounded-[1px] bg-current" />
            </span>
            <span>已停止生成</span>
          </div>
        )}

      </div>
    </div>
  )
}

// Agent 活动流：按 SSE 到达顺序把连续的活动（reasoning/tool_call）聚合为一个
// AgentActivity 块，遇到正文（text）即关闭活动块并渲染正文，形成
// 正文 → 活动 → 正文 → 活动 的交错结构（与图一/SSE 顺序一致）。
type ActivityGroup = {
  type: 'activity'
  id: string
  segments: ContentSegment[]
  segIndices: number[]
}
type TextGroup = {
  type: 'text'
  id: string
  content: string
  segIndices: number[]
}
type NoticeGroup = {
  type: 'notice'
  id: string
  seg: ContentSegment
  segIndex: number
}
type StreamGroup = ActivityGroup | TextGroup | NoticeGroup

// 发布产物的工具调用：从 Agent Trace 组中剔除，最后统一聚合为产物卡片。
function isArtifactToolCall(seg: ContentSegment): boolean {
  if (seg.type !== 'tool_call') return false
  return seg.toolName === 'present_files' || seg.structuredContent?.kind === 'artifact_published'
}

function buildStreamGroups(segments: ContentSegment[]): StreamGroup[] {
  const groups: StreamGroup[] = []
  let pending: ActivityGroup | null = null

  const flushActivity = () => {
    if (pending && pending.segments.length > 0) groups.push(pending)
    pending = null
  }

  segments.forEach((seg, index) => {
    // 产物调用不进入 Trace，也不打断前后活动的合并，稍后统一渲染在消息末尾。
    if (isArtifactToolCall(seg)) return
    if (seg.type === 'reasoning' || seg.type === 'tool_call') {
      // 丢掉空 reasoning（避免占位）
      if (seg.type === 'reasoning' && seg.content.trim() === '') return
      if (!pending) {
        pending = { type: 'activity', id: `activity-${index}`, segments: [], segIndices: [] }
      }
      pending.segments.push(seg)
      pending.segIndices.push(index)
      return
    }
    // 纯空白的正文段（如模型在工具调用之间输出的 "\n\n"）不构成
    // 一个正文块，也不应打断正在进行的活动块，直接忽略。
    if (seg.type === 'text' && seg.content.trim() === '') return
    flushActivity()
    if (seg.type === 'text') {
      const last = groups[groups.length - 1]
      if (last && last.type === 'text') {
        last.content += seg.content
        last.segIndices.push(index)
      } else {
        groups.push({ type: 'text', id: `text-${index}`, content: seg.content, segIndices: [index] })
      }
      return
    }
    if (seg.type === 'retry' || seg.type === 'error') {
      groups.push({ type: 'notice', id: `${seg.type}-${index}`, seg, segIndex: index })
    }
  })
  flushActivity()
  return groups
}

function segmentToActivityItem(
  seg: ContentSegment,
  index: number,
): AgentActivityItem | null {
  if (seg.type === 'reasoning') {
    return {
      id: `reasoning-${index}`,
      type: 'trace',
      kind: 'thinking',
      label: 'Reasoning',
      detail: firstLine(seg.content),
      children: (
        <div className="whitespace-pre-wrap text-muted-foreground">{seg.content}</div>
      ),
    }
  }
  if (seg.type === 'tool_call') {
    const finished = toolFinished(seg)
    const knownLabel = seg.toolName
      ? (finished ? TOOL_LABELS[seg.toolName] : TOOL_LABELS_RUNNING[seg.toolName])
      : undefined
    const fallbackToolName = seg.toolName || seg.content || '工具调用'
    // 已知工具用映射后的「已xxx」；未知工具保留原名，不臆造过去式。
    const toolLabel = knownLabel || fallbackToolName
    const argSummary = toolArgSummary(seg.toolName, seg.toolArgs)
    const progressSummary = seg.progress ? formatToolProgress(seg.progress) : null
    const commandSummary =
      seg.toolName === 'bash' && typeof seg.toolArgs?.command === 'string'
        ? seg.toolArgs.command.trim().split('\n', 1)[0]
        : null
    const fileSummary =
      seg.toolName === 'list_documents' && (seg.files?.length ?? 0) > 0
        ? `${seg.files!.length} 个文件`
        : null
    const detail =
      argSummary || commandSummary || fileSummary || progressSummary || structuredDetail(seg)
    const status =
      seg.success === true
        ? ('complete' as const)
        : seg.success === false
          ? ('failed' as const)
          : ('running' as const)
    const hasDetail =
      seg.toolArgs !== undefined ||
      seg.output !== undefined ||
      (seg.files?.length ?? 0) > 0 ||
      seg.structuredContent !== undefined ||
      seg.progress !== undefined ||
      seg.durationMs !== undefined ||
      seg.success !== undefined
    return {
      id: `tool-${seg.toolCallId || index}`,
      type: 'trace',
      kind: TOOL_TRACE_KIND[seg.toolName ?? ''] ?? 'run',
      label: toolLabel,
      detail,
      status,
      children: hasDetail ? <TraceToolDetail seg={seg} /> : undefined,
    }
  }
  return null
}

function AgentStreamContent({
  segments,
  isStreaming,
  isLast,
  sources,
  sourcePrefix,
  responseStatus,
  showFeedback,
  feedback,
  onFeedbackChange,
  onRetry,
}: {
  segments: ContentSegment[]
  isStreaming: boolean
  isLast: boolean
  sources: CitationItem[]
  sourcePrefix: string
  responseStatus: 'streaming' | 'complete' | 'error'
  showFeedback: boolean
  feedback: 'up' | 'down' | null
  onFeedbackChange: (next: 'up' | 'down' | null) => void
  onRetry?: () => void
}) {
  const groups = buildStreamGroups(segments)
  const artifactModel = artifactCardModelFromSegments(
    segments.filter(isArtifactToolCall),
  )
  if (groups.length === 0 && !artifactModel && !(isStreaming && isLast)) return null

  // 最后一个正文/通知块承载操作栏与来源（与原先 AssistantResponse 的行为一致）。
  let lastBodyGroupId: string | null = null
  for (let i = groups.length - 1; i >= 0; i--) {
    if (groups[i].type === 'text') {
      lastBodyGroupId = groups[i].id
      break
    }
  }
  const activityStatus = isStreaming && isLast ? 'working' : 'complete'

  return (
    <div className="space-y-2">
      {groups.map((group) => {
        if (group.type === 'activity') {
          const items = group.segments
            .map((seg, i) => segmentToActivityItem(seg, group.segIndices[i]))
            .filter((item): item is AgentActivityItem => item !== null)
          if (items.length === 0) return null
          const isLastActivity = group === groups[groups.length - 1]
          return (
            <div key={group.id} className="pt-2 pb-0">
              <AgentActivity
                items={items}
                contentType="trace"
                status={isLastActivity ? activityStatus : 'complete'}
                duration={0}
                collapseOnComplete
                maxHeight={320}
                labels={{ ...ACTIVITY_LABELS }}
              />
            </div>
          )
        }
        if (group.type === 'text') {
          const isLastBody = group.id === lastBodyGroupId
          return (
            <AssistantResponse
              key={group.id}
              content={group.content}
              status={responseStatus}
              streaming={responseStatus === 'streaming'}
              sources={isLastBody ? sources : []}
              sourcePrefix={sourcePrefix}
              contentFooter={
                isLastBody && artifactModel
                  ? <ArtifactCard model={artifactModel} />
                  : null
              }
              showFeedback={isLastBody && showFeedback}
              showActions={isLastBody}
              feedback={isLastBody ? feedback : null}
              onFeedbackChange={isLastBody ? onFeedbackChange : undefined}
              onRetry={isLastBody ? onRetry : undefined}
            />
          )
        }
        return (
          <div key={group.id} className="pt-1">
            {group.seg.type === 'retry' ? (
              <RetryNotice
                seg={group.seg}
                live={isStreaming && isLast && group.segIndex === segments.length - 1}
              />
            ) : (
              <ErrorNotice seg={group.seg} />
            )}
          </div>
        )
      })}
      {!lastBodyGroupId && artifactModel ? <ArtifactCard model={artifactModel} /> : null}
    </div>
  )
}

function RetryNotice({ seg, live }: { seg: ContentSegment; live: boolean }) {
  const retry = seg.retry
  const attemptLabel = retry
    ? `第 ${retry.nextAttempt}/${retry.maxAttempts} 次`
    : '下一次'
  return (
    <div className="flex items-start gap-2 rounded-lg border border-amber-500/25 bg-amber-500/[0.06] px-3 py-2 text-xs text-amber-700 dark:text-amber-300">
      <RefreshCw className={cn('mt-0.5 h-3.5 w-3.5 shrink-0', live && 'animate-spin')} />
      <div className="min-w-0">
        <p className="font-medium">{seg.content || `模型响应中断，正在重试（${attemptLabel}）`}</p>
        {retry && retry.delayMs > 0 && (
          <p className="mt-0.5 text-[10px] text-amber-700/65 dark:text-amber-300/65">
            预计 {formatDuration(retry.delayMs)} 后重试
          </p>
        )}
        {seg.code && (
          <p className="mt-0.5 font-mono text-[10px] text-amber-700/65 dark:text-amber-300/65">
            {seg.code}{seg.stage ? ` · ${seg.stage}` : ''}
          </p>
        )}
      </div>
    </div>
  )
}

function ErrorNotice({ seg }: { seg: ContentSegment }) {
  return (
    <div className="flex items-start gap-2 rounded-lg border border-destructive/25 bg-destructive/[0.05] px-3 py-2 text-xs text-destructive">
      <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
      <div className="min-w-0">
        <p className="font-medium">{seg.content || '执行出错'}</p>
        {seg.code && (
          <p className="mt-0.5 font-mono text-[10px] text-destructive/65">
            {seg.code}{seg.stage ? ` · ${seg.stage}` : ''}
          </p>
        )}
      </div>
    </div>
  )
}

// 耗时格式化：>=1s 显示秒，否则显示毫秒
function formatDuration(ms: number): string {
  if (ms < 1000) return `${ms}ms`
  const seconds = ms / 1000
  if (seconds < 60) return `${seconds.toFixed(seconds < 10 ? 1 : 0)}s`
  const m = Math.floor(seconds / 60)
  const s = Math.round(seconds % 60)
  return `${m}m${s}s`
}

function formatToolProgress(progress: ToolProgress): string {
  if (progress.message) return progress.message
  // bash/沙箱工具不走文档计数，只有 phase=output/start 的流式输出进度。
  if (progress.phase === 'output' || progress.phase === 'running') {
    if (progress.chunk) return progress.chunk.trim().split('\n', 1)[0] || ''
    return progress.phase === 'output' ? '输出中…' : '执行中…'
  }
  if (!progress.total) return ''
  if (progress.phase === 'start') return `准备处理 ${progress.total} 个文档`
  const name = progress.filename ? ` · ${progress.filename}` : ''
  return `${progress.completed}/${progress.total} 个文档${name}`
}

// 工具名 → 已完成态中文标签（「已xxx」），用于 Trace 行展示。
const TOOL_LABELS: Record<string, string> = {
  search_knowledge: '已检索',
  list_documents: '已阅读文档清单',
  read_document: '已阅读文档',
  todo_write: '已更新任务清单',
  web_search: '已搜索网页',
  read_attachment: '已读取附件',
  read_skill: '已加载技能',
  bash: '已运行命令',
  present_files: '已发布产物',
  calculate: '已计算',
  calculator: '已计算',
  grep_chunks: '已检索切片',
  list_chunks: '已读取切片',
  summarize_documents: '已总结文档',
  summarize_document: '已总结文档',
}

// 运行中的工具名使用现在进行时，完成后再切到上面的「已xxx」。
const TOOL_LABELS_RUNNING: Record<string, string> = {
  search_knowledge: '检索中',
  list_documents: '读取文档清单',
  read_document: '阅读文档',
  todo_write: '更新任务清单',
  web_search: '搜索网页',
  read_attachment: '读取附件',
  read_skill: '加载技能',
  bash: '运行命令',
  present_files: '发布产物',
  calculate: '计算',
  calculator: '计算',
  grep_chunks: '检索切片',
  list_chunks: '读取切片',
  summarize_documents: '总结文档',
  summarize_document: '总结文档',
}

// 工具调用是否已结束（成功失败均算完成）。
function toolFinished(seg: ContentSegment): boolean {
  return seg.success !== undefined
}

const TOOL_TRACE_KIND: Record<string, string> = {
  search_knowledge: 'read',
  list_documents: 'read',
  read_document: 'read',
  todo_write: 'write',
  web_search: 'read',
  read_attachment: 'read',
  read_skill: 'read',
  bash: 'run',
  present_files: 'write',
}

function structuredDetail(seg: ContentSegment): string | undefined {
  if (!seg.structuredContent) return undefined
  return summarizeStructuredResult(seg.structuredContent)
}

// 从工具调用参数中提取一段简短描述，用于在步骤标题后展示「调用了什么」的具体信息
function toolArgSummary(toolName?: string, args?: Record<string, unknown>): string | null {
  if (!args) return null
  if (toolName === 'read_skill') {
    const name = args.skill_name
    return typeof name === 'string' && name ? name : null
  }
  if (toolName === 'read_attachment') {
    const fn = args.filename
    return typeof fn === 'string' && fn ? fn : null
  }
  return null
}

// 工具调用参数只在展开态展示。即使模型传入空对象也明确显示 `{}`，
// 避免把“可选参数未提供”误判为链路上参数丢失。
export function ToolCallArguments({ args }: { args?: Record<string, unknown> }) {
  return (
    <div className="space-y-1">
      <div className="text-[11px] font-medium text-muted-foreground">调用参数</div>
      <pre className="overflow-x-auto whitespace-pre-wrap break-all rounded-md border border-border/40 bg-muted/30 px-2 py-1.5 font-mono text-[11px] leading-relaxed text-foreground/80">
        {JSON.stringify(args ?? {}, null, 2)}
      </pre>
    </div>
  )
}

// 工具输出：与「调用参数」保持同一套等宽代码块排版，便于对照。
export function ToolCallOutput({ output }: { output?: string }) {
  if (!output) return null
  return (
    <div className="space-y-1">
      <div className="text-[11px] font-medium text-muted-foreground">输出</div>
      <pre className="max-h-64 overflow-auto whitespace-pre-wrap break-all rounded-md border border-border/40 bg-muted/30 px-2 py-1.5 font-mono text-[11px] leading-relaxed text-foreground/80">
        {output}
      </pre>
    </div>
  )
}

function TraceToolDetail({
  seg,
}: {
  seg: ContentSegment
}) {
  return (
    <div className="space-y-2 pt-0.5">
      <ToolCallArguments args={seg.toolArgs} />
      <ToolCallOutput output={seg.output} />
    </div>
  )
}

function firstLine(text: string): string {
  return text.split('\n', 1)[0] || ''
}

// 用户消息附件 chip 行（发送时绑定的会话文件）。展示在用户气泡上方、右对齐。
// 可预览类型（pdf/图片/txt/md/csv）点击 chip 在右侧 Artifact 面板预览（对历史会话同样有效，
// 原件从 MinIO 按会话+文件 ID 拉取）。图片附件若本会话内有客户端 blob 则内联缩略图。
function MessageAttachments({
  attachments,
  imagePreviewUrls,
  sessionId,
}: {
  attachments: MessageAttachment[]
  imagePreviewUrls: Record<string, string>
  sessionId?: string | null
}) {
  const openArtifact = useArtifactStore((s) => s.openArtifact)

  function formatSize(bytes?: number | null): string {
    if (!bytes || bytes <= 0) return ''
    if (bytes < 1024) return `${bytes}B`
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)}KB`
    return `${(bytes / 1024 / 1024).toFixed(1)}MB`
  }

  function attachmentExt(a: MessageAttachment): string {
    if (a.file_type) return a.file_type.toLowerCase()
    return a.filename.includes('.') ? a.filename.split('.').pop()!.toLowerCase() : ''
  }

  return (
    <TooltipProvider delayDuration={200}>
      <div className="flex flex-wrap justify-end gap-1.5 max-w-[75%]">
        {attachments.map((a) => {
          const isImg = isImageFilename(a.filename)
          const previewUrl = isImg ? imagePreviewUrls[a.filename] : undefined
          const sz = formatSize(a.file_size)
          const ext = attachmentExt(a)
          // 有会话上下文 + 支持的类型 → 点击 chip 在 Artifact 面板预览（历史会话亦可）
          const canArtifact = !!sessionId && isPreviewable(ext)
          const onPreview = canArtifact
            ? () =>
                openArtifact({
                  id: a.file_id,
                  filename: a.filename,
                  fileType: ext,
                  source: 'session-file',
                  sessionId: sessionId!,
                })
            : undefined
          return (
            <Tooltip key={a.file_id}>
              <TooltipTrigger asChild>
                <div
                  className={cn(
                    'inline-flex items-center gap-1.5 h-8 pl-1.5 pr-2 rounded-lg border border-border bg-card text-xs text-foreground max-w-[15em] transition-colors hover:border-primary/40',
                    onPreview && 'cursor-pointer'
                  )}
                  onClick={() => onPreview?.()}
                >
                  {previewUrl ? (
                    <span className="h-6 w-6 shrink-0 rounded-md overflow-hidden ring-1 ring-border">
                      <img src={previewUrl} alt="" className="h-full w-full object-cover" />
                    </span>
                  ) : (
                    <span className="h-6 w-6 shrink-0 flex items-center justify-center">
                      <FileTypeIcon fileName={a.filename} className="h-3.5 w-3.5" />
                    </span>
                  )}
                  <span className="truncate font-medium">{a.filename}</span>
                </div>
              </TooltipTrigger>
              <TooltipContent side="top" className="max-w-xs p-2">
                {previewUrl && (
                  <img src={previewUrl} alt="" className="mb-1.5 max-h-40 w-auto rounded-md object-contain" />
                )}
                <div className="font-medium break-all leading-snug">{a.filename}</div>
                {sz && <div className="mt-0.5 text-xs text-muted-foreground">{sz}</div>}
                {onPreview && <div className="mt-0.5 text-xs text-muted-foreground">点击预览</div>}
              </TooltipContent>
            </Tooltip>
          )
        })}
      </div>
    </TooltipProvider>
  )
}

export default MessageBubble
