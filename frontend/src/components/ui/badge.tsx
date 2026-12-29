import type { ComponentProps, ReactNode } from "react"
import { AnimatedBadge, type AnimatedBadgeStatus } from "@/components/motion/animated-badge"
import { cn } from "@/lib/utils"

interface BadgeProps extends Omit<ComponentProps<"span">, "onDragStart" | "onDragEnd" | "onDrag" | "onAnimationStart" | "onAnimationEnd" | "onTransitionEnd"> {
  variant?: "default" | "secondary" | "destructive" | "outline"
  icon?: ReactNode
  showIcon?: boolean
}

const VARIANT_STATUS: Record<NonNullable<BadgeProps["variant"]>, AnimatedBadgeStatus> = {
  default: "info",
  secondary: "neutral",
  destructive: "danger",
  outline: "neutral",
}

function Badge({ className, variant = "default", icon, showIcon = true, ...props }: BadgeProps) {
  const hasCustomTone = /\b(bg-|text-|border-)/.test(className ?? "")
  return (
    <AnimatedBadge
      {...(props as Omit<ComponentProps<"span">, "onDragStart" | "onDragEnd" | "onDrag" | "onAnimationStart" | "onAnimationEnd" | "onTransitionEnd">)}
      size="sm"
      status={VARIANT_STATUS[variant]}
      icon={icon}
      showIcon={showIcon && Boolean(icon)}
      className={cn("h-5 px-2 text-[11px] leading-none", hasCustomTone && "bg-transparent", className)}
    />
  )
}

export { Badge }
