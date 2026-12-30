import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState, type ReactNode } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { PasswordInput } from '@/components/ui/password-input'
import { Badge } from '@/components/ui/badge'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Checkbox } from '@/components/motion/checkbox'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import {
  DropdownMenu,
  DropdownMenuCheckboxItem,
  DropdownMenuContent,
  DropdownMenuLabel,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { ContextMenu, ContextMenuContent, ContextMenuItem, ContextMenuTrigger } from '@/components/ui/context-menu'
import { Toaster } from '@/components/ui/sonner'
import { toast } from '@/components/motion/animated-toast-stack'

describe('beUI UI migration contracts', () => {
  it('keeps native form submit semantics for Button', () => {
    const onSubmit = vi.fn((event: React.FormEvent) => event.preventDefault())

    render(
      <form onSubmit={onSubmit}>
        <Button>保存</Button>
      </form>,
    )

    return userEvent.click(screen.getByRole('button', { name: '保存' })).then(() => {
      expect(onSubmit).toHaveBeenCalledTimes(1)
    })
  })

  it('exposes the DOM ChangeEvent contract on Input', async () => {
    const onChange = vi.fn()
    render(<Input aria-label="名称" defaultValue="" onChange={onChange} />)

    await userEvent.type(screen.getByRole('textbox', { name: '名称' }), 'abc')

    expect(onChange).toHaveBeenCalled()
    expect(onChange.mock.calls[onChange.mock.calls.length - 1]?.[0].target.value).toBe('abc')
  })

  it('renders icons inside the beUI Input slots', () => {
    render(
      <Input
        aria-label="搜索"
        leftIcon={<span data-testid="input-left-icon">搜</span>}
        rightIcon={<span data-testid="input-right-icon">清</span>}
      />,
    )

    expect(screen.getByTestId('input-left-icon')).toBeInTheDocument()
    expect(screen.getByTestId('input-right-icon')).toBeInTheDocument()
  })

  it('toggles password visibility while preserving the input value', async () => {
    render(<PasswordInput aria-label="密码" defaultValue="secret" />)
    const input = screen.getByLabelText('密码') as HTMLInputElement

    expect(input.type).toBe('password')
    await userEvent.click(screen.getByRole('button', { name: '显示口令' }))

    expect(input.type).toBe('text')
    expect(input.value).toBe('secret')
  })

  it('renders beUI status badges and animated checkboxes', async () => {
    const { rerender } = render(<Badge variant="destructive">失败</Badge>)
    expect(screen.getByText('失败')).toBeInTheDocument()

    const Wrapper = () => {
      const [checked, setChecked] = useState(false)
      return (
        <Checkbox
          checked={checked}
          onCheckedChange={setChecked}
          label="启用服务"
        />
      )
    }
    rerender(<Wrapper />)
    const checkbox = screen.getByRole('checkbox', { name: '启用服务' })
    await userEvent.click(checkbox)
    expect(checkbox).toHaveAttribute('aria-checked', 'true')
  })

  it('renders badge icons and labels in one row through the beUI icon prop', () => {
    render(
      <Badge variant="outline" icon={<span data-testid="badge-icon">图</span>} showIcon>
        内置
      </Badge>,
    )

    expect(screen.getByTestId('badge-icon')).toBeInTheDocument()
    expect(screen.getByText('内置')).toBeInTheDocument()
  })

  it('switches controlled beUI tabs and exposes tab semantics', async () => {
    const Wrapper = () => {
      const [value, setValue] = useState('all')
      return (
        <Tabs value={value} onValueChange={setValue} variant="segment">
          <TabsList>
            <TabsTrigger value="all">全部</TabsTrigger>
            <TabsTrigger value="mine">我的</TabsTrigger>
          </TabsList>
        </Tabs>
      )
    }

    render(<Wrapper />)
    const all = screen.getByRole('tab', { name: '全部' })
    const mine = screen.getByRole('tab', { name: '我的' })
    expect(all).toHaveAttribute('aria-selected', 'true')

    await userEvent.click(mine)
    expect(mine).toHaveAttribute('aria-selected', 'true')
    expect(all).toHaveAttribute('aria-selected', 'false')
  })

  it('adapter keeps controlled Dialog open state and semantic labels', async () => {
    const onOpenChange = vi.fn()
    render(
      <Dialog open onOpenChange={onOpenChange}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>确认操作</DialogTitle>
            <DialogDescription>这是一个测试对话框。</DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button type="button">关闭</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>,
    )

    await waitFor(() => {
      expect(screen.getByRole('dialog', { name: '确认操作' })).toHaveAccessibleDescription('这是一个测试对话框。')
    })
    await userEvent.click(screen.getByRole('button', { name: '关闭对话框' }))
    expect(onOpenChange).toHaveBeenCalledWith(false)
  })

  it('preserves primitive children of non-title dialog content', () => {
    const StringChildrenProbe = ({ children }: { children: ReactNode }) => (
      <div data-testid="string-children-probe">
        {typeof children === 'string' ? children : 'children-should-stay-string'}
      </div>
    )

    render(
      <Dialog open>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>切片预览</DialogTitle>
          </DialogHeader>
          <StringChildrenProbe>切片正文</StringChildrenProbe>
        </DialogContent>
      </Dialog>,
    )

    expect(screen.getByTestId('string-children-probe')).toHaveTextContent('切片正文')
  })

  it('keeps multi-select dropdown items open after toggling', async () => {
    const Wrapper = () => {
      const [checked, setChecked] = useState<string[]>([])
      return (
        <DropdownMenu>
          <DropdownMenuTrigger>
            <button type="button">选择知识库</button>
          </DropdownMenuTrigger>
          <DropdownMenuContent>
            <DropdownMenuLabel>知识库</DropdownMenuLabel>
            <DropdownMenuCheckboxItem
              checked={checked.includes('a')}
              closeOnSelect={false}
              onCheckedChange={() => setChecked((value) => value.includes('a') ? value : [...value, 'a'])}
            >
              文档库 A
            </DropdownMenuCheckboxItem>
          </DropdownMenuContent>
        </DropdownMenu>
      )
    }

    render(<Wrapper />)
    await userEvent.click(screen.getByRole('button', { name: '选择知识库' }))
    const item = await screen.findByRole('menuitemcheckbox', { name: '文档库 A' })
    await userEvent.click(item)

    expect(item).toHaveAttribute('aria-checked', 'true')
    expect(screen.getByRole('menuitemcheckbox', { name: '文档库 A' })).toBeInTheDocument()
  })

  it('renders beUI toast stack through the sonner-compatible facade', async () => {
    render(<Toaster position="top-center" />)
    act(() => toast.success('保存成功'))

    expect(await screen.findByRole('region', { name: '通知' })).toHaveTextContent('保存成功')
  })

  it('opens the context menu when a custom component wraps the trigger subtree', async () => {
    const CustomCard = ({ label }: { label: string }) => (
      <div data-testid="custom-card" className="rounded border p-4">{label}</div>
    )

    render(
      <ContextMenu>
        <ContextMenuTrigger>
          <CustomCard label="自定义文件卡片" />
        </ContextMenuTrigger>
        <ContextMenuContent>
          <ContextMenuItem onClick={() => {}}>复制文件名</ContextMenuItem>
        </ContextMenuContent>
      </ContextMenu>,
    )

    await userEvent.pointer({ keys: '[MouseRight]', target: screen.getByTestId('custom-card') })
    expect(await screen.findByRole('menuitem', { name: '复制文件名' })).toBeInTheDocument()
  })
})
