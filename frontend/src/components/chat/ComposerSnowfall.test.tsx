import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import ComposerSnowfall from './ComposerSnowfall'

describe('ComposerSnowfall', () => {
  it('renders the seasonal decoration as hidden and non-interactive', () => {
    const { container } = render(<ComposerSnowfall />)

    const snowfall = screen.getByTestId('composer-snowfall')
    expect(snowfall).toHaveAttribute('aria-hidden', 'true')
    expect(container.querySelectorAll('button, input, textarea, a')).toHaveLength(0)
    expect(container.querySelectorAll('svg[focusable="false"]')).toHaveLength(1)
    expect(container.querySelectorAll('.composer-snow__flake')).toHaveLength(30)
  })

  it('extends the fall from the greeting-title area in the centered composer', () => {
    const { container } = render(<ComposerSnowfall centered />)

    expect(screen.getByTestId('composer-snowfall')).toHaveClass('composer-snow--title-reach')
    expect(
      container.querySelector<HTMLElement>('.composer-snow__flake')?.style.getPropertyValue(
        '--snowflake-duration'
      )
    ).toBe('10.56s')
  })
})
