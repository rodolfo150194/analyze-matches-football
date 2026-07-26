import { useEffect, useMemo, useRef } from 'react'
import { dateRangeChips, fromDateKey, shiftDateKey } from '../calendario/selectors'

const DAYS_BEFORE = 5
const DAYS_AFTER = 5

/**
 * Jornada date navigator for Home: 5 days back + selected day + 5 days
 * forward, recentered on `selectedDate` every time it changes — so the
 * outer arrows step one day at a time and keep sliding the whole window
 * into view, rather than jumping by a full page of days.
 *
 * The strip scrolls the selected chip into view on every change since the
 * container can be narrower than all 11 chips — without this, the tail end
 * of the range (e.g. day 30/31) can sit outside the visible area with no
 * obvious way to tell it's just a scroll away. Each chip also shows a tiny
 * month label whenever the month changes (always true for the first chip),
 * so a run of low day numbers after a high one (e.g. ...30, 1, 2...) reads
 * as a month rollover instead of looking like the strip reset.
 */
export function DateStrip({
  selectedDate,
  onSelectDate,
}: {
  selectedDate: string
  onSelectDate: (dateKey: string) => void
}) {
  const chips = useMemo(
    () => dateRangeChips(fromDateKey(selectedDate), DAYS_BEFORE, DAYS_AFTER),
    [selectedDate],
  )
  const selectedChipRef = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    // jsdom (unit tests) doesn't implement scrollIntoView.
    selectedChipRef.current?.scrollIntoView?.({ inline: 'center', block: 'nearest' })
  }, [selectedDate])

  let lastMonth = ''

  return (
    <div className="mb-8 flex items-center gap-2">
      <button
        type="button"
        onClick={() => onSelectDate(shiftDateKey(selectedDate, -1))}
        aria-label="Día anterior"
        className="flex h-9 w-9 shrink-0 items-center justify-center rounded-pill border border-border-strong text-text-secondary hover:text-text-primary"
      >
        &larr;
      </button>

      <div className="flex flex-1 gap-2.5 overflow-x-auto pb-1">
        {chips.map((chip) => {
          const isSelected = chip.dateKey === selectedDate
          const showMonth = chip.monthLabel !== lastMonth
          lastMonth = chip.monthLabel
          return (
            <button
              key={chip.dateKey}
              ref={isSelected ? selectedChipRef : undefined}
              type="button"
              onClick={() => onSelectDate(chip.dateKey)}
              aria-pressed={isSelected}
              className={`flex min-w-14 shrink-0 grow basis-0 flex-col items-center gap-1 rounded-card border px-4 py-3 ${
                isSelected
                  ? 'border-accent bg-accent text-bg'
                  : 'border-border-subtle bg-panel text-text-primary'
              }`}
            >
              <span className="text-[11px] uppercase tracking-[0.04em] opacity-80">
                {chip.weekdayLabel}
              </span>
              <span className="font-display text-lg font-bold">{chip.dayNumber}</span>
              <span
                className={`text-[9px] uppercase tracking-[0.05em] ${showMonth ? 'opacity-70' : 'opacity-0'}`}
              >
                {chip.monthLabel}
              </span>
            </button>
          )
        })}
      </div>

      <button
        type="button"
        onClick={() => onSelectDate(shiftDateKey(selectedDate, 1))}
        aria-label="Día siguiente"
        className="flex h-9 w-9 shrink-0 items-center justify-center rounded-pill border border-border-strong text-text-secondary hover:text-text-primary"
      >
        &rarr;
      </button>
    </div>
  )
}
