import { forwardRef, type ChangeEvent, type InputHTMLAttributes, type ReactNode } from "react"
import { Input as BeuiInput } from "@/components/motion/input"
import { cn } from "@/lib/utils"

type InputProps = Omit<InputHTMLAttributes<HTMLInputElement>, "onChange" | "value" | "defaultValue"> & {
  value?: string | number | readonly string[]
  defaultValue?: string | number | readonly string[]
  onChange?: (event: ChangeEvent<HTMLInputElement>) => void
  leftIcon?: ReactNode
  rightIcon?: ReactNode
}

function splitClassName(className?: string) {
  const root: string[] = []
  const field: string[] = []
  const input: string[] = []
  const tokens = className?.split(/\s+/).filter(Boolean) ?? []
  const fieldPrefix = /^(?:p[trblxy]?-|h-|rounded(?:-|$)|border(?:-|$)|bg-|hover:|focus-|disabled:|file:|overflow-)/
  const inputPrefix = /^(?:pl-|pr-|px-|py-|pt-|pb-|text-|font-|leading-|placeholder:|outline-|ring-)/
  for (const token of tokens) {
    if (fieldPrefix.test(token)) field.push(token)
    else if (inputPrefix.test(token)) input.push(token)
    else root.push(token)
  }
  return { root: root.join(" "), field: field.join(" "), input: input.join(" ") }
}

/**
 * Compatibility wrapper over beUI's Input. The repository's forms use the DOM
 * ChangeEvent contract, while beUI's native API emits the next string value.
 */
const Input = forwardRef<HTMLInputElement, InputProps>(
  ({ className, onChange, value, defaultValue, leftIcon, rightIcon, ...props }, ref) => {
    const classes = splitClassName(className)
    return (
      <BeuiInput
      {...props}
      label={undefined}
      ref={ref}
      leftIcon={leftIcon}
      rightIcon={rightIcon}
      value={value == null ? undefined : String(value)}
      defaultValue={defaultValue == null ? undefined : String(defaultValue)}
      className={cn("w-full", classes.root)}
      classNames={{
        field: cn("h-10 rounded-xl border-input bg-background", classes.field),
        input: cn("text-sm", classes.input),
      }}
      onChange={(next) => {
        onChange?.({
          target: { value: next, name: props.name },
          currentTarget: { value: next, name: props.name },
        } as ChangeEvent<HTMLInputElement>)
      }}
      />
    )
  }
)
Input.displayName = "Input"

export { Input }
