export interface DateChip {
  dateKey: string
  weekdayLabel: string
  dayNumber: number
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

/**
 * 8 date chips: the Monday on/before `referenceDate` through the following
 * Monday inclusive. Matches the design handoff's own hardcoded `CAL_DAYS`
 * range (`2026-07-20`..`2026-07-27`, an 8-day Mon->Mon span for a Thursday
 * "today") rather than a plain 7-day Mon-Sun week — documented choice since
 * the handoff doesn't spell out the exact rule, only that range.
 */
export function weekChips(referenceDate: Date): DateChip[] {
  const weekday = referenceDate.getDay() // 0 = Sunday .. 6 = Saturday
  const diffToMonday = weekday === 0 ? -6 : 1 - weekday
  const monday = new Date(
    referenceDate.getFullYear(),
    referenceDate.getMonth(),
    referenceDate.getDate() + diffToMonday,
  )

  return Array.from({ length: 8 }, (_, i) => {
    const day = new Date(monday.getFullYear(), monday.getMonth(), monday.getDate() + i)
    return {
      dateKey: toDateKey(day),
      weekdayLabel: day
        .toLocaleDateString('es-ES', { weekday: 'short' })
        .replace('.', '')
        .toUpperCase(),
      dayNumber: day.getDate(),
    }
  })
}
