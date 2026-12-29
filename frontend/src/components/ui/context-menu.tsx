import type { ComponentProps } from "react"
import {
  ContextMenu as BeuiContextMenu,
  ContextMenuCheckboxItem,
  ContextMenuContent,
  ContextMenuItem as BeuiContextMenuItem,
  ContextMenuLabel,
  ContextMenuRadioItem,
  ContextMenuSeparator,
  ContextMenuShortcut,
  ContextMenuTrigger,
} from "@/components/motion/context-menu"

const ContextMenu = BeuiContextMenu

const ContextMenuItem = ({
  onClick,
  destructive,
  ...props
}: ComponentProps<typeof BeuiContextMenuItem> & {
  onClick?: () => void
  destructive?: boolean
}) => (
  <BeuiContextMenuItem
    {...props}
    tone={destructive ? "destructive" : props.tone}
    onSelect={() => onClick?.()}
  />
)

export {
  ContextMenu,
  ContextMenuTrigger,
  ContextMenuContent,
  ContextMenuItem,
  ContextMenuCheckboxItem,
  ContextMenuRadioItem,
  ContextMenuLabel,
  ContextMenuSeparator,
  ContextMenuShortcut,
}
