import { artifactApi } from '@/lib/api'

export async function saveArtifactFile(item: {
  artifactId: string
  version: number
  name: string
}): Promise<void> {
  const blob = await artifactApi.download(item.artifactId, item.version)
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = item.name
  anchor.click()
  URL.revokeObjectURL(url)
}
