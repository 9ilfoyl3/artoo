import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type KeyboardEvent,
  type PointerEvent,
} from 'react'

export type ResizableSidebarSide = 'left' | 'right'

export interface UseResizableSidebarOptions {
  initialWidth: number
  maxWidth: number
  /** Dragging (or stepping with the keyboard) below this width collapses the sidebar. */
  collapseWidth: number
  /** Which side of the viewport the sidebar is attached to; dragging away from it grows the sidebar. */
  side: ResizableSidebarSide
  /** Enable only while the sidebar is expanded. */
  enabled: boolean
  onCollapse: () => void
}

interface DragState {
  pointerId: number
  startX: number
  startWidth: number
}

export interface ResolveResizedWidthOptions {
  side: ResizableSidebarSide
  startWidth: number
  deltaX: number
  maxWidth: number
  collapseWidth: number
}

/**
 * Width after dragging `deltaX` px. Returns null when the gesture crosses
 * below the collapse threshold, telling the caller to close the sidebar.
 */
export function resolveResizedWidth({
  side,
  startWidth,
  deltaX,
  maxWidth,
  collapseWidth,
}: ResolveResizedWidthOptions): number | null {
  const next = side === 'left' ? startWidth + deltaX : startWidth - deltaX
  if (next < collapseWidth) return null
  return Math.min(maxWidth, next)
}

export function useResizableSidebar({
  initialWidth,
  maxWidth,
  collapseWidth,
  side,
  enabled,
  onCollapse,
}: UseResizableSidebarOptions) {
  const [width, setWidth] = useState(() =>
    Math.min(Math.max(initialWidth, collapseWidth), maxWidth),
  )
  const [dragging, setDragging] = useState(false)
  const dragRef = useRef<DragState | null>(null)
  const restoreRef = useRef<{ cursor: string; userSelect: string } | null>(null)

  const stopDragging = useCallback(() => {
    dragRef.current = null
    setDragging(false)
    if (restoreRef.current) {
      document.body.style.cursor = restoreRef.current.cursor
      document.body.style.userSelect = restoreRef.current.userSelect
      restoreRef.current = null
    }
  }, [])

  useEffect(() => stopDragging, [stopDragging])

  const onPointerDown = (event: PointerEvent<HTMLElement>) => {
    if (!enabled || event.button !== 0) return
    event.preventDefault()
    event.currentTarget.setPointerCapture?.(event.pointerId)
    dragRef.current = {
      pointerId: event.pointerId,
      startX: event.clientX,
      startWidth: width,
    }
    restoreRef.current = {
      cursor: document.body.style.cursor,
      userSelect: document.body.style.userSelect,
    }
    document.body.style.cursor = 'col-resize'
    document.body.style.userSelect = 'none'
    setDragging(true)
  }

  const onPointerMove = (event: PointerEvent<HTMLElement>) => {
    const drag = dragRef.current
    if (!drag || drag.pointerId !== event.pointerId) return
    const next = resolveResizedWidth({
      side,
      startWidth: drag.startWidth,
      deltaX: event.clientX - drag.startX,
      maxWidth,
      collapseWidth,
    })
    if (next === null) {
      // Restore the width the gesture started from so reopening feels stable.
      setWidth(Math.min(maxWidth, Math.max(collapseWidth, drag.startWidth)))
      stopDragging()
      onCollapse()
      return
    }
    setWidth(next)
  }

  const onPointerEnd = (event: PointerEvent<HTMLElement>) => {
    const drag = dragRef.current
    if (drag && drag.pointerId !== event.pointerId) return
    stopDragging()
  }

  const onKeyDown = (event: KeyboardEvent<HTMLElement>) => {
    if (!enabled) return
    if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return
    event.preventDefault()
    const step = event.shiftKey ? 48 : 16
    const direction = event.key === 'ArrowRight' ? 1 : -1
    const next = resolveResizedWidth({
      side,
      startWidth: width,
      deltaX: direction * step,
      maxWidth,
      collapseWidth,
    })
    if (next === null) {
      stopDragging()
      onCollapse()
      return
    }
    setWidth(next)
  }

  return {
    width,
    dragging,
    handleProps: {
      onPointerDown,
      onPointerMove,
      onPointerUp: onPointerEnd,
      onPointerCancel: onPointerEnd,
      onLostPointerCapture: () => {
        if (dragRef.current) stopDragging()
      },
      onKeyDown,
    },
  }
}
