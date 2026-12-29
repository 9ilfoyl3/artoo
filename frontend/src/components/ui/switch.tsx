import { Switch as BeuiSwitch } from "@/components/motion/switch"

interface SwitchProps {
  checked?: boolean
  onCheckedChange?: (checked: boolean) => void
  disabled?: boolean
  className?: string
  id?: string
}

const Switch = ({ checked = false, onCheckedChange, disabled = false, className, id }: SwitchProps) => (
    <BeuiSwitch
      checked={checked}
      onCheckedChange={onCheckedChange ?? (() => {})}
      disabled={disabled}
      className={className}
      id={id}
    />
)
Switch.displayName = "Switch"

export { Switch }
