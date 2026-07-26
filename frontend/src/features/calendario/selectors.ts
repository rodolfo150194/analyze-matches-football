export interface DateChip {
  dateKey: string
  weekdayLabel: string
  dayNumber: number
  monthLabel: string
}

/**
 * Formats a `Date` as a local `YYYY-MM-DD` key using local calendar
 * components (`getFullYear`/`getMonth`/`getDate`) rather than
 * `toISOString().split('T')[0]`. `toISOString()` converts to UTC first,
 * which can silently shift the calendar day near midnight depending on the
 * runner's local timezone offset — using local components avoids that class
 * of bug entirely.
 */
export function toDateKey(date: Date): string {
  const year = date.getFullYear()
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}

/** Inverse of `toDateKey`: parses local calendar components, not UTC — `new Date('YYYY-MM-DD')` parses as UTC midnight and can land on the wrong local day. */
export function fromDateKey(dateKey: string): Date {
  const [year, month, day] = dateKey.split('-').map(Number)
  return new Date(year, month - 1, day)
}

/** `dateKey` shifted by `days` (negative to go back), still a local `YYYY-MM-DD`. */
export function shiftDateKey(dateKey: string, days: number): string {
  const date = fromDateKey(dateKey)
  return toDateKey(new Date(date.getFullYear(), date.getMonth(), date.getDate() + days))
}

/**
 * `daysBefore + 1 + daysAfter` date chips centered on `centerDate` — unlike
 * `weekChips`'s fixed Mon-Mon range, this recenters around whatever date is
 * currently selected. Used by Home's date navigator.
 */
export function dateRangeChips(centerDate: Date, daysBefore: number, daysAfter: number): DateChip[] {
  const totalDays = daysBefore + daysAfter + 1
  return Array.from({ length: totalDays }, (_, i) => {
    const offset = i - daysBefore
    const day = new Date(centerDate.getFullYear(), centerDate.getMonth(), centerDate.getDate() + offset)
    return {
      dateKey: toDateKey(day),
      weekdayLabel: day
        .toLocaleDateString('es-ES', { weekday: 'short' })
        .replace('.', '')
        .toUpperCase(),
      dayNumber: day.getDate(),
      monthLabel: day.toLocaleDateString('es-ES', { month: 'short' }).replace('.', ''),
    }
  })
}
