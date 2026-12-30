import { useRef, useState } from 'react'
import { Bot, ChevronDown, Paperclip, Sparkles } from 'lucide-react'
import { motion, useReducedMotion } from 'motion/react'
import { PromptInput, type PromptAction, type PromptModel } from '@/components/agents/prompt-input'
import { ContextMeter } from '@/components/agents/context-meter'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuTrigger,
} from '@/components/motion/dropdown-menu'
import { SPRING_SWAP } from '@/lib/ease'
import KbSelectionList from '@/components/chat/KbSelectionList'
import KbSelector from '@/components/chat/KbSelector'
import ComposerSnowfall from '@/components/chat/ComposerSnowfall'
import SessionFileList, { type PendingSessionFile } from '@/components/chat/SessionFileList'
import TaskList, { type TaskListItem } from '@/components/chat/TaskList'
import type { AgentPresetItem, AvailableSkillItem, SessionFileResponse } from '@/lib/api'

/** 会话上传支持的文件类型（与后端 _ALLOWED_EXTENSIONS 一致）。 */
const UPLOAD_ACCEPT = '.pdf,.doc,.docx,.xls,.xlsx,.pptx,.csv,.txt,.md,.jpg,.jpeg,.png,.mp3,.wav,.m4a,.flac,.ogg'
const UPLOAD_ACCEPT_LABEL = 'pdf、doc、docx、xls、xlsx、pptx、csv、txt、md、jpg、jpeg、png、mp3、wav、m4a、flac、ogg'

const CONTEXT_METER_LABELS = {
  trigger: '上下文占用 {percent}%，已用 {used} / {limit} tokens',
  collapse: '收起上下文明细',
  tokens: '/ {limit} tokens',
  free: '剩余可用',
  warning: '接近上下文上限，建议压缩对话。',
  danger: '上下文即将用满，较早的消息可能被丢弃。',
  warningReached: '上下文占用达到 {percent}%',
}

const contextTokenFormat = new Intl.NumberFormat('zh-CN', {
  notation: 'compact',
  maximumFractionDigits: 1,
})

interface KnowledgeBaseItem {
  id: string
  name: string
  owner_user_id?: string | null
  visibility?: string | null
}

interface LLMConfigItem {
  id: string
  name: string
  provider: string
  base_url: string
  model: string
  is_default: boolean
}

interface ChatInputProps {
  input: string
  isStreaming: boolean
  selectedKbIds: string[]
  selectedModel: string
  selectedModelName: string
  selectedPreset: string
  contextUsage: { current: number; max: number }
  knowledgeBases: KnowledgeBaseItem[]
  llmConfigs: LLMConfigItem[]
  agentPresets: AgentPresetItem[]
  onInputChange: (value: string) => void
  onSend: (query?: string) => void
  onStop?: () => void
  onToggleKb: (kbId: string) => void
  onModelChange: (value: string) => void
  onPresetChange: (value: string) => void
  centered?: boolean
  sessionFiles?: SessionFileResponse[]
  pendingSessionFiles?: PendingSessionFile[]
  canUploadSessionFile?: boolean
  onUploadSessionFiles?: (files: File[]) => void
  onRemoveSessionFile?: (fileId: string) => void
  onCancelPendingSessionFile?: (localId: string) => void
  onDismissPendingSessionFile?: (localId: string) => void
  sessionImagePreviewUrls?: Record<string, string>
  sessionId?: string | null
  todos?: TaskListItem[]
  skills?: AvailableSkillItem[]
}

function getClipboardFiles(data: DataTransfer): File[] {
  const files = Array.from(data.files ?? [])
  if (files.length > 0) return files
  return Array.from(data.items ?? []).flatMap((item) => {
    if (item.kind !== 'file') return []
    const file = item.getAsFile()
    return file ? [file] : []
  })
}

function clipboardHasPlainText(data: DataTransfer): boolean {
  return (
    Array.from(data.types ?? []).includes('text/plain') ||
    Boolean(data.getData?.('text/plain'))
  )
}

function ChatInput({
  input,
  isStreaming,
  selectedKbIds,
  selectedModel,
  selectedModelName,
  selectedPreset,
  contextUsage,
  knowledgeBases,
  llmConfigs,
  agentPresets,
  onInputChange,
  onSend,
  onStop,
  onToggleKb,
  onModelChange,
  onPresetChange,
  centered = false,
  sessionFiles = [],
  pendingSessionFiles = [],
  canUploadSessionFile = false,
  onUploadSessionFiles,
  onRemoveSessionFile,
  onCancelPendingSessionFile,
  onDismissPendingSessionFile,
  sessionImagePreviewUrls = {},
  sessionId = null,
  todos = [],
  skills = [],
}: ChatInputProps) {
  const fileInputRef = useRef<HTMLInputElement>(null)
  const reduce = useReducedMotion() ?? false
  const [presetOpen, setPresetOpen] = useState(false)
  const currentPreset = agentPresets.find((preset) => preset.id === selectedPreset)

  function handleFileInputChange(e: React.ChangeEvent<HTMLInputElement>) {
    const files = e.target.files
    if (files && files.length > 0 && onUploadSessionFiles) {
      onUploadSessionFiles(Array.from(files))
    }
    if (e.target) e.target.value = ''
  }

  function handlePaste(e: React.ClipboardEvent<HTMLDivElement>) {
    const files = getClipboardFiles(e.clipboardData)
    if (files.length === 0) return
    // 有文本时保留浏览器默认粘贴，让截图旁附带的说明文字也能进入输入框。
    if (!clipboardHasPlainText(e.clipboardData)) e.preventDefault()
    if (!canUploadSessionFile || isStreaming || !onUploadSessionFiles) return
    onUploadSessionFiles(files)
  }

  const models: PromptModel[] = llmConfigs.map((config) => ({
    value: config.id,
    label: config.name,
  }))

  const actions: PromptAction[] = [
    {
      value: 'upload',
      label: '上传会话文件',
      description: canUploadSessionFile
        ? `支持：${UPLOAD_ACCEPT_LABEL}`
        : '请先开始一个会话再上传文件',
      icon: <Paperclip />,
      disabled: !canUploadSessionFile || isStreaming,
    },
  ]

  const commands = skills.map((skill) => ({
    value: `skill:${skill.slug}`,
    label: skill.name,
    description: skill.description,
    icon: <Sparkles />,
  }))
  const placeholder = centered
    ? '今天想让 Artoo 帮你做点什么？直接输入，或敲 / 挑一个技能…'
    : '继续聊聊吧，按 Enter 发送，或输入 / 挑一个技能…'

  const fileListSlot = (
    <div className="mb-2.5 flex flex-col gap-2">
      <KbSelectionList
        knowledgeBases={knowledgeBases}
        selectedKbIds={selectedKbIds}
        onRemove={onToggleKb}
      />
      <SessionFileList
        files={sessionFiles}
        pending={pendingSessionFiles}
        onRemove={(id) => onRemoveSessionFile?.(id)}
        onCancelPending={(id) => onCancelPendingSessionFile?.(id)}
        onDismissPending={(id) => onDismissPendingSessionFile?.(id)}
        imagePreviewUrls={sessionImagePreviewUrls}
        sessionId={sessionId}
      />
    </div>
  )

  const presetSelector = (
    <DropdownMenu open={presetOpen} onOpenChange={setPresetOpen}>
      <DropdownMenuTrigger disabled={agentPresets.length === 0}>
        <button
          type="button"
          aria-label="选择智能体"
          className="inline-flex h-8 min-w-0 max-w-52 cursor-pointer items-center gap-1.5 rounded-xl px-3 text-sm text-muted-foreground outline-none transition-colors hover:bg-foreground/[0.06] hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring data-[state=open]:bg-foreground/[0.06] data-[state=open]:text-foreground disabled:pointer-events-none disabled:opacity-50"
        >
          <span aria-hidden="true" className="flex size-4 shrink-0 items-center justify-center">
            <Bot className="size-3.5" />
          </span>
          <span className="min-w-0 truncate">{currentPreset?.name ?? '智能体'}</span>
          <motion.span
            aria-hidden="true"
            animate={{ rotate: presetOpen ? 180 : 0 }}
            transition={reduce ? { duration: 0 } : SPRING_SWAP}
            className="flex size-4 shrink-0 items-center justify-center"
          >
            <ChevronDown className="size-4" />
          </motion.span>
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent side="top" align="start" sideOffset={8} className="w-56">
        <DropdownMenuRadioGroup value={selectedPreset} onValueChange={onPresetChange}>
          {agentPresets.map((preset) => (
            <DropdownMenuRadioItem
              key={preset.id}
              value={preset.id}
              closeOnSelect
              textValue={preset.name}
            >
              <span className="min-w-0 truncate">{preset.name}</span>
            </DropdownMenuRadioItem>
          ))}
        </DropdownMenuRadioGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  )

  const leadingAction = (
    <>
      <KbSelector
        knowledgeBases={knowledgeBases}
        selectedKbIds={selectedKbIds}
        onToggle={onToggleKb}
      />
      {presetSelector}
    </>
  )

  const trailingAction =
    contextUsage.max > 0 ? (
      <ContextMeter
        segments={[{ key: 'conversation', label: '对话', tokens: contextUsage.current }]}
        limit={contextUsage.max}
        side="top"
        align="end"
        formatTokens={(tokens) => contextTokenFormat.format(tokens)}
        labels={CONTEXT_METER_LABELS}
      />
    ) : null

  const composer = (
    <div className="relative" onPaste={handlePaste}>
      {fileListSlot}
      <div className="relative">
        <PromptInput
          value={input}
          onValueChange={onInputChange}
          models={models}
          model={selectedModel}
          onModelChange={onModelChange}
          commands={commands}
          actions={actions}
          onAction={(action) => {
            if (action === 'upload') fileInputRef.current?.click()
          }}
          leadingAction={leadingAction}
          trailingAction={trailingAction}
          loading={isStreaming}
          onSubmit={(value) => onSend(value)}
          onStop={onStop}
          minRows={centered ? 3 : 2}
          maxRows={centered ? 7 : 5}
          placeholder={placeholder}
          aria-label={placeholder}
          labels={{
            addToPrompt: '添加文件',
            chooseModel: selectedModelName || '模型',
            send: '发送',
            stop: '停止输出',
            placeholder,
          }}
          className="!bg-card shadow-sm"
        />
        <ComposerSnowfall centered={centered} />
      </div>
      <input
        ref={fileInputRef}
        type="file"
        multiple
        accept={UPLOAD_ACCEPT}
        className="hidden"
        onChange={handleFileInputChange}
      />
    </div>
  )

  if (centered) {
    return (
      <div className="w-full">
        <TaskList todos={todos} />
        {composer}
      </div>
    )
  }

  return (
    <div className="absolute bottom-0 left-0 right-0 p-4 bg-linear-to-t from-background via-background to-transparent pt-10 pointer-events-none">
      <div className="max-w-[56rem] mx-auto pointer-events-auto">
        <TaskList todos={todos} />
        {composer}
      </div>
    </div>
  )
}

export default ChatInput
