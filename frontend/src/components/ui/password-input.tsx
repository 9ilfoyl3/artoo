import { forwardRef, useEffect, useState, type ChangeEvent, type InputHTMLAttributes } from 'react'
import { Eye, EyeOff } from 'lucide-react'
import { Input as BeuiInput } from '@/components/motion/input'
import { cn } from '@/lib/utils'

/**
 * 带"小眼睛"显隐切换的口令输入框。
 *
 * 用法与原生 <Input type="password" /> 完全一致（透传所有 input 属性），
 * 仅在右侧叠加一个明文/密文切换按钮。默认密文。
 * 注意：`type` 由本组件内部托管（明文 text / 密文 password），不接受外部传入 type。
 */
type PasswordInputProps = Omit<InputHTMLAttributes<HTMLInputElement>, 'type' | 'value' | 'defaultValue'> & {
  value?: string | number | readonly string[]
  defaultValue?: string | number | readonly string[]
}

const PasswordInput = forwardRef<HTMLInputElement, PasswordInputProps>(
  ({ className, disabled, value, defaultValue, ...props }, ref) => {
    const [visible, setVisible] = useState(false)
    const [currentValue, setCurrentValue] = useState(() => {
      if (value !== undefined && value !== null) return String(value)
      if (defaultValue !== undefined && defaultValue !== null) return String(defaultValue)
      return ''
    })
    const controlled = value !== undefined

    useEffect(() => {
      if (controlled) setCurrentValue(value == null ? '' : String(value))
    }, [controlled, value])
    // 框内有内容时才显示“小眼睛”。
    // 编辑场景下密钥明文不会回传（仅以 placeholder 提示已设置），此时框为空，
    // 显隐切换无内容可切，露出按钮反而让人误以为“点了没反应”。
    const hasValue = currentValue.length > 0
    const tokens = className?.split(/\s+/).filter(Boolean) ?? []
    const rootClasses = tokens.filter((token) => /^(?:m[trblxy]|w|min-w|max-w|self)-/.test(token))
    const fieldClasses = tokens.filter((token) => /^(?:h|rounded|border|bg|overflow)-/.test(token))
    const inputClasses = tokens.filter((token) => /^(?:text|font|leading|placeholder|outline|ring)-/.test(token))
    return (
      <BeuiInput
        {...props}
        label={undefined}
        ref={ref}
        type={visible ? 'text' : 'password'}
        disabled={disabled}
        value={currentValue}
        className={cn('w-full', rootClasses)}
        classNames={{
          field: cn('h-10 rounded-xl border-input bg-background', fieldClasses),
          input: cn('pr-11 text-sm', inputClasses),
        }}
        onChange={((next: string) => {
          if (!controlled) setCurrentValue(next)
          props.onChange?.({
            target: { value: next, name: props.name },
            currentTarget: { value: next, name: props.name },
          } as ChangeEvent<HTMLInputElement>)
        }) as never}
        rightIcon={hasValue ? (
          <button
            type="button"
            tabIndex={-1}
            onClick={() => setVisible((v) => !v)}
            disabled={disabled}
            aria-label={visible ? '隐藏口令' : '显示口令'}
            title={visible ? '隐藏口令' : '显示口令'}
            className="pointer-events-auto text-muted-foreground transition-colors hover:text-foreground disabled:cursor-not-allowed disabled:opacity-50"
          >
            {visible ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
          </button>
        ) : undefined}
      />
    )
  }
)
PasswordInput.displayName = 'PasswordInput'

export { PasswordInput }
