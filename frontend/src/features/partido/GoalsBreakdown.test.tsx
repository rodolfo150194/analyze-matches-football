import { describe, expect, it } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import { RowsTable, rowDivergence } from './GoalsBreakdown'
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

describe('rowDivergence', () => {
  it('returns "both" when home and away are both hot (>= 70% of their own matches)', () => {
    const row: TendenciasRow = { label: 'Over 1.5', home: 8, away: 7, isPromedio: false }

    expect(rowDivergence(row, 10, 10)).toBe('both')
  })

  it('returns "one" when only home is hot', () => {
    const row: TendenciasRow = { label: 'Over 1.5', home: 8, away: 2, isPromedio: false }

    expect(rowDivergence(row, 10, 10)).toBe('one')
  })

  it('returns "one" when only away is hot', () => {
    const row: TendenciasRow = { label: 'Over 1.5', home: 2, away: 8, isPromedio: false }

    expect(rowDivergence(row, 10, 10)).toBe('one')
  })

  it('returns "neither" when neither side is hot', () => {
    const row: TendenciasRow = { label: 'Over 1.5', home: 2, away: 3, isPromedio: false }

    expect(rowDivergence(row, 10, 10)).toBe('neither')
  })

  it('returns "neither" for isPromedio rows regardless of values', () => {
    const row: TendenciasRow = { label: 'Promedio', home: '1.80', away: '1.90', isPromedio: true }

    expect(rowDivergence(row, 10, 10)).toBe('neither')
  })

  it('uses the row\'s own homeMatches/awayMatches denominator when set', () => {
    const row: TendenciasRow = { label: 'Over 8.5', home: 7, away: 2, isPromedio: false, homeMatches: 9, awayMatches: 9 }

    // 7/15 = 0.467 (not hot under the pool denominator) but 7/9 = 0.778 (hot under the row's own denominator)
    expect(rowDivergence(row, 15, 15)).toBe('one')
  })
})

describe('RowsTable divergence marker', () => {
  it('renders a filled marker before the label when both sides are hot', () => {
    const rows: TendenciasRow[] = [{ label: 'Over 1.5', home: 8, away: 7, isPromedio: false }]

    render(<RowsTable rows={rows} homeMatches={10} awayMatches={10} />)

    const labelCell = screen.getByText('Over 1.5').parentElement as HTMLElement
    expect(within(labelCell).getByText('●').className).toContain('text-accent')
  })

  it('renders an outlined marker before the label when only one side is hot', () => {
    const rows: TendenciasRow[] = [{ label: 'Over 1.5', home: 8, away: 2, isPromedio: false }]

    render(<RowsTable rows={rows} homeMatches={10} awayMatches={10} />)

    const labelCell = screen.getByText('Over 1.5').parentElement as HTMLElement
    expect(within(labelCell).getByText('○').className).toContain('text-amber')
  })

  it('renders no marker when neither side is hot (zero visual change)', () => {
    const rows: TendenciasRow[] = [{ label: 'Over 1.5', home: 2, away: 3, isPromedio: false }]

    render(<RowsTable rows={rows} homeMatches={10} awayMatches={10} />)

    const labelCell = screen.getByText('Over 1.5').parentElement as HTMLElement
    expect(within(labelCell).queryByText('●')).not.toBeInTheDocument()
    expect(within(labelCell).queryByText('○')).not.toBeInTheDocument()
  })
})
