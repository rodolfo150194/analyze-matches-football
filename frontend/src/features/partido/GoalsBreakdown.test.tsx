import { describe, expect, it } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import { RowsTable, rowDivergence } from './GoalsBreakdown'
import type { TendenciasRow } from './selectors'
import type { TendenciasConfig } from './types'

/** Matches the backend's default tier (`TREND_CONFIG`, `confidence_scope: 'default'`). */
const CONFIG_80: TendenciasConfig = {
  trend_threshold: 0.7,
  trend_min_sample: 5,
  trend_window: 10,
  confidence: 0.8,
  z: 1.2816,
  confidence_scope: 'default',
}

const CONFIG_95: TendenciasConfig = { ...CONFIG_80, confidence: 0.95, z: 1.96, confidence_scope: 'competition' }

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

    render(<RowsTable rows={rows} homeMatches={15} awayMatches={15} config={CONFIG_80} />)

    const homeValue = screen.getByText('7')
    expect(homeValue.className).toContain('text-accent')
  })

  it('falls back to the outer pool matches when a row has no per-row denominator (goals rows, unaffected)', () => {
    const rows: TendenciasRow[] = [{ label: 'Over 1.5', home: 7, away: 2, isPromedio: false }]

    render(<RowsTable rows={rows} homeMatches={10} awayMatches={10} config={CONFIG_80} />)

    const homeValue = screen.getByText('7')
    expect(homeValue.className).toContain('text-accent')
  })

  it('never highlights the isPromedio row regardless of denominators', () => {
    const rows: TendenciasRow[] = [
      { label: 'Promedio', home: '1.80', away: '0.90', isPromedio: true, homeMatches: 9, awayMatches: 9 },
    ]

    render(<RowsTable rows={rows} homeMatches={10} awayMatches={10} config={CONFIG_80} />)

    const homeValue = screen.getByText('1.80')
    expect(homeValue.className).not.toContain('text-accent')
  })

  it('reads the hot threshold from config.trend_threshold instead of a hardcoded literal', () => {
    const rows: TendenciasRow[] = [{ label: 'Over 1.5', home: 6, away: 2, isPromedio: false }]
    // 6/10 = 0.6 -- below the default 0.7 threshold, but above a looser 0.5 threshold
    const looseConfig: TendenciasConfig = { ...CONFIG_80, trend_threshold: 0.5 }

    render(<RowsTable rows={rows} homeMatches={10} awayMatches={10} config={looseConfig} />)

    const homeValue = screen.getByText('6')
    expect(homeValue.className).toContain('text-accent')
  })
})

describe('rowDivergence (Wilson CI non-overlap, design D-2)', () => {
  it('returns "one" when home lower bound exceeds away upper bound (5/5 vs 0/5)', () => {
    const row: TendenciasRow = { label: 'Over 1.5', home: 5, away: 0, isPromedio: false }

    expect(rowDivergence(row, 5, 5, CONFIG_80)).toBe('one')
    expect(rowDivergence(row, 5, 5, CONFIG_95)).toBe('one')
  })

  it('returns "one" when away lower bound exceeds home upper bound (1/10 vs 9/10, mirrored)', () => {
    const row: TendenciasRow = { label: 'Over 1.5', home: 1, away: 9, isPromedio: false }

    expect(rowDivergence(row, 10, 10, CONFIG_80)).toBe('one')
  })

  it('the same row flips from "neither" at z=1.96 (95%) to "one" at z=1.2816 (80%) -- proves z is data, not a hardcode', () => {
    const row: TendenciasRow = { label: 'Over 1.5', home: 8, away: 2, isPromedio: false }

    expect(rowDivergence(row, 10, 10, CONFIG_95)).toBe('neither')
    expect(rowDivergence(row, 10, 10, CONFIG_80)).toBe('one')
  })

  it('4/5 vs 1/5 also flips: CI overlap at 95% (neither), non-overlap at 80% (one)', () => {
    const row: TendenciasRow = { label: 'Over 1.5', home: 4, away: 1, isPromedio: false }

    expect(rowDivergence(row, 5, 5, CONFIG_95)).toBe('neither')
    expect(rowDivergence(row, 5, 5, CONFIG_80)).toBe('one')
  })

  it('returns "neither" when only one side clears trend_threshold but CIs overlap (7/10 vs 3/10) -- old single-side-hot rule no longer fires', () => {
    const row: TendenciasRow = { label: 'Over 1.5', home: 7, away: 3, isPromedio: false }

    expect(rowDivergence(row, 10, 10, CONFIG_80)).toBe('neither')
  })

  it('returns "neither" for another overlapping single-hot row (4/5 vs 2/5)', () => {
    const row: TendenciasRow = { label: 'Over 1.5', home: 4, away: 2, isPromedio: false }

    expect(rowDivergence(row, 5, 5, CONFIG_80)).toBe('neither')
  })

  it('returns "both" when both sides clear trend_threshold and CIs overlap (8/10 vs 7/10)', () => {
    const row: TendenciasRow = { label: 'Over 1.5', home: 8, away: 7, isPromedio: false }

    expect(rowDivergence(row, 10, 10, CONFIG_80)).toBe('both')
  })

  it('returns "neither" when neither side clears trend_threshold and CIs overlap', () => {
    const row: TendenciasRow = { label: 'Over 1.5', home: 2, away: 3, isPromedio: false }

    expect(rowDivergence(row, 10, 10, CONFIG_80)).toBe('neither')
  })

  it('returns "neither" for isPromedio rows regardless of values or config', () => {
    const row: TendenciasRow = { label: 'Promedio', home: '1.80', away: '1.90', isPromedio: true }

    expect(rowDivergence(row, 10, 10, CONFIG_80)).toBe('neither')
  })

  it("uses the row's own homeMatches/awayMatches denominator when set", () => {
    const row: TendenciasRow = { label: 'Over 8.5', home: 5, away: 0, isPromedio: false, homeMatches: 5, awayMatches: 5 }

    // Pool-level denominator is 15 (would compute very different bounds);
    // the row's own 5/5 vs 0/5 denominator must be used instead.
    expect(rowDivergence(row, 15, 15, CONFIG_80)).toBe('one')
  })
})

describe('RowsTable divergence marker', () => {
  it('renders a filled marker before the label when both sides are hot and CIs overlap', () => {
    const rows: TendenciasRow[] = [{ label: 'Over 1.5', home: 8, away: 7, isPromedio: false }]

    render(<RowsTable rows={rows} homeMatches={10} awayMatches={10} config={CONFIG_80} />)

    const labelCell = screen.getByText('Over 1.5').parentElement as HTMLElement
    expect(within(labelCell).getByText('●').className).toContain('text-accent')
  })

  it('renders an outlined marker before the label when Wilson CIs do not overlap', () => {
    const rows: TendenciasRow[] = [{ label: 'Over 1.5', home: 5, away: 0, isPromedio: false }]

    render(<RowsTable rows={rows} homeMatches={5} awayMatches={5} config={CONFIG_80} />)

    const labelCell = screen.getByText('Over 1.5').parentElement as HTMLElement
    expect(within(labelCell).getByText('○').className).toContain('text-amber')
  })

  it('renders no marker (neutral) when Wilson CIs overlap, even if one side alone clears the threshold', () => {
    const rows: TendenciasRow[] = [{ label: 'Over 1.5', home: 7, away: 3, isPromedio: false }]

    render(<RowsTable rows={rows} homeMatches={10} awayMatches={10} config={CONFIG_80} />)

    const labelCell = screen.getByText('Over 1.5').parentElement as HTMLElement
    expect(within(labelCell).queryByText('●')).not.toBeInTheDocument()
    expect(within(labelCell).queryByText('○')).not.toBeInTheDocument()
  })

  it('renders no marker when neither side is hot and CIs overlap (zero visual change)', () => {
    const rows: TendenciasRow[] = [{ label: 'Over 1.5', home: 2, away: 3, isPromedio: false }]

    render(<RowsTable rows={rows} homeMatches={10} awayMatches={10} config={CONFIG_80} />)

    const labelCell = screen.getByText('Over 1.5').parentElement as HTMLElement
    expect(within(labelCell).queryByText('●')).not.toBeInTheDocument()
    expect(within(labelCell).queryByText('○')).not.toBeInTheDocument()
  })
})
