import { useState } from 'react'
import { Download, FileText } from 'lucide-react'
import type { StructuredToolContent } from '@/lib/structuredResult'
import { artifactApi } from '@/lib/api'

export function ArtifactResultCard({ content }: { content: StructuredToolContent }) {
  const [downloading, setDownloading] = useState<string | null>(null)
  const artifacts = Array.isArray((content.data as { artifacts?: unknown })?.artifacts)
    ? ((content.data as { artifacts: Record<string, unknown>[] }).artifacts)
    : [content.data as Record<string, unknown>]
  async function download(artifact: Record<string, unknown>) {
    const artifactId = String(artifact.artifact_id ?? '')
    if (!artifactId) return
    setDownloading(artifactId)
    try {
      const blob = await artifactApi.download(artifactId, Number(artifact.version ?? 1))
      const url = URL.createObjectURL(blob)
      const anchor = document.createElement('a')
      anchor.href = url
      anchor.download = String(artifact.name ?? 'artifact')
      anchor.click()
      URL.revokeObjectURL(url)
    } finally {
      setDownloading(null)
    }
  }
  return (
    <div className="space-y-2 rounded-md border border-border/50 bg-muted/20 p-2">
      {artifacts.map((artifact) => (
        <div key={String(artifact.artifact_id ?? artifact.name)} className="flex items-center gap-2 text-xs">
          <FileText className="h-4 w-4 text-primary" />
          <span className="min-w-0 flex-1 truncate font-medium">{String(artifact.name ?? 'artifact')}</span>
          {Boolean(artifact.artifact_id) && (
            <button
              type="button"
              disabled={downloading === String(artifact.artifact_id)}
              onClick={() => download(artifact)}
              className="inline-flex items-center gap-1 text-primary hover:underline"
            >
              <Download className="h-3.5 w-3.5" /> {downloading === String(artifact.artifact_id) ? '下载中' : '下载'}
            </button>
          )}
        </div>
      ))}
    </div>
  )
}
