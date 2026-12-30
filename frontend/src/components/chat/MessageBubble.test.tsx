import { describe, expect, it, vi } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import MessageBubble, { ToolCallArguments, ToolCallOutput, type Message } from './MessageBubble'

describe('MessageBubble tool progress', () => {
  it('renders bounded progress on the matching tool row', () => {
    const message: Message = {
      role: 'assistant',
      content: '',
      segments: [
        {
          type: 'tool_call',
          content: 'search_knowledge',
          toolCallId: 'call-1',
          toolName: 'search_knowledge',
          progress: {
            phase: 'document',
            completed: 4,
            total: 20,
            filename: 'manual.pdf',
            elapsed_ms: 1200,
          },
        },
      ],
    }

    render(
      <MessageBubble
        message={message}
        index={0}
        isStreaming
        isLast
        expandedRefs={new Set()}
        onToggleRef={vi.fn()}
      />
    )

    expect(screen.getAllByText(/4\/20 个文档/).length).toBeGreaterThan(0)
    expect(screen.getAllByText(/manual\.pdf/).length).toBeGreaterThan(0)
  })
})

describe('MessageBubble tool-call arguments', () => {
  it('shows normalized arguments when the tool row is expanded', async () => {
    const user = userEvent.setup()
    const message: Message = {
      role: 'assistant',
      content: '',
      segments: [
        {
          type: 'tool_call',
          content: 'list_documents',
          toolCallId: 'call-1',
          toolName: 'list_documents',
          toolArgs: { page: 2, keyword: '合同' },
          success: true,
          durationMs: 12,
        },
      ],
    }

    render(
      <MessageBubble
        message={message}
        index={0}
        isStreaming={false}
        isLast={false}
        expandedRefs={new Set()}
        onToggleRef={vi.fn()}
      />
    )

    await user.click(screen.getByRole('button', { name: /次工具调用/ }))
    await user.click(screen.getByRole('button', { name: /已阅读文档清单/ }))

    expect(screen.getAllByText('调用参数').length).toBeGreaterThan(0)
    expect(screen.getAllByText(/"page": 2/).length).toBeGreaterThan(0)
    expect(screen.getAllByText(/"keyword": "合同"/).length).toBeGreaterThan(0)
  })

  it('renders an explicit empty object when optional arguments are omitted', () => {
    render(<ToolCallArguments />)

    expect(screen.getByText('调用参数')).toBeInTheDocument()
    expect(screen.getByText('{}')).toBeInTheDocument()
  })

  it('renders tool output beside arguments and hides the legacy progress bar', async () => {
    const user = userEvent.setup()
    const message: Message = {
      role: 'assistant',
      content: '',
      segments: [
        {
          type: 'tool_call',
          content: 'bash',
          toolCallId: 'call-bash',
          toolName: 'bash',
          toolArgs: { command: 'ls -la' },
          progress: { phase: 'start', completed: 0, total: 0 },
          success: true,
          durationMs: 219,
          output: 'total 0\ndrwxr-xr-x 2 root root 64 .',
        },
      ],
    }

    render(
      <MessageBubble
        message={message}
        index={0}
        isStreaming={false}
        isLast={false}
        expandedRefs={new Set()}
        onToggleRef={vi.fn()}
      />
    )

    expect(screen.queryByText(/0\/0 个文档/)).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /次工具调用/ }))
    await user.click(screen.getByRole('button', { name: /已运行命令/ }))

    expect(screen.getByText('调用参数')).toBeInTheDocument()
    expect(screen.getByText('输出')).toBeInTheDocument()
    expect(screen.getByText(/total 0/)).toBeInTheDocument()
  })

  it('omits the output section when a tool returned nothing', () => {
    render(<ToolCallOutput output="" />)
    expect(screen.queryByText('输出')).not.toBeInTheDocument()
  })
})

describe('MessageBubble LLM retry state', () => {
  it('renders provider retry and terminal error notices in stream order', () => {
    const message: Message = {
      role: 'assistant',
      content: '⚠️ 模型响应超时，已停止等待。请重试。',
      isError: true,
      segments: [
        {
          type: 'retry',
          content: '模型响应中断，正在重试（第 2/3 次）',
          retry: {
            attempt: 1,
            nextAttempt: 2,
            maxAttempts: 3,
            delayMs: 1100,
          },
          code: 'LLM_TIMEOUT',
          stage: 'tool_call_generation',
        },
        {
          type: 'error',
          content: '⚠️ 模型响应超时，已停止等待。请重试。',
          code: 'LLM_STREAM_IDLE_TIMEOUT',
          stage: 'tool_call_generation',
        },
      ],
    }

    render(
      <MessageBubble
        message={message}
        index={0}
        isStreaming={false}
        isLast
        expandedRefs={new Set()}
        onToggleRef={vi.fn()}
      />
    )

    expect(screen.getByText(/正在重试（第 2\/3 次）/)).toBeInTheDocument()
    expect(screen.getByText(/LLM_TIMEOUT · tool_call_generation/)).toBeInTheDocument()
    expect(screen.getByText(/模型响应超时，已停止等待/)).toBeInTheDocument()
    expect(screen.getByText(/LLM_STREAM_IDLE_TIMEOUT · tool_call_generation/)).toBeInTheDocument()
  })
})

describe('MessageBubble assistant response', () => {
  it('folds a completed Agent Trace by default and expands details on demand', async () => {
    const user = userEvent.setup()
    const message: Message = {
      role: 'assistant',
      content: '',
      segments: [
        {
          type: 'reasoning',
          content: '先检索相关合同条款，再对比两个版本。\n重点核对违约责任与赔偿上限。',
        },
        {
          type: 'tool_call',
          content: 'search_knowledge',
          toolCallId: 'call-1',
          toolName: 'search_knowledge',
          toolArgs: { query: '合同' },
          success: true,
        },
      ],
    }

    render(
      <MessageBubble
        message={message}
        index={0}
        isStreaming={false}
        isLast
        expandedRefs={new Set()}
        onToggleRef={vi.fn()}
      />
    )

    expect(document.querySelector('[data-content="trace"]')).toBeInTheDocument()
    const trace = document.querySelector('[data-content="trace"]')
    expect(trace).toHaveAttribute('data-state', 'closed')
    expect(screen.getByText('1 次工具调用，1 条消息')).toBeInTheDocument()
    expect(trace?.querySelector('[role="region"]')).toHaveAttribute('aria-hidden', 'true')

    await user.click(screen.getByRole('button', { name: /次工具调用/ }))
    expect(trace).toHaveAttribute('data-state', 'open')
    expect(trace?.querySelector('[role="region"]')).toHaveAttribute('aria-hidden', 'false')
    expect(screen.getByText('先检索相关合同条款，再对比两个版本。')).toBeInTheDocument()
    expect(screen.getByText('已检索')).toBeInTheDocument()
    expect(screen.queryByText('Reasoning')).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /先检索相关合同条款/ }))
    expect(screen.getByText(/重点核对违约责任与赔偿上限/)).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /次工具调用/ }))
    expect(trace).toHaveAttribute('data-state', 'closed')
  })

  it('folds legacy SSE steps into Agent Trace instead of rendering old cards', async () => {
    const user = userEvent.setup()
    const message: Message = {
      role: 'assistant',
      content: '已完成。',
      thoughts: ['需要先确认附件内容。'],
      toolCalls: [
        {
          tool_call_id: 'call-1',
          tool_name: 'read_attachment',
          status: 'success',
          duration_ms: 120,
        },
      ],
      agentSteps: [
        { step: 'read_attachment', detail: '已读取 案件清单.xlsx' },
      ],
    }

    render(
      <MessageBubble
        message={message}
        index={0}
        isStreaming={false}
        isLast
        expandedRefs={new Set()}
        onToggleRef={vi.fn()}
      />
    )

    const trace = document.querySelector('[data-content="trace"]')
    expect(trace).toBeInTheDocument()
    expect(trace).toHaveAttribute('data-state', 'closed')
    expect(screen.getByText(/2 次工具调用，1 条消息/)).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /次工具调用/ }))
    expect(screen.getByText(/需要先确认附件内容/)).toBeInTheDocument()
    expect(screen.getAllByText(/已读取附件/).length).toBeGreaterThan(0)
    expect(screen.queryByText('Thinking')).not.toBeInTheDocument()
    expect(screen.getByText('已读取 案件清单.xlsx')).toBeInTheDocument()
  })

  it('renders real external markdown links and source citations', async () => {
    const user = userEvent.setup()
    const message: Message = {
      role: 'assistant',
      content: '参考 [OpenAI](https://openai.com) 与资料 [1]。',
      references: [
        {
          doc_id: 'doc-1',
          chunk_id: 'chunk-1',
          filename: '合同.pdf',
          source_type: 'knowledge_base',
          content: '合同正文',
          child_content: '合同正文',
          score: 0.92,
        },
      ],
    }

    render(
      <MessageBubble
        message={message}
        index={0}
        isStreaming={false}
        isLast
        expandedRefs={new Set()}
        onToggleRef={vi.fn()}
      />
    )

    const external = screen.getByRole('link', { name: 'OpenAI' })
    expect(external).toHaveAttribute('href', 'https://openai.com')
    expect(external).toHaveAttribute('target', '_blank')
    expect(external).toHaveAttribute('rel', 'noopener noreferrer')

    expect(screen.getByText('合同.pdf')).toBeInTheDocument()
    await user.click(screen.getByRole('link', { name: '1' }))
    expect(screen.getByText(/相关度 0.92/)).toBeInTheDocument()
  })

  it('shows Agent Progress at the top of a streaming assistant message', () => {
    const { container } = render(
      <MessageBubble
        message={{ role: 'assistant', content: '', segments: [] }}
        index={0}
        isStreaming
        isLast
        expandedRefs={new Set()}
        onToggleRef={vi.fn()}
      />
    )

    const status = screen.getByRole('status')
    expect(status).toHaveTextContent('正在思考')
    // 进度行应是助手消息内容区的第一个子元素，且不依赖任何 SSE 事件。
    const inner = container.querySelector('.flex-1.min-w-0')!
    expect(inner.firstElementChild).toBe(status.closest('.px-4') ?? status.parentElement)
  })

  it('keeps Agent Progress at the top while tool activity is streaming', () => {
    const message: Message = {
      role: 'assistant',
      content: '',
      segments: [
        { type: 'reasoning', content: '先检索知识库。' },
        {
          type: 'tool_call',
          content: 'search_knowledge',
          toolCallId: 'call-1',
          toolName: 'search_knowledge',
          toolArgs: { query: '合同' },
        },
      ],
    }

    const { container } = render(
      <MessageBubble
        message={message}
        index={0}
        isStreaming
        isLast
        expandedRefs={new Set()}
        onToggleRef={vi.fn()}
      />
    )

    const inner = container.querySelector('.flex-1.min-w-0')!
    // 顶部进度行（同时 AgentActivity 的 working 行自身也有 role=status）
    expect(inner.firstElementChild).toHaveTextContent('正在思考')
    expect(container.querySelector('[data-content="trace"]')).toHaveAttribute('data-state', 'working')
  })

  it('interleaves text and activity blocks in SSE order', () => {
    const message: Message = {
      role: 'assistant',
      content: '',
      segments: [
        { type: 'reasoning', content: '先想一下。' },
        { type: 'text', content: '第一段正文。' },
        {
          type: 'tool_call',
          content: 'search_knowledge',
          toolCallId: 'call-1',
          toolName: 'search_knowledge',
          toolArgs: { query: '合同' },
          success: true,
        },
        { type: 'text', content: '第二段正文。' },
      ],
    }

    const { container } = render(
      <MessageBubble
        message={message}
        index={0}
        isStreaming={false}
        isLast
        expandedRefs={new Set()}
        onToggleRef={vi.fn()}
      />
    )

    // AgentStreamContent 自己的 space-y-2 容器（直接子节点是各组）
    const root = [...container.querySelectorAll('.space-y-2')].find((node) =>
      node.querySelector(':scope > [data-state]')
    )!
    const kinds = [...root.children].map((child) =>
      child.querySelector(':scope > [data-content="trace"]') ? 'activity' : 'text'
    )
    expect(kinds).toEqual(['activity', 'text', 'activity', 'text'])

    const textBlocks = [...root.children]
      .filter((child) => !child.querySelector(':scope > [data-content="trace"]'))
      .map((child) => child.textContent ?? '')
    expect(textBlocks).toHaveLength(2)
    expect(textBlocks[0]).toContain('第一段正文。')
    expect(textBlocks[1]).toContain('第二段正文。')
  })

  it('ignores whitespace-only text segments so adjacent activity stays together', () => {
    const message: Message = {
      role: 'assistant',
      content: '',
      segments: [
        { type: 'reasoning', content: '先想一下。' },
        { type: 'text', content: '\n\n' },
        {
          type: 'tool_call',
          content: 'search_knowledge',
          toolCallId: 'call-1',
          toolName: 'search_knowledge',
          toolArgs: { query: '合同' },
          success: true,
        },
        { type: 'text', content: '最终回答。' },
      ],
    }

    const { container } = render(
      <MessageBubble
        message={message}
        index={0}
        isStreaming={false}
        isLast
        expandedRefs={new Set()}
        onToggleRef={vi.fn()}
      />
    )

    const root = [...container.querySelectorAll('.space-y-2')].find((node) =>
      node.querySelector(':scope > [data-state]')
    )!
    const kinds = [...root.children].map((child) =>
      child.querySelector(':scope > [data-content="trace"]') ? 'activity' : 'text'
    )
    // 空白 text 段不产生空正文块，两段活动保持在同一块内
    expect(kinds).toEqual(['activity', 'text'])
    expect(root.children[0].textContent).toContain('已检索')
  })
})

describe('MessageBubble artifact cards', () => {
  const publishedToolCall = {
    type: 'tool_call' as const,
    content: 'present_files',
    toolCallId: 'call-artifact',
    toolName: 'present_files',
    success: true,
    structuredContent: {
      kind: 'artifact_published',
      data: {
        artifact_id: 'art-1',
        version: 1,
        name: '民事判决书（拟稿）.docx',
        size: 24576,
        mime_type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
      },
    },
  }

  it('pulls an artifact-publishing tool call out of Agent Trace into a file card', () => {
    const message: Message = { role: 'assistant', content: '', segments: [publishedToolCall] }

    const { container } = render(
      <MessageBubble
        message={message}
        index={0}
        isStreaming={false}
        isLast
        expandedRefs={new Set()}
        onToggleRef={vi.fn()}
      />
    )

    expect(container.querySelector('[data-content="trace"]')).toBeNull()
    const card = container.querySelector('[data-slot="artifact-card"]')
    expect(card?.getAttribute('data-state')).toBe('complete')
    expect(screen.getByText('民事判决书（拟稿）.docx')).toBeInTheDocument()
    expect(screen.getByText('DOCX · 24 KB')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '下载 民事判决书（拟稿）.docx' })).toBeInTheDocument()
  })

  it('renders the artifact card inside the response body, before the action row', () => {
    const message: Message = {
      role: 'assistant',
      content: '',
      segments: [
        { type: 'reasoning', content: '准备发布文件。' },
        publishedToolCall,
        { type: 'text', content: '文件已生成。' },
      ],
    }

    const { container } = render(
      <MessageBubble
        message={message}
        index={0}
        isStreaming={false}
        isLast
        expandedRefs={new Set()}
        onToggleRef={vi.fn()}
      />
    )

    const root = [...container.querySelectorAll('.space-y-2')].find((node) =>
      node.querySelector(':scope > [data-state]')
    )!
    const activityNode = root.children[0]
    const responseNode = root.children[1] as HTMLElement
    const card = within(responseNode).getByText('民事判决书（拟稿）.docx').closest(
      '[data-slot="artifact-card"]',
    )!
    const content = within(responseNode).getByText('文件已生成。')
    const copyAction = within(responseNode).getByRole('button', { name: /复制|Copy/ })

    expect(activityNode.querySelector('[data-content="trace"]')).not.toBeNull()
    expect(
      activityNode.compareDocumentPosition(responseNode) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy()
    expect(
      content.compareDocumentPosition(card) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy()
    expect(
      card.compareDocumentPosition(copyAction) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy()
  })

  it('merges every artifact-publishing call in a message into one card with all files', () => {
    const secondArtifact = {
      type: 'tool_call' as const,
      content: 'present_files',
      toolCallId: 'call-artifact-2',
      toolName: 'present_files',
      success: true,
      structuredContent: {
        kind: 'artifact_published',
        data: {
          artifacts: [
            {
              artifact_id: 'art-2',
              version: 1,
              name: '执行通知书_张某甲_四联.docx',
              size: 37888,
            },
            {
              artifact_id: 'art-3',
              version: 1,
              name: '通知书清单.pdf',
              size: 8192,
            },
          ],
        },
      },
    }
    const message: Message = {
      role: 'assistant',
      content: '',
      segments: [
        { type: 'reasoning', content: '准备发布两份文件。' },
        publishedToolCall,
        secondArtifact,
        { type: 'text', content: '两份文件都已生成。' },
      ],
    }

    const { container } = render(
      <MessageBubble
        message={message}
        index={0}
        isStreaming={false}
        isLast
        expandedRefs={new Set()}
        onToggleRef={vi.fn()}
      />
    )

    const card = container.querySelector('[data-slot="artifact-card"]')!
    expect(card.textContent).toContain('民事判决书（拟稿）.docx')
    expect(card.textContent).toContain('执行通知书_张某甲_四联.docx')
    expect(card.textContent).toContain('通知书清单.pdf')
    expect(screen.getByRole('button', { name: '下载 民事判决书（拟稿）.docx' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '下载 通知书清单.pdf' })).toBeInTheDocument()
    expect(container.querySelectorAll('[data-content="trace"]').length).toBe(1)
  })

  it('renders a pending artifact card while present_files is still running', () => {
    const message: Message = {
      role: 'assistant',
      content: '',
      segments: [
        {
          type: 'tool_call',
          content: 'present_files',
          toolCallId: 'call-running',
          toolName: 'present_files',
          toolArgs: { paths: ['outputs/报告.docx'] },
        },
      ],
    }

    const { container } = render(
      <MessageBubble
        message={message}
        index={0}
        isStreaming
        isLast
        expandedRefs={new Set()}
        onToggleRef={vi.fn()}
      />
    )

    const card = container.querySelector('[data-slot="artifact-card"]')
    expect(card?.getAttribute('data-state')).toBe('running')
    expect(screen.getByText('报告.docx')).toBeInTheDocument()
    expect(screen.getByText('正在生成…')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /下载/ })).toBeNull()
  })

  it('shows a failed artifact card without a download action', () => {
    const message: Message = {
      role: 'assistant',
      content: '',
      segments: [
        {
          type: 'tool_call',
          content: 'present_files',
          toolCallId: 'call-failed',
          toolName: 'present_files',
          toolArgs: { paths: ['../s2/outputs/report.docx'] },
          success: false,
          output: 'artifact path must belong to current session outputs',
        },
      ],
    }

    const { container } = render(
      <MessageBubble
        message={message}
        index={0}
        isStreaming={false}
        isLast
        expandedRefs={new Set()}
        onToggleRef={vi.fn()}
      />
    )

    const card = container.querySelector('[data-slot="artifact-card"]')
    expect(card?.getAttribute('data-state')).toBe('failed')
    expect(screen.getByText('文件发布失败，请重新生成或稍后重试。')).toBeInTheDocument()
    expect(
      screen.queryByText('artifact path must belong to current session outputs'),
    ).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /下载/ })).toBeNull()
  })
})
