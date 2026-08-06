import { describe, expect, it } from 'vitest'
import { wilsonInterval } from './wilson'

/**
 * Same golden vectors as `predictions.ml.stats.WilsonIntervalTests` (Python,
 * `backend/predictions/tests_ml.py`) -- a drift guard between the two
 * independent implementations (design D-3).
 */
describe('wilsonInterval', () => {
  it('5/5 upper bound clamped to 1', () => {
    const [lower, upper] = wilsonInterval(5, 5, 1.96)

    expect(lower).toBeCloseTo(0.5655, 4)
    expect(upper).toBe(1.0)
  })

  it('4/5', () => {
    const [lower, upper] = wilsonInterval(4, 5, 1.96)

    expect(lower).toBeCloseTo(0.3755, 4)
    expect(upper).toBeCloseTo(0.9638, 4)
  })

  it('8/10', () => {
    const [lower, upper] = wilsonInterval(8, 10, 1.96)

    expect(lower).toBeCloseTo(0.4902, 4)
    expect(upper).toBeCloseTo(0.9433, 4)
  })

  it('0/5 lower bound clamped to 0', () => {
    const [lower, upper] = wilsonInterval(0, 5, 1.96)

    expect(lower).toBe(0.0)
    expect(upper).toBeCloseTo(0.4345, 4)
  })

  it('n=0 returns [null, null]', () => {
    expect(wilsonInterval(0, 0, 1.96)).toEqual([null, null])
  })
})
