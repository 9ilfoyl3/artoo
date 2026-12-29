import { useEffect, useRef, useState, type CSSProperties } from 'react'
import { cn } from '@/lib/utils'

const MARQUEE_SPEED_PX_PER_SEC = 80

interface MarqueeTextProps {
  text: string
  className?: string
}

/**
 * 单行文本：默认用省略号截断；溢出且悬浮时滚动到末尾，再回滚到开头（像 Codex
 * 的文本滚动效果），循环展示完整内容。
 */
export function MarqueeText({ text, className }: MarqueeTextProps) {
  const containerRef = useRef<HTMLDivElement>(null)
  const measureRef = useRef<HTMLSpanElement>(null)
  const [distance, setDistance] = useState(0)
  const [active, setActive] = useState(false)
  const [duration, setDuration] = useState(6)

  useEffect(() => {
    const container = containerRef.current
    const measure = measureRef.current
    if (!container || !measure) return
    const update = () => {
      const textWidth = measure.getBoundingClientRect().width
      const nextDistance = Math.max(0, Math.ceil(textWidth - container.clientWidth))
      setDistance(nextDistance > 1 ? nextDistance : 0)
      if (nextDistance > 1) {
        // 关键帧中往返各占 42% 时长（首尾与折返处停顿）。
        const travel = nextDistance * 2
        setDuration(Math.max(1.2, travel / (MARQUEE_SPEED_PX_PER_SEC * 0.84)))
      }
    }
    update()
    const observer = new ResizeObserver(update)
    observer.observe(container)
    observer.observe(measure)
    return () => observer.disconnect()
  }, [text])

  const running = distance > 0 && active

  return (
    <div
      ref={containerRef}
      className={cn('relative overflow-hidden', className)}
      onMouseEnter={() => setActive(true)}
      onMouseLeave={() => setActive(false)}
    >
      <span
        ref={measureRef}
        aria-hidden="true"
        className="pointer-events-none invisible absolute left-0 top-0 whitespace-nowrap"
      >
        {text}
      </span>
      {running ? (
        <span
          style={
            {
              '--marquee-distance': `${distance}px`,
              '--marquee-duration': `${duration}s`,
            } as CSSProperties
          }
          className="artifact-marquee-running block w-max whitespace-nowrap"
        >
          {text}
        </span>
      ) : (
        <span className="block truncate">{text}</span>
      )}
    </div>
  )
}
