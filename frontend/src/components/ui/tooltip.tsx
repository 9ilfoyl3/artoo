import { cn } from "@/lib/utils"
import {
  Tooltip as BeuiTooltip,
  TooltipContent as BeuiTooltipContent,
  TooltipProvider as BeuiTooltipProvider,
  TooltipTrigger as BeuiTooltipTrigger,
} from "@/components/motion/tooltip"

const TooltipProvider = ({
  delayDuration,
  skipDelayDuration,
  children,
}: {
  delayDuration?: number
  skipDelayDuration?: number
  children: React.ReactNode
}) => (
  <BeuiTooltipProvider delay={delayDuration} skipDelay={skipDelayDuration}>
    {children}
  </BeuiTooltipProvider>
)

const Tooltip = BeuiTooltip
const TooltipTrigger = BeuiTooltipTrigger

const TooltipContent = ({
  children,
  className,
  sideOffset,
  side,
  align,
  ...props
}: {
  children?: React.ReactNode
  className?: string
  sideOffset?: number
  side?: "top" | "right" | "bottom" | "left"
  align?: "start" | "center" | "end"
  collisionPadding?: number
  [key: string]: unknown
}) => (
  <BeuiTooltipContent
    {...props}
    side={side}
    align={align}
    sideOffset={sideOffset}
    className={cn("rounded-lg border border-border bg-popover px-3 py-2 text-xs text-popover-foreground shadow-lg", className)}
  >
    {children}
  </BeuiTooltipContent>
)

export { Tooltip, TooltipTrigger, TooltipContent, TooltipProvider }
