import { forwardRef } from "react"
import { Button as BeuiButton, type ButtonProps as BeuiButtonProps } from "@/components/motion/button/base"
import { cn } from "@/lib/utils"

type ButtonVariant = "default" | "destructive" | "outline" | "secondary" | "ghost" | "link"
type ButtonSize = "default" | "sm" | "lg" | "icon"

type ButtonProps = Omit<BeuiButtonProps, "variant" | "size"> & {
  variant?: ButtonVariant
  size?: ButtonSize
}

const VARIANT_MAP: Record<ButtonVariant, BeuiButtonProps["variant"]> = {
  default: "primary",
  destructive: "primary",
  outline: "outline",
  secondary: "secondary",
  ghost: "ghost",
  link: "ghost",
}

const SIZE_MAP: Record<ButtonSize, BeuiButtonProps["size"]> = {
  default: "md",
  sm: "sm",
  lg: "lg",
  icon: "icon",
}

const Button = forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant = "default", size = "default", ...props }, ref) => (
    <BeuiButton
      ref={ref}
      type={props.type ?? "submit"}
      variant={VARIANT_MAP[variant]}
      size={SIZE_MAP[size]}
      className={cn(
        "inline-flex cursor-pointer items-center justify-center gap-2 whitespace-nowrap [&>svg]:pointer-events-none [&>svg]:size-4 [&>svg]:shrink-0",
        "leading-none [&_svg]:pointer-events-none [&_svg]:shrink-0",
        variant === "destructive" && "bg-destructive text-destructive-foreground hover:bg-destructive/90",
        variant === "link" && "px-0 text-primary underline-offset-4 hover:underline",
        size === "icon" && "h-8 w-8",
        className,
      )}
      {...props}
    />
  ),
)
Button.displayName = "Button"

export { Button }
