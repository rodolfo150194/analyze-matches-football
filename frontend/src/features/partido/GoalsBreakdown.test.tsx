import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import { RowsTable } from './GoalsBreakdown'
import type { TendenciasRow } from './selectors'

describe('RowsTable highlightClass', () => {
  it('highlights a value using its own row-level matches denominator, not the outer pool matches', () => {
    // Pool-level matches is 15, but this row's own block only covered 9
    // matches (e.g. ~93%-coverage corners data, unlike ~100%-coverage
    // goals). 7/15 = 0.467 (below the 70% highlight threshold) but
    // 7/9 = 0.778 (above it) -- proving the row's own denominator is used,
    // not the pool's, would fail under the old pool-level-only behavior.
    const rows: TendenciasRow[] = [
      { label: 'Over 8.5', home: 7, away: 2, isPromedio: false, homeMatches: 9, awayMatches: 9 },
    ]

    render(<RowsTable rows={rows} homeMatches={15} awayMatches={15} />)

    const homeValue = screen.getByText('7')
    expect(homeValue.className).toContain('text-accent')
  })

  it('falls back to the outer pool matches when a row has no per-row denominator (goals rows, unaffected)', () => {
    const rows: TendenciasRow[] = [{ label: 'Over 1.5', home: 7, away: 2, isPromedio: false }]

    render(<RowsTable rows={rows} homeMatches={10} awayMatches={10} />)

    const homeValue = screen.getByText('7')
    expect(homeValue.className).toContain('text-accent')
  })

  it('never highlights the isPromedio row regardless of denominators', () => {
    const rows: TendenciasRow[] = [
      { label: 'Promedio', home: '1.80', away: '0.90', isPromedio: true, homeMatches: 9, awayMatches: 9 },
    ]

    render(<RowsTable rows={rows} homeMatches={10} awayMatches={10} />)

    const homeValue = screen.getByText('1.80')
    expect(homeValue.className).not.toContain('text-accent')
  })
})
