import { describe, expect, it, vi, afterEach } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import SessionArtifactsPanel from './SessionArtifactsPanel'
import { artifactApi } from '@/lib/api'

afterEach(() => {
  vi.restoreAllMocks()
})

describe('SessionArtifactsPanel', () => {
  it('loads and renders the session artifact list with download actions', async () => {
    const list = vi.spyOn(artifactApi, 'list').mockResolvedValue([
      {
        id: 'a1',
        session_id: 's1',
        name: '民事判决书.docx',
        kind: 'docx',
        version: 2,
        size: 24576,
        mime_type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
      },
    ])

    const { container } = render(
      <SessionArtifactsPanel open sessionId="s1" onCollapse={vi.fn()} />
    )

    const download = await screen.findByRole('button', { name: '下载 民事判决书.docx' })
    expect(download).toBeInTheDocument()
    expect(screen.queryByText('DOCX · 24 KB')).toBeNull()
    expect(container.querySelector('[data-slot="session-artifact-item"]')).not.toBeNull()
    expect(container.querySelector('[data-file-type="Word"]')).not.toBeNull()
    expect(container.querySelector('#session-artifacts-panel')?.className).toContain(
      'bg-background'
    )
    await waitFor(() => expect(list).toHaveBeenCalledWith('s1'))
  })

  it('shows an empty state when the session has no artifacts', async () => {
    vi.spyOn(artifactApi, 'list').mockResolvedValue([])

    render(<SessionArtifactsPanel open sessionId="s1" onCollapse={vi.fn()} />)

    expect(await screen.findByText('暂无产物')).toBeInTheDocument()
  })

  it('hides the panel content from assistive tech and pointer events when closed', async () => {
    const list = vi.spyOn(artifactApi, 'list')
    const { container } = render(
      <SessionArtifactsPanel open={false} sessionId="s1" onCollapse={vi.fn()} />
    )

    const aside = container.querySelector('#session-artifacts-panel')
    expect(aside?.getAttribute('aria-hidden')).toBe('true')
    expect(aside?.hasAttribute('inert')).toBe(true)
    expect(list).not.toHaveBeenCalled()
  })
})
