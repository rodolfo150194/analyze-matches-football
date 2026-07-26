import { describe, expect, it } from 'vitest'
import { toDateKey } from './selectors'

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
