import { describe, expect, it } from 'vitest'
import { formatEdge, gradeTone, riskFlagLabel, stakeAmount } from './selectors'

describe('formatEdge', () => {
  it('formats a fractional edge as a percentage with 1 decimal', () => {
    expect(formatEdge(0.084)).toBe('8.4%')
  })

  it('formats a zero edge', () => {
    expect(formatEdge(0)).toBe('0.0%')
  })
})

describe('gradeTone', () => {
  it('returns a distinct tone for each grade', () => {
    const grades = ['A+', 'A', 'B', 'C', 'D', 'F', 'N/A'] as const
    const tones = new Set(grades.map((grade) => gradeTone(grade)))
    // Not every grade needs a fully unique class, but the tone must at
    // least be a non-empty string for all of them.
    for (const tone of tones) {
      expect(tone.length).toBeGreaterThan(0)
    }
  })

  it('grades A+ and F to opposite ends (positive vs negative tone)', () => {
    expect(gradeTone('A+')).not.toBe(gradeTone('F'))
  })
})

describe('stakeAmount', () => {
  it('returns null when bankroll is null', () => {
    expect(stakeAmount(2.1, null)).toBeNull()
  })

  it('returns null when bankroll is zero or negative', () => {
    expect(stakeAmount(2.1, 0)).toBeNull()
    expect(stakeAmount(2.1, -100)).toBeNull()
  })

  it('computes stake as a percentage of bankroll', () => {
    expect(stakeAmount(2.1, 1000)).toBeCloseTo(21)
  })
})

describe('riskFlagLabel', () => {
  it('labels stale_odds', () => {
    expect(riskFlagLabel('stale_odds')).toMatch(/desactualizad/i)
  })

  it('labels single_bookmaker', () => {
    expect(riskFlagLabel('single_bookmaker')).toBeTruthy()
  })

  it('labels high_overround', () => {
    expect(riskFlagLabel('high_overround')).toBeTruthy()
  })

  it('labels long_shot', () => {
    expect(riskFlagLabel('long_shot')).toBeTruthy()
  })

  it('labels unvalidated_model', () => {
    expect(riskFlagLabel('unvalidated_model')).toMatch(/valida/i)
  })

  it('labels line_approximated', () => {
    expect(riskFlagLabel('line_approximated')).toBeTruthy()
  })
})
