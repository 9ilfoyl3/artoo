import { useEffect, useState } from 'react'
import { LoaderCircle, RefreshCw } from 'lucide-react'
import { toast } from '@/components/motion/animated-toast-stack'
import { MarqueeText } from '@/components/chat/MarqueeText'
import { SidebarResizeHandle } from '@/components/ui/sidebar-resize-handle'
import { artifactApi, type SessionArtifact } from '@/lib/api'
import { saveArtifactFile } from '@/lib/downloadArtifact'
import { FileTypeIcon } from '@/lib/fileTypeIcon'
import { useResizableSidebar } from '@/lib/hooks/use-resizable-sidebar'
import { cn } from '@/lib/utils'

const PANEL_INITIAL_WIDTH = 288
const PANEL_MAX_WIDTH = 480
const PANEL_COLLAPSE_WIDTH = 160

interface SessionArtifactsPanelProps {
  open: boolean
  sessionId: string | null
  /** 流式结束时变化，面板打开时会重新拉取最新产物列表。 */
  refreshKey?: string | number
  onCollapse: () => void
}

function SessionArtifactsPanel({ open, sessionId, refreshKey, onCollapse }: SessionArtifactsPanelProps) {
  const {
    width: panelWidth,
    dragging: panelDragging,
    handleProps: resizeHandleProps,
  } = useResizableSidebar({
    initialWidth: PANEL_INITIAL_WIDTH,
    maxWidth: PANEL_MAX_WIDTH,
    collapseWidth: PANEL_COLLAPSE_WIDTH,
    side: 'right',
    enabled: open,
    onCollapse,
  })
  const [artifacts, setArtifacts] = useState<SessionArtifact[]>([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [reloadToken, setReloadToken] = useState(0)
  const [downloading, setDownloading] = useState<string | null>(null)

  useEffect(() => {
    setArtifacts([])
    setError(null)
    setLoading(false)
  }, [sessionId])

  useEffect(() => {
    if (!open || !sessionId) return
    let cancelled = false
    setLoading(true)
    setError(null)
    artifactApi
      .list(sessionId)
      .then((list) => {
        if (!cancelled) setArtifacts(list)
      })
      .catch((e) => {
        if (!cancelled) setError(e instanceof Error ? e.message : '加载失败')
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [open, sessionId, refreshKey, reloadToken])

  async function download(artifact: SessionArtifact) {
    setDownloading(artifact.id)
    try {
      await saveArtifactFile({
        artifactId: artifact.id,
        version: artifact.version ?? 1,
        name: artifact.name,
      })
    } catch (e) {
      toast.error(e instanceof Error ? e.message : '下载产物失败')
    } finally {
      setDownloading(null)
    }
  }

  return (
    <aside
      id="session-artifacts-panel"
      aria-label="会话产物"
      aria-hidden={!open}
      {...(!open ? ({ inert: '' } as Record<string, unknown>) : { inert: undefined })}
      className={cn(
        'relative h-full shrink-0 overflow-hidden bg-background',
        open && 'border-l border-border',
        !panelDragging && 'transition-[width] duration-200 ease-in-out',
      )}
      style={{ width: open ? panelWidth : 0 }}
    >
      {open ? (
        <SidebarResizeHandle
          edge="left"
          dragging={panelDragging}
          label="调整产物侧栏宽度"
          value={panelWidth}
          max={PANEL_MAX_WIDTH}
          {...resizeHandleProps}
        />
      ) : null}
      {/* 固定宽度内层：收起时不被压缩，宽度动画期间内容不重排。 */}
      <div
        className={cn(
          'h-full flex flex-col transition-opacity duration-200',
          open ? 'opacity-100' : 'pointer-events-none opacity-0',
        )}
        style={{ width: panelWidth }}
      >
        <div className="flex h-12 shrink-0 items-center px-4 pr-12">
          <span className="truncate text-sm font-semibold text-foreground">产物</span>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto px-2 pb-3">
          {loading && artifacts.length === 0 ? (
            <div className="flex items-center gap-2 px-2 py-1.5 text-[13px] text-muted-foreground">
              <LoaderCircle aria-hidden="true" className="size-4 animate-spin" />
              加载中…
            </div>
          ) : error ? (
            <div className="px-2 py-1.5 text-[13px]">
              <p className="text-destructive">{error}</p>
              <button
                type="button"
                onClick={() => setReloadToken((token) => token + 1)}
                className="mt-1 inline-flex items-center gap-1 text-muted-foreground underline-offset-2 transition-colors hover:text-foreground hover:underline cursor-pointer"
              >
                <RefreshCw aria-hidden="true" className="size-3" />
                重试
              </button>
            </div>
          ) : artifacts.length === 0 ? (
            <p className="px-2 py-1.5 text-[13px] text-muted-foreground">暂无产物</p>
          ) : (
            <div className="space-y-0.5">
              {artifacts.map((artifact) => {
                const isDownloading = downloading === artifact.id
                return (
                  <button
                    key={artifact.id}
                    type="button"
                    data-slot="session-artifact-item"
                    aria-label={`下载 ${artifact.name}`}
                    disabled={isDownloading}
                    onClick={() => download(artifact)}
                    className="artifact-row group flex w-full items-center gap-2.5 rounded-lg px-2 py-1.5 text-left text-[13px] text-muted-foreground outline-none transition-colors hover:bg-muted/60 hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring disabled:pointer-events-none cursor-pointer"
                  >
                    <FileTypeIcon
                      fileName={artifact.name}
                      mimeType={artifact.mime_type}
                      className="size-4"
                    />
                    <MarqueeText text={artifact.name} className="min-w-0 flex-1" />
                    {isDownloading ? (
                      <LoaderCircle
                        aria-hidden="true"
                        className="size-3.5 shrink-0 animate-spin"
                      />
                    ) : null}
                  </button>
                )
              })}
            </div>
          )}
        </div>
      </div>
    </aside>
  )
}

export default SessionArtifactsPanel
