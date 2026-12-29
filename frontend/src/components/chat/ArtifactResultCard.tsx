import { ArtifactCard, artifactCardModel } from '@/components/chat/ArtifactCard'
import type { StructuredToolContent } from '@/lib/structuredResult'

export function ArtifactResultCard({ content }: { content: StructuredToolContent }) {
  return <ArtifactCard model={artifactCardModel({ success: true, structuredContent: content })} />
}
