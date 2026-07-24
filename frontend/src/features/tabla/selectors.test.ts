import { describe, expect, it } from 'vitest'
import { isTopZone } from './selectors'

describe('isTopZone', () => {
  it('is true for positions 1 through 4 (Champions League qualification zone)', () => {
    expect(isTopZone(1)).toBe(true)
    expect(isTopZone(4)).toBe(true)
  })

  it('is false for position 5 and beyond', () => {
    expect(isTopZone(5)).toBe(false)
    expect(isTopZone(10)).toBe(false)
  })
})
