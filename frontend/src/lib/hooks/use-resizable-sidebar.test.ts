import { describe, expect, it } from 'vitest'
import { resolveResizedWidth } from './use-resizable-sidebar'

const bounds = { maxWidth: 420, collapseWidth: 160 }

describe('resolveResizedWidth', () => {
  it('grows the left sidebar when dragging right and the right sidebar when dragging left', () => {
    expect(
      resolveResizedWidth({ side: 'left', startWidth: 288, deltaX: 60, ...bounds })
    ).toBe(348)
    expect(
      resolveResizedWidth({
        side: 'right',
        startWidth: 288,
        deltaX: -60,
        maxWidth: 480,
        collapseWidth: 160,
      })
    ).toBe(348)
  })

  it('caps the width at the configured maximum', () => {
    expect(
      resolveResizedWidth({ side: 'left', startWidth: 400, deltaX: 200, ...bounds })
    ).toBe(420)
    expect(
      resolveResizedWidth({
        side: 'right',
        startWidth: 400,
        deltaX: -300,
        maxWidth: 480,
        collapseWidth: 160,
      })
    ).toBe(480)
  })

  it('returns null once dragging past the collapse threshold', () => {
    expect(
      resolveResizedWidth({ side: 'left', startWidth: 200, deltaX: -41, ...bounds })
    ).toBeNull()
    expect(
      resolveResizedWidth({
        side: 'right',
        startWidth: 200,
        deltaX: 41,
        maxWidth: 480,
        collapseWidth: 160,
      })
    ).toBeNull()
    expect(
      resolveResizedWidth({ side: 'left', startWidth: 200, deltaX: -40, ...bounds })
    ).toBe(160)
  })
})
