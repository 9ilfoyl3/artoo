import { useState } from 'react'
import { AlertCircle, Download, LoaderCircle } from 'lucide-react'
import { toast } from '@/components/motion/animated-toast-stack'
import { saveArtifactFile } from '@/lib/downloadArtifact'
import { FileTypeIcon } from '@/lib/fileTypeIcon'
import type { StructuredToolContent } from '@/lib/structuredResult'

export interface ArtifactCardItem {
  artifactId: string
  version: number
  name: string
  size?: number
  mimeType?: string
  /** Per-item state when several tool calls are merged into one card. */
  status?: 'running' | 'complete' | 'failed'
  error?: string
}

export interface ArtifactCardModel {
  items: ArtifactCardItem[]
  status: 'running' | 'complete' | 'failed'
  error?: string
}

function basename(path: string): string {
  const normalized = path.replace(/\\/g, '/')
  return normalized.split('/').filter(Boolean).pop() ?? normalized
}

function artifactFileExtension(name: string): string {
  const index = name.lastIndexOf('.')
  return index > 0 ? name.slice(index + 1).toLowerCase() : ''
}

function artifactSizeLabel(bytes?: number | null): string | null {
  if (typeof bytes !== 'number' || !Number.isFinite(bytes) || bytes <= 0) return null
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(bytes < 10 * 1024 ? 1 : 0)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

function recordsFromStructuredContent(
  content: StructuredToolContent | undefined,
): Record<string, unknown>[] {
  if (!content || content.kind !== 'artifact_published') return []
  const data = content.data as { artifacts?: unknown } | Record<string, unknown> | null
  if (!data || typeof data !== 'object') return []
  const list = Array.isArray((data as { artifacts?: unknown }).artifacts)
    ? ((data as { artifacts: unknown[] }).artifacts ?? [])
    : [data]
  return list.filter(
    (record): record is Record<string, unknown> =>
      Boolean(record) && typeof record === 'object' && !Array.isArray(record),
  )
}

export function artifactCardModel(seg: {
  toolArgs?: Record<string, unknown>
  success?: boolean
  structuredContent?: StructuredToolContent
  output?: string
}): ArtifactCardModel {
  const records = recordsFromStructuredContent(seg.structuredContent)
  const toItem = (record: Record<string, unknown>): ArtifactCardItem => ({
    artifactId: String(record.artifact_id ?? ''),
    version: Number(record.version ?? 1),
    name: String(record.name ?? 'artifact'),
    size: typeof record.size === 'number' ? record.size : undefined,
    mimeType: typeof record.mime_type === 'string' ? record.mime_type : undefined,
  })

  if (seg.success === false) {
    const items = records.map((record) => ({
      ...toItem(record),
      status: 'failed' as const,
      error: seg.output,
    }))
    return { items, status: 'failed', error: seg.output }
  }
  if (records.length > 0) {
    const items = records.map((record) => ({
      ...toItem(record),
      status: 'complete' as const,
    }))
    return { items, status: 'complete' }
  }
  if (seg.success === undefined) {
    // 仍在发布：先用调用参数里的路径占位，等 tool_result 返回真实产物记录。
    const paths = Array.isArray(seg.toolArgs?.paths) ? seg.toolArgs.paths : []
    const pending = paths
      .filter((path): path is string => typeof path === 'string' && path.length > 0)
      .map((path) => ({
        artifactId: '',
        version: 1,
        name: basename(path),
        status: 'running' as const,
      }))
    return { items: pending, status: 'running' }
  }
  return { items: [], status: 'complete' }
}

/** Merge every artifact-publishing call in a message into one card at the end. */
export function artifactCardModelFromSegments(
  segments: Array<Parameters<typeof artifactCardModel>[0]>,
): ArtifactCardModel | null {
  const items: ArtifactCardItem[] = []
  let error: string | undefined
  let hasRunning = false
  let hasFailed = false

  for (const seg of segments) {
    const model = artifactCardModel(seg)
    if (model.error && !error) error = model.error
    if (model.status === 'running') hasRunning = true
    if (model.status === 'failed') hasFailed = true
    for (const item of model.items) {
      items.push({
        ...item,
        status: item.status ?? model.status,
        error: item.error ?? model.error,
      })
    }
  }

  if (items.length === 0) {
    return error ? { items: [], status: 'failed', error } : null
  }
  return {
    items,
    status: hasRunning ? 'running' : hasFailed ? 'failed' : 'complete',
    error,
  }
}

export function ArtifactCard({ model }: { model: ArtifactCardModel }) {
  const [downloading, setDownloading] = useState<string | null>(null)
  if (model.status === 'complete' && model.items.length === 0) return null

  async function download(item: ArtifactCardItem) {
    if (!item.artifactId) return
    setDownloading(item.artifactId)
    try {
      await saveArtifactFile(item)
    } catch (e) {
      toast.error(e instanceof Error ? e.message : '下载产物失败')
    } finally {
      setDownloading(null)
    }
  }

  return (
    <div
      data-slot="artifact-card"
      data-state={model.status}
      className="w-full max-w-md space-y-1 rounded-2xl border border-border/70 bg-card p-2 shadow-[0_1px_2px_rgb(0_0_0/0.03)]"
    >
      {model.items.length === 0 && model.status === 'running' ? (
        <div className="flex items-center gap-3 px-2 py-2">
          <span className="flex size-10 shrink-0 items-center justify-center">
            <FileTypeIcon className="size-8" />
          </span>
          <span className="min-w-0 flex-1 text-sm text-muted-foreground">正在发布文件…</span>
          <LoaderCircle aria-hidden="true" className="mr-1 size-4 shrink-0 animate-spin text-muted-foreground" />
        </div>
      ) : null}

      {model.items.map((item, index) => {
        const ext = artifactFileExtension(item.name).toUpperCase()
        const size = artifactSizeLabel(item.size)
        const rowStatus = item.status ?? model.status
        const meta =
          rowStatus === 'running'
            ? '正在生成…'
            : rowStatus === 'failed'
              ? '发布失败'
              : [ext, size].filter(Boolean).join(' · ')
        const pendingDownload = downloading === item.artifactId && Boolean(item.artifactId)

        return (
          <div key={`${item.artifactId || item.name}-${index}`}>
            <div className="flex items-center gap-3 rounded-xl px-2 py-2">
              <span className="flex size-10 shrink-0 items-center justify-center">
                <FileTypeIcon fileName={item.name} mimeType={item.mimeType} className="size-8" />
              </span>
              <span className="min-w-0 flex-1">
                <span className="block truncate text-sm font-medium text-foreground" title={item.name}>
                  {item.name}
                </span>
                {meta ? (
                  <span className="mt-0.5 block truncate text-xs text-muted-foreground">{meta}</span>
                ) : null}
              </span>

              {rowStatus === 'running' ? (
                <LoaderCircle
                  aria-hidden="true"
                  className="mr-1 size-4 shrink-0 animate-spin text-muted-foreground"
                />
              ) : null}
              {rowStatus === 'failed' ? (
                <AlertCircle aria-hidden="true" className="mr-1 size-4 shrink-0 text-destructive" />
              ) : null}
              {rowStatus === 'complete' && item.artifactId ? (
                <button
                  type="button"
                  disabled={pendingDownload}
                  aria-label={`下载 ${item.name}`}
                  onClick={() => download(item)}
                  className="inline-flex h-8 shrink-0 items-center gap-1.5 rounded-xl border border-border/70 bg-background px-2.5 text-xs font-medium text-foreground outline-none transition-colors hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring disabled:pointer-events-none disabled:opacity-60"
                >
                  <Download aria-hidden="true" className="size-3.5" />
                  {pendingDownload ? '下载中' : '下载'}
                </button>
              ) : null}
            </div>
            {item.error ? (
              <p className="px-2 pb-1 text-xs text-destructive">{item.error}</p>
            ) : null}
          </div>
        )
      })}

      {model.status === 'failed' && model.error && model.items.length === 0 ? (
        <p className="px-2 pb-1 text-xs text-destructive">{model.error}</p>
      ) : null}
    </div>
  )
}
