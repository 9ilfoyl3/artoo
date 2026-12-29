import { describe, expect, it } from 'vitest'
import { render } from '@testing-library/react'
import { AgentActivity } from './index'

const baseProps = {
  contentType: 'trace' as const,
  status: 'complete' as const,
  duration: 0,
  labels: {
    traceSummary: '{toolCalls}，{messages}',
    toolCallsOne: '{count} 次工具调用',
    toolCallsOther: '{count} 次工具调用',
    messagesOne: '{count} 条消息',
    messagesOther: '{count} 条消息',
  },
}

function summaryOf(items: Parameters<typeof AgentActivity>[0]['items']) {
  const { container } = render(<AgentActivity {...baseProps} items={items} />)
  return container.textContent ?? ''
}

describe('AgentActivity summary counts', () => {
  it('omits zero tool calls and keeps messages only', () => {
    const summary = summaryOf([
      { id: 'r1', type: 'trace', kind: 'thinking', label: 'Reasoning', detail: '先想想。' },
    ])
    expect(summary).toContain('1 条消息')
    expect(summary).not.toContain('次工具调用')
  })

  it('omits zero messages and keeps tool calls only', () => {
    const summary = summaryOf([
      { id: 't1', type: 'trace', kind: 'read', label: '已检索', status: 'complete' },
    ])
    expect(summary).toContain('1 次工具调用')
    expect(summary).not.toContain('条消息')
  })

  it('shows both when both counts are non-zero', () => {
    const summary = summaryOf([
      { id: 'r1', type: 'trace', kind: 'thinking', label: 'Reasoning', detail: '先想想。' },
      { id: 't1', type: 'trace', kind: 'read', label: '已检索', status: 'complete' },
    ])
    expect(summary).toContain('1 次工具调用')
    expect(summary).toContain('1 条消息')
  })
})
