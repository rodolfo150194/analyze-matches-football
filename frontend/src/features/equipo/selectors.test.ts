import { describe, expect, it } from 'vitest'
import { formSquares, formatFixtureDate, xgTrendBars } from './selectors'
import type { XgTrendItem } from './types'

describe('formSquares', () => {
  it('maps W/D/L to the Spanish V/E/D letters in the same order', () => {
    expect(formSquares('WDL').map((s) => s.letter)).toEqual(['V', 'E', 'D'])
  })

  it('gives each letter its precedent color mapping (win=accent, draw=draw, loss=loss)', () => {
    const [win, draw, loss] = formSquares('WDL')
    expect(win.barClass).toContain('accent')
    expect(draw.barClass).toContain('draw')
    expect(loss.barClass).toContain('loss')
  })

  it('returns an empty array for an empty form string', () => {
    expect(formSquares('')).toEqual([])
  })
})

function makeTrendItem(matchId: number, utcDate: string, xgFor: number): XgTrendItem {
  return { match_id: matchId, utc_date: utcDate, xg_for: xgFor, xg_against: 1 }
}

describe('xgTrendBars', () => {
  it('reverses the API order (most-recent-first) to chronological (oldest-first)', () => {
    const trend = [
      makeTrendItem(3, '2026-01-03T00:00:00Z', 2.0),
      makeTrendItem(2, '2026-01-02T00:00:00Z', 1.0),
      makeTrendItem(1, '2026-01-01T00:00:00Z', 0.5),
    ]

    expect(xgTrendBars(trend).map((b) => b.matchId)).toEqual([1, 2, 3])
  })

  it('scales bar height proportionally to the max xg_for in the trend', () => {
    const trend = [
      makeTrendItem(2, '2026-01-02T00:00:00Z', 1.0),
      makeTrendItem(1, '2026-01-01T00:00:00Z', 2.0),
    ]

    const bars = xgTrendBars(trend)
    expect(bars.find((b) => b.matchId === 1)?.heightPct).toBe(100)
    expect(bars.find((b) => b.matchId === 2)?.heightPct).toBe(50)
  })

  it('floors the height at 8% when every match has 0 xg_for (avoids invisible bars)', () => {
    const trend = [makeTrendItem(1, '2026-01-01T00:00:00Z', 0)]
    expect(xgTrendBars(trend)[0].heightPct).toBe(8)
  })

  it('preserves fewer than 6 entries as-is (no padding)', () => {
    const trend = [makeTrendItem(1, '2026-01-01T00:00:00Z', 1.2)]
    expect(xgTrendBars(trend)).toHaveLength(1)
  })

  it('returns an empty array when there is no xG trend', () => {
    expect(xgTrendBars([])).toEqual([])
  })
})

describe('formatFixtureDate', () => {
  it('formats a UTC ISO date as DD/MM regardless of local timezone', () => {
    expect(formatFixtureDate('2026-07-26T18:30:00Z')).toBe('26/07')
  })
})
