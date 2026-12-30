import { Children, isValidElement, type ReactNode } from "react"
import {
  CenterMorphModal,
  CenterMorphModalContent,
} from "@/components/motion/center-morph-modal"
import { cn } from "@/lib/utils"

const TITLE_ID = "beui-dialog-title"
const DESCRIPTION_ID = "beui-dialog-description"

function textOf(node: ReactNode): string {
  if (typeof node === "string" || typeof node === "number") return String(node)
  if (Array.isArray(node)) return node.map(textOf).join("")
  if (isValidElement<{ children?: ReactNode }>(node)) return textOf(node.props.children)
  return ""
}

function decorateChildren(children: ReactNode): ReactNode {
  let changed = false
  const mapped = Children.map(children, (child) => {
    if (!isValidElement<Record<string, unknown>>(child)) return child
    const props = child.props
    const childNodes = props.children == null
      ? undefined
      : decorateChildren(props.children as ReactNode)
    if (child.type === DialogTitle) {
      changed = true
      return (
        <DialogTitle id={(props.id as string | undefined) ?? TITLE_ID}>
          {childNodes}
        </DialogTitle>
      )
    }
    if (child.type === DialogDescription) {
      changed = true
      return (
        <DialogDescription id={(props.id as string | undefined) ?? DESCRIPTION_ID}>
          {childNodes}
        </DialogDescription>
      )
    }
    if (childNodes === undefined || childNodes === props.children) return child
    changed = true
    return <child.type {...props}>{childNodes}</child.type>
  })
  return changed ? mapped : children
}

function findTitle(node: ReactNode): string {
  let title = ""
  Children.forEach(node, (child) => {
    if (title || !isValidElement<{ children?: ReactNode }>(child)) return
    if (child.type === DialogTitle) title = textOf(child.props.children).trim()
    else title = findTitle(child.props.children)
  })
  return title
}

function hasDescription(node: ReactNode): boolean {
  let found = false
  Children.forEach(node, (child) => {
    if (found || !isValidElement<{ children?: ReactNode }>(child)) return
    if (child.type === DialogDescription) found = true
    else found = hasDescription(child.props.children)
  })
  return found
}

interface DialogProps {
  open?: boolean
  defaultOpen?: boolean
  onOpenChange?: (open: boolean) => void
  children: ReactNode
}

function Dialog({ open, defaultOpen, onOpenChange, children }: DialogProps) {
  return (
    <CenterMorphModal
      open={open}
      defaultOpen={defaultOpen}
      onOpenChange={onOpenChange}
      labels={{ close: "关闭", dismiss: "关闭对话框" }}
    >
      {children}
    </CenterMorphModal>
  )
}

interface DialogContentProps {
  children: ReactNode
  className?: string
  onOpenAutoFocus?: (event: Event) => void
  [key: string]: unknown
}

function DialogContent({ children, className, onOpenAutoFocus: _onOpenAutoFocus, ...props }: DialogContentProps) {
  const title = findTitle(children) || "对话框"
  const describedBy = hasDescription(children) ? DESCRIPTION_ID : undefined

  return (
    <CenterMorphModalContent
      ariaLabel={title}
      ariaDescribedBy={describedBy}
      closeButtonLabel="关闭"
      {...props}
      className={cn(
        "scroll-stable grid w-full max-w-lg max-h-[calc(100vh-4rem)] gap-4 overflow-y-auto p-6",
        className,
      )}
    >
      {decorateChildren(children)}
    </CenterMorphModalContent>
  )
}

function DialogHeader({ className, ...props }: React.HTMLAttributes<HTMLDivElement>) {
  return <div className={cn("flex flex-col gap-1.5 text-center sm:text-left", className)} {...props} />
}

function DialogFooter({ className, ...props }: React.HTMLAttributes<HTMLDivElement>) {
  return <div className={cn("flex flex-col-reverse gap-2 sm:flex-row sm:justify-end", className)} {...props} />
}

function DialogTitle({ className, ...props }: React.HTMLAttributes<HTMLHeadingElement>) {
  return <h2 className={cn("text-lg font-semibold leading-tight tracking-tight", className)} {...props} />
}

function DialogDescription({ className, ...props }: React.HTMLAttributes<HTMLParagraphElement>) {
  return <p className={cn("text-sm text-muted-foreground", className)} {...props} />
}

export {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogFooter,
  DialogTitle,
  DialogDescription,
}
