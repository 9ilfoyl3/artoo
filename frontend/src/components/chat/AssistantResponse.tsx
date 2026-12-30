import { useCallback, useEffect, useMemo, useRef, useState, type ComponentProps, type ReactNode } from 'react'
import {
  Streamdown,
  type Components,
  type LinkSafetyConfig,
  type UrlTransform,
} from 'streamdown'
import rehypeSanitize, { defaultSchema } from 'rehype-sanitize'
import { cjk } from '@streamdown/cjk'
import { StreamingResponse, type StreamingResponseStatus } from '@/components/agents/streaming-response'
import type { CitationItem } from '@/components/agents/citations'
import { copyToClipboard } from '@/lib/clipboard'
import { cn } from '@/lib/utils'

const STREAM_PLUGINS = { cjk }
const STREAM_LINK_SAFETY: LinkSafetyConfig = { enabled: false }
const STREAM_REHYPE_PLUGINS = [[rehypeSanitize, defaultSchema]] as never
const STREAM_ALLOWED_PROTOCOLS = new Set(['http:', 'https:', 'mailto:', 'tel:'])
const STREAM_ANIMATION = {
  animation: 'blurIn',
  sep: 'word',
  duration: 300,
  stagger: 20,
  easing: 'ease-out',
} as const

const RESPONSE_LABELS = {
  copy: '复制',
  copied: '已复制',
  retry: '重试',
  helpful: '有帮助',
  notHelpful: '没有帮助',
  source: '{count} 个来源',
  sources: '{count} 个来源',
}

export interface AssistantResponseProps {
  content: string
  status: StreamingResponseStatus
  streaming: boolean
  sources: CitationItem[]
  sourcePrefix: string
  /** Rendered inside the response body, immediately before the action row. */
  contentFooter?: ReactNode
  showFeedback?: boolean
  /** Hide the copy/retry/feedback action row (used for interleaved segments). */
  showActions?: boolean
  feedback?: 'up' | 'down' | null
  onFeedbackChange?: (feedback: 'up' | 'down' | null) => void
  onRetry?: () => void
}

function citationLink(href: string | undefined, sourcePrefix: string) {
  return !!href && href.startsWith(`#${sourcePrefix}-ref-`)
}

function safeUrlTransform(url: string, key: string) {
  const value = url.trim()
  if (key === 'href') {
    if (value.startsWith('#') || value.startsWith('/')) return value
    try {
      const parsed = new URL(value, window.location.origin)
      return STREAM_ALLOWED_PROTOCOLS.has(parsed.protocol) ? value : null
    } catch {
      return null
    }
  }
  return value
}

function linkifyCitationMarkers(markdown: string, sourcePrefix: string, sourceCount: number) {
  if (sourceCount === 0) return markdown

  let fence: string | null = null
  return markdown
    .split('\n')
    .map((line) => {
      const trimmed = line.trimStart()
      if (trimmed.startsWith('```') || trimmed.startsWith('~~~')) {
        const marker = trimmed.slice(0, 3)
        fence = fence === marker ? null : fence ?? marker
        return line
      }
      if (fence) return line

      return line.replace(/(`+[^`]*`+)|\[(\d+)\](?!\()/g, (match, code, rawIndex) => {
        if (code) return code
        const index = Number(rawIndex)
        if (!Number.isInteger(index) || index < 1 || index > sourceCount) return match
        return `[${index}](#${sourcePrefix}-ref-${index})`
      })
    })
    .join('\n')
}

function MarkdownLink({
  href,
  children,
  className,
  sourcePrefix,
  onCitationClick,
  ...props
}: ComponentProps<'a'> & {
  sourcePrefix: string
  onCitationClick: (href: string) => void
}) {
  const isCitation = citationLink(href, sourcePrefix)
  const external = typeof href === 'string' && /^(https?:|mailto:)/i.test(href)

  return (
    <a
      {...props}
      href={href}
      target={external ? '_blank' : undefined}
      rel={external ? 'noopener noreferrer' : undefined}
      onClick={(event) => {
        props.onClick?.(event)
        if (isCitation && href) {
          event.preventDefault()
          onCitationClick(href)
        }
      }}
      className={cn(
        isCitation
          ? 'mx-0.5 inline-flex min-w-4 -translate-y-0.5 items-center justify-center rounded-full bg-foreground/[0.07] px-1 py-0.5 text-[11px] font-medium leading-none text-muted-foreground no-underline transition-colors hover:bg-foreground/[0.12] hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring'
          : 'font-medium text-primary underline underline-offset-4 decoration-primary/35 transition-colors hover:text-primary/80 hover:decoration-primary',
        className,
      )}
    >
      {children}
    </a>
  )
}

export function AssistantResponse({
  content,
  status,
  streaming,
  sources,
  sourcePrefix,
  contentFooter,
  showFeedback = false,
  showActions = true,
  feedback = null,
  onFeedbackChange,
  onRetry,
}: AssistantResponseProps) {
  const [sourcesOpen, setSourcesOpen] = useState(false)
  const bodyRef = useRef<HTMLDivElement>(null)
  const sourceCount = sources.length
  // Keep the link transformer stable across token updates so Streamdown does
  // not rebuild its block cache for unrelated reasons.
  const urlTransform: UrlTransform = useCallback((url, key) => safeUrlTransform(url, key), [])
  const renderedContent = useMemo(
    () => linkifyCitationMarkers(content, sourcePrefix, sourceCount),
    [content, sourceCount, sourcePrefix],
  )
  const onCitationClick = useCallback((href: string) => {
    setSourcesOpen(true)
    const id = href.startsWith('#') ? href.slice(1) : href
    window.setTimeout(() => {
      document.getElementById(id)?.scrollIntoView?.({ block: 'nearest' })
    }, 0)
  }, [])

  useEffect(() => {
    const root = bodyRef.current
    if (!root) return
    const onClick = (event: MouseEvent) => {
      const link = (event.target as Element | null)?.closest?.('a')
      const href = link?.getAttribute('href')
      if (link && root.contains(link) && citationLink(href ?? undefined, sourcePrefix)) {
        event.preventDefault()
        onCitationClick(href ?? '')
      }
    }
    root.addEventListener('click', onClick)
    return () => root.removeEventListener('click', onClick)
  }, [onCitationClick, sourcePrefix])

  const components = useMemo<Components>(
    () => ({
      a: (props) => {
        const { node: _node, ...linkProps } = props
        return (
          <MarkdownLink
            {...(linkProps as ComponentProps<'a'>)}
            sourcePrefix={sourcePrefix}
            onCitationClick={onCitationClick}
          />
        )
      },
    }),
    [onCitationClick, sourcePrefix],
  )

  const canCopy = status !== 'error' && Boolean(content)

  return (
    <StreamingResponse
      status={status}
      copyText={canCopy ? content : undefined}
      onCopy={
        canCopy
          ? async () => {
              const ok = await copyToClipboard(content)
              if (!ok) throw new Error('复制失败')
            }
          : undefined
      }
      onRetry={onRetry}
      sources={sources}
      sourcesOpen={sourcesOpen}
      onSourcesOpenChange={setSourcesOpen}
      sourceIdPrefix={sourcePrefix}
      feedback={showFeedback ? feedback : null}
      onFeedbackChange={showFeedback ? onFeedbackChange : undefined}
      showFeedback={showFeedback}
      showActions={showActions}
      labels={RESPONSE_LABELS}
      className="py-3 text-sm leading-relaxed [&_[data-streamdown='link']]:font-medium [&_[data-streamdown='link']]:text-primary [&_[data-streamdown='link']]:underline [&_[data-streamdown='link']]:underline-offset-4"
      contentClassName="prose prose-sm max-w-none dark:prose-invert [&_p]:mb-2 [&_p:last-child]:mb-0"
    >
      <div ref={bodyRef}>
        {content ? (
          <Streamdown
            mode={streaming ? 'streaming' : 'static'}
            plugins={STREAM_PLUGINS}
            isAnimating={streaming}
            animated={STREAM_ANIMATION}
            linkSafety={STREAM_LINK_SAFETY}
            components={components}
            rehypePlugins={STREAM_REHYPE_PLUGINS}
            urlTransform={urlTransform}
          >
            {renderedContent}
          </Streamdown>
        ) : null}
      </div>
      {contentFooter ? <div className="mt-3">{contentFooter}</div> : null}
    </StreamingResponse>
  )
}
