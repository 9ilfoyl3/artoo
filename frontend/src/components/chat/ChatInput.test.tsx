import { createEvent, fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'
import ChatInput from './ChatInput'
import { AuthProvider } from '@/lib/auth-context'

function renderInput(props: React.ComponentProps<typeof ChatInput>) {
  return render(
    <MemoryRouter>
      <AuthProvider>
        <ChatInput {...props} />
      </AuthProvider>
    </MemoryRouter>
  )
}

function baseProps(overrides: Partial<React.ComponentProps<typeof ChatInput>> = {}) {
  return {
    input: '你好',
    isStreaming: false,
    selectedKbIds: [],
    selectedModel: 'model-1',
    selectedModelName: '模型一',
    selectedPreset: '',
    contextUsage: { current: 0, max: 0 },
    knowledgeBases: [],
    llmConfigs: [
      {
        id: 'model-1',
        name: '模型一',
        provider: 'openai',
        base_url: 'https://example.com',
        model: 'gpt',
        is_default: true,
      },
    ],
    agentPresets: [],
    onInputChange: vi.fn(),
    onSend: vi.fn(),
    onStop: vi.fn(),
    onToggleKb: vi.fn(),
    onModelChange: vi.fn(),
    onPresetChange: vi.fn(),
    ...overrides,
  }
}

describe('ChatInput PromptInput integration', () => {
  it('submits the trimmed prompt received from PromptInput', async () => {
    const user = userEvent.setup()
    const onSend = vi.fn()
    renderInput(baseProps({ onSend }))

    await user.click(screen.getByRole('button', { name: '发送' }))

    expect(onSend).toHaveBeenCalledWith('你好')
  })

  it('swaps send for stop while streaming and keeps the upload entry', () => {
    renderInput(baseProps({ isStreaming: true, canUploadSessionFile: false }))

    expect(screen.getByRole('button', { name: '停止输出' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '添加文件' })).toBeInTheDocument()
  })

  it('keeps the upload action disabled until a session can accept files', async () => {
    const user = userEvent.setup()
    const onUploadSessionFiles = vi.fn()
    renderInput(
      baseProps({
        input: '你好',
        canUploadSessionFile: false,
        onUploadSessionFiles,
      })
    )

    await user.click(screen.getByRole('button', { name: '添加文件' }))
    const upload = screen.getByRole('menuitem', { name: /上传会话文件/ })
    expect(upload).toHaveAttribute('aria-disabled', 'true')
  })

  it('uploads a pasted file without inserting it into the prompt', () => {
    const onUploadSessionFiles = vi.fn()
    renderInput(baseProps({ canUploadSessionFile: true, onUploadSessionFiles }))
    const file = new File(['image'], 'screenshot.png', { type: 'image/png' })
    const textbox = screen.getByRole('textbox')
    const event = createEvent.paste(textbox, {
      clipboardData: {
        files: [file],
        items: [],
        types: ['Files'],
        getData: vi.fn(() => ''),
      },
    })

    fireEvent(textbox, event)

    expect(onUploadSessionFiles).toHaveBeenCalledWith([file])
    expect(event.defaultPrevented).toBe(true)
  })

  it('falls back to clipboard items and uploads multiple pasted files in order', () => {
    const onUploadSessionFiles = vi.fn()
    renderInput(baseProps({ canUploadSessionFile: true, onUploadSessionFiles }))
    const first = new File(['first'], 'first.pdf', { type: 'application/pdf' })
    const second = new File(['second'], 'second.txt', { type: 'text/plain' })
    const fileItem = vi.fn(() => first)

    const textbox = screen.getByRole('textbox')
    const event = createEvent.paste(textbox, {
      clipboardData: {
        files: [],
        items: [
          { kind: 'file', type: 'application/pdf', getAsFile: fileItem },
          { kind: 'string', type: 'text/plain', getAsFile: () => second },
          { kind: 'file', type: 'application/octet-stream', getAsFile: () => null },
          { kind: 'file', type: 'text/plain', getAsFile: () => second },
        ],
        types: ['Files'],
        getData: vi.fn(() => ''),
      },
    })
    fireEvent(textbox, event)

    expect(onUploadSessionFiles).toHaveBeenCalledWith([first, second])
    expect(fileItem).toHaveBeenCalledTimes(1)
  })

  it('leaves plain text paste to the textarea', () => {
    const onUploadSessionFiles = vi.fn()
    renderInput(baseProps({ onUploadSessionFiles }))
    const textbox = screen.getByRole('textbox')
    const event = createEvent.paste(textbox, {
      clipboardData: {
        files: [],
        items: [],
        types: ['text/plain'],
        getData: vi.fn((type: string) => (type === 'text/plain' ? '普通文本' : '')),
      },
    })
    fireEvent(textbox, event)

    expect(onUploadSessionFiles).not.toHaveBeenCalled()
    expect(event.defaultPrevented).toBe(false)
  })

  it('uploads files alongside text without blocking the text paste', () => {
    const onUploadSessionFiles = vi.fn()
    renderInput(baseProps({ canUploadSessionFile: true, onUploadSessionFiles }))
    const file = new File(['image'], 'screenshot.png', { type: 'image/png' })
    const textbox = screen.getByRole('textbox')
    const event = createEvent.paste(textbox, {
      clipboardData: {
        files: [file],
        items: [],
        types: ['Files', 'text/plain'],
        getData: vi.fn((type: string) => (type === 'text/plain' ? '截图说明' : '')),
      },
    })
    fireEvent(textbox, event)

    expect(onUploadSessionFiles).toHaveBeenCalledWith([file])
    expect(event.defaultPrevented).toBe(false)
  })

  it('does not upload pasted files while streaming', () => {
    const onUploadSessionFiles = vi.fn()
    renderInput(
      baseProps({
        isStreaming: true,
        canUploadSessionFile: false,
        onUploadSessionFiles,
      })
    )
    const file = new File(['image'], 'screenshot.png', { type: 'image/png' })

    const textbox = screen.getByRole('textbox')
    const event = createEvent.paste(textbox, {
      clipboardData: {
        files: [file],
        items: [],
        types: ['Files'],
        getData: vi.fn(() => ''),
      },
    })
    fireEvent(textbox, event)

    expect(onUploadSessionFiles).not.toHaveBeenCalled()
  })

  it('places the context usage ring to the left of the model selector and keeps presets in the leading action', () => {
    renderInput(
      baseProps({
        selectedPreset: 'p1',
        agentPresets: [
          {
            id: 'p1',
            name: '智能推理',
            description: '',
            config_json: null,
            is_default: true,
            created_at: '',
            updated_at: '',
            is_shared: false,
            is_builtin: true,
            is_owner: false,
            owner_user_id: null,
            owner_username: null,
          },
        ],
        knowledgeBases: [{ id: 'kb-1', name: '案件1' }],
        selectedKbIds: ['kb-1'],
        contextUsage: { current: 50, max: 100 },
      })
    )

    const kb = screen.getByRole('button', { name: /知识库（已选 1 个）/ })
    const preset = screen.getByRole('button', { name: '选择智能体' })
    const model = screen.getByRole('button', { name: /模型一/ })

    expect(preset).toHaveTextContent('智能推理')
    expect(kb.compareDocumentPosition(model) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(preset.compareDocumentPosition(model) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

  it('inserts an enabled skill as a /skill command from the slash menu', async () => {
    function Harness() {
      const [input, setInput] = useState('')
      return (
        <ChatInput
          {...baseProps({
            input,
            onInputChange: setInput,
            skills: [
              {
                name: '合同审查',
                slug: 'contract-review',
                description: '审查合同风险',
                source: 'builtin',
                disable_model_invocation: false,
                resource_count: 0,
              },
            ],
          })}
        />
      )
    }
    const user = userEvent.setup()
    render(
      <MemoryRouter>
        <AuthProvider>
          <Harness />
        </AuthProvider>
      </MemoryRouter>
    )
    const textbox = screen.getByRole('textbox')

    await user.type(textbox, '/')
    expect(screen.getByText('合同审查')).toBeInTheDocument()
    await user.keyboard('{Enter}')

    expect(textbox).toHaveValue('/skill:contract-review ')
  })
})
