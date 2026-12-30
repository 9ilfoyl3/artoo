import { render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import ScrollRevealText from './ScrollRevealText'

const TEXT = '让每一个复杂问题，都沿着可验证的证据，抵达值得信赖的答案。'

afterEach(() => {
  vi.restoreAllMocks()
})

describe('ScrollRevealText', () => {
  it('keeps the full statement accessible while rendering individual characters', () => {
    const { container } = render(<ScrollRevealText text={TEXT} />)

    expect(screen.getByLabelText(TEXT)).toBeInTheDocument()
    const characters = container.querySelectorAll('[aria-hidden="true"]')
    expect(characters).toHaveLength(Array.from(TEXT).length)
    expect(characters[0]).toHaveStyle({ color: 'rgba(255, 255, 255, 0.22)' })
  })

  it('shows the complete statement immediately when reduced motion is requested', () => {
    vi.spyOn(window, 'matchMedia').mockImplementation(
      (query) =>
        ({
          matches: query === '(prefers-reduced-motion: reduce)',
          media: query,
          onchange: null,
          addListener: vi.fn(),
          removeListener: vi.fn(),
          addEventListener: vi.fn(),
          removeEventListener: vi.fn(),
          dispatchEvent: vi.fn(),
        }) as MediaQueryList
    )

    const { container } = render(<ScrollRevealText text={TEXT} />)

    expect(container.querySelector('[aria-hidden="true"]')).toHaveStyle({
      color: 'rgb(255, 255, 255)',
    })
  })
})
