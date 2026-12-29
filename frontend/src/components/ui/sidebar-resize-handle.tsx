import type { HTMLAttributes } from 'react'
import { cn } from '@/lib/utils'

export interface SidebarResizeHandleProps extends HTMLAttributes<HTMLDivElement> {
  /** The edge of the sidebar the handle sits on. */
  edge: 'left' | 'right'
  dragging: boolean
  label: string
  value: number
  max: number
  /** `separator` for live resizing, `button` for the collapsed click-to-expand divider. */
  role?: 'separator' | 'button'
}

/**
 * Hairline separator for a resizable sidebar. The 6px hit area lies inside the
 * sidebar's edge (so an overflow-hidden panel can still contain it); the
 * accent line shows only on hover/focus/drag.
 */
export function SidebarResizeHandle({
  edge,
  dragging,
  label,
  value,
  max,
  role = 'separator',
  className,
  ...props
}: SidebarResizeHandleProps) {
  return (
    <div
      role={role}
      aria-orientation={role === 'separator' ? 'vertical' : undefined}
      aria-label={label}
      aria-valuenow={role === 'separator' ? Math.round(value) : undefined}
      aria-valuemin={role === 'separator' ? 0 : undefined}
      aria-valuemax={role === 'separator' ? max : undefined}
      aria-valuetext={role === 'separator' ? `${Math.round(value)}px` : undefined}
      tabIndex={0}
      data-dragging={dragging ? 'true' : undefined}
      className={cn(
        'group absolute inset-y-0 z-30 w-1.5 cursor-col-resize touch-none select-none outline-none',
        edge === 'left' ? 'left-0' : 'right-0',
        className,
      )}
      {...props}
    >
      <span
        aria-hidden="true"
        className={cn(
          'pointer-events-none absolute inset-y-0 w-[2px] transition-colors',
          edge === 'left' ? 'left-0' : 'right-0',
          dragging
            ? 'bg-primary/60'
            : 'bg-transparent group-hover:bg-primary/35 group-focus-visible:bg-primary/60',
        )}
      />
    </div>
  )
}
