import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { AgentActivity, type AgentActivityItem } from './index'

function item(id: string, detail: string): AgentActivityItem {
  return {
    id,
    type: 'trace',
    kind: 'run',
    label: '已运行命令',
    detail,
    status: 'running',
    children: <div>DETAIL {id}</div>,
  }
}

describe('AgentActivity trace row toggle while working', () => {
  it('can expand and collapse a trace row during working', async () => {
    const user = userEvent.setup()
    const items = [item('tool-1', 'python3 -V')]
    const { rerender } = render(
      <AgentActivity items={items} contentType="trace" status="working" duration={0} collapseOnComplete maxHeight={320} />
    )
    const row = screen.getByRole('button', { name: /已运行命令/ })
    await user.click(row)
    expect(row).toHaveAttribute('aria-expanded', 'true')
    // stream another item
    rerender(
      <AgentActivity items={[...items, item('tool-2', 'python3 -c print')]} contentType="trace" status="working" duration={0} collapseOnComplete maxHeight={320} />
    )
    const rowAgain = screen.getAllByRole('button', { name: /已运行命令/ })[0]
    expect(rowAgain).toHaveAttribute('aria-expanded', 'true')
    await user.click(rowAgain)
    expect(rowAgain).toHaveAttribute('aria-expanded', 'false')
  })

  it('lets the working trace panel collapse and stay collapsed across stream updates', async () => {
    const user = userEvent.setup()
    const items = [item('tool-1', 'python3 -V')]
    const labels = { workingTrace: '正在执行…' }
    const { container, rerender } = render(
      <AgentActivity
        items={items}
        contentType="trace"
        status="working"
        duration={0}
        collapseOnComplete
        maxHeight={320}
        labels={labels}
      />
    )
    const trigger = () => container.querySelector('button[aria-expanded]') as HTMLButtonElement
    expect(trigger().getAttribute('aria-expanded')).toBe('true')

    await user.click(trigger())
    expect(trigger().getAttribute('aria-expanded')).toBe('false')

    rerender(
      <AgentActivity
        items={[...items, item('tool-2', 'python3 -c print')]}
        contentType="trace"
        status="working"
        duration={0}
        collapseOnComplete
        maxHeight={320}
        labels={labels}
      />
    )
    expect(trigger().getAttribute('aria-expanded')).toBe('false')

    await user.click(trigger())
    expect(trigger().getAttribute('aria-expanded')).toBe('true')
  })

  it('still auto-collapses when a working trace completes', () => {
    const items = [item('tool-1', 'python3 -V')]
    const labels = { workingTrace: '正在执行…', traceSummary: '{toolCalls}，{messages}' }
    const { container, rerender } = render(
      <AgentActivity
        items={items}
        contentType="trace"
        status="working"
        duration={0}
        collapseOnComplete
        maxHeight={320}
        labels={labels}
      />
    )
    const trigger = () => container.querySelector('button[aria-expanded]') as HTMLButtonElement
    expect(trigger().getAttribute('aria-expanded')).toBe('true')

    rerender(
      <AgentActivity
        items={items}
        contentType="trace"
        status="complete"
        duration={1}
        collapseOnComplete
        maxHeight={320}
        labels={labels}
      />
    )
    expect(trigger().getAttribute('aria-expanded')).toBe('false')
  })
})
