import { RangeSlider } from "@/components/motion/range-slider"

interface SliderProps {
  value?: number[]
  defaultValue?: number[]
  onValueChange?: (value: number[]) => void
  min?: number
  max?: number
  step?: number
  disabled?: boolean
  className?: string
}

const Slider = ({
  value,
  defaultValue,
  onValueChange,
  min,
  max,
  step,
  disabled,
  className,
}: SliderProps) => (
  <RangeSlider
    value={value?.[0]}
    defaultValue={defaultValue?.[0]}
    onValueChange={(next) => onValueChange?.([next])}
    min={min}
    max={max}
    step={step}
    disabled={disabled}
    className={className}
    showTicks
  />
)
Slider.displayName = "Slider"

export { Slider }
