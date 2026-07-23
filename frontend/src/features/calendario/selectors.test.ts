import { describe, expect, it } from 'vitest'
import { toDateKey, weekChips } from './selectors'

describe('toDateKey', () => {
  it('formats a local Date as YYYY-MM-DD using local components (no UTC shift)', () => {
    // Regression guard for the classic `toISOString().split('T')[0]` bug:
    // that approach converts to UTC first, which can shift the calendar day
    // backwards for any timezone ahead of UTC (or forwards for any timezone
    // behind UTC) near midnight. Using local getFullYear/getMonth/getDate
    // must never shift the day regardless of the runner's local timezone.
    const date = new Date(2026, 6, 23) // 23 Jul 2026, local midnight (month is 0-indexed)
    expect(toDateKey(date)).toBe('2026-07-23')
  })

  it('zero-pads single-digit months and days', () => {
    const date = new Date(2026, 0, 5) // 5 Jan 2026
    expect(toDateKey(date)).toBe('2026-01-05')
  })

  it('does not shift the day even at 23:59 local time', () => {
    const date = new Date(2026, 11, 31, 23, 59, 59)
    expect(toDateKey(date)).toBe('2026-12-31')
  })

  it('does not shift the day even at 00:01 local time', () => {
    const date = new Date(2026, 11, 31, 0, 1, 0)
    expect(toDateKey(date)).toBe('2026-12-31')
  })
})

describe('weekChips', () => {
  it('returns 8 chips spanning the Monday of the reference week through the following Monday', () => {
    // Reference: Thursday 23 Jul 2026 -> matches the design handoff's own
    // hardcoded CAL_DAYS range (2026-07-20 .. 2026-07-27).
    const reference = new Date(2026, 6, 23)
    const chips = weekChips(reference)

    expect(chips.map((c) => c.dateKey)).toEqual([
      '2026-07-20',
      '2026-07-21',
      '2026-07-22',
      '2026-07-23',
      '2026-07-24',
      '2026-07-25',
      '2026-07-26',
      '2026-07-27',
    ])
  })

  it('labels each chip with an uppercase, period-free short weekday and the day-of-month number', () => {
    const reference = new Date(2026, 6, 23)
    const chips = weekChips(reference)

    expect(chips[0].weekdayLabel).toBe('LUN')
    expect(chips[0].dayNumber).toBe(20)
    expect(chips[3].weekdayLabel).toBe('JUE')
    expect(chips[3].dayNumber).toBe(23)
    for (const chip of chips) {
      expect(chip.weekdayLabel).not.toContain('.')
    }
  })

  it('still anchors to Monday when the reference date itself is a Sunday', () => {
    const sunday = new Date(2026, 6, 26) // Sun 26 Jul 2026
    const chips = weekChips(sunday)

    expect(chips[0].dateKey).toBe('2026-07-20')
    expect(chips[6].dateKey).toBe('2026-07-26')
  })

  it('still anchors to Monday when the reference date itself is a Monday', () => {
    const monday = new Date(2026, 6, 20)
    const chips = weekChips(monday)

    expect(chips[0].dateKey).toBe('2026-07-20')
    expect(chips[7].dateKey).toBe('2026-07-27')
  })
})
