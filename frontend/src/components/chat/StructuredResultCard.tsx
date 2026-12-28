import { getStructuredResultRenderer } from '@/components/chat/structuredResultRegistry'
import type { StructuredToolContent } from '@/lib/structuredResult'

interface StructuredResultCardProps {
  content: StructuredToolContent
  toolName: string
  success?: boolean
}

function StructuredResultFallback({
  content,
}: {
  content: StructuredToolContent
}) {
  let formatted = 'null'
  try {
    formatted = JSON.stringify(content.data, null, 2) ?? 'null'
  } catch {
    formatted = '[unserializable data]'
  }

  return (
    <div className="space-y-1.5">
      <div className="font-mono text-[10px] text-muted-foreground">{content.kind}</div>
      {content.feedback && (
        <div className="text-[11px] text-muted-foreground">
          {content.feedback.status}
          {content.feedback.message ? `: ${content.feedback.message}` : ''}
        </div>
      )}
      <pre className="max-h-80 overflow-auto whitespace-pre-wrap break-words rounded-md border border-border/50 bg-muted/30 p-2 text-[11px] leading-relaxed text-foreground/80">
        {formatted}
      </pre>
    </div>
  )
}

export function StructuredResultCard({
  content,
  toolName,
  success,
}: StructuredResultCardProps) {
  const renderer = getStructuredResultRenderer(content.kind)
  if (!renderer) {
    return <StructuredResultFallback content={content} />
  }

  const Renderer = renderer.Component
  return <Renderer content={content} toolName={toolName} success={success} />
}

import { registerStructuredResultRenderer } from '@/components/chat/structuredResultRegistry'
import { ArtifactResultCard } from '@/components/chat/ArtifactResultCard'
registerStructuredResultRenderer('artifact_published', {
  Component: ({ content }) => <ArtifactResultCard content={content} />,
  summarize: (content) => `已发布产物 · ${(content.data as { name?: string })?.name ?? ''}`,
})
