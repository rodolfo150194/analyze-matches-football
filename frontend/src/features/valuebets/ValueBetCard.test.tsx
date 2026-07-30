import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import { ValueBetCard } from './ValueBetCard'
import type { ValueBet } from './types'

function makeValueBet(overrides: Partial<ValueBet> = {}): ValueBet {
  return {
    match: {
      id: 1,
      utc_date: '2026-08-01T18:00:00Z',
      home_team: { id: 1, name: 'Arsenal', tla: 'ARS', crest_url: null },
      away_team: { id: 2, name: 'Chelsea', tla: 'CHE', crest_url: null },
      competition: { id: 1, name: 'Premier League', code: 'PL' },
    },
    market: '1x2',
    selection: 'home',
    selection_label: 'Arsenal',
    model_prob: 0.552,
    fair_prob: 0.468,
    edge: 0.084,
    odds: 2.15,
    bookmaker: 'pinnacle',
    grade: 'A',
    kelly_fraction: 0.4,
    stake_pct: 2.1,
    ev_per_unit: 0.187,
    overround_pct: 4.8,
    odds_fetched_at: '2026-08-01T10:00:00Z',
    risk_flags: ['unvalidated_model'],
    line: null,
    model_line: null,
    ...overrides,
  }
}

describe('ValueBetCard', () => {
  it('renders the teams, market/selection, edge, grade and odds', () => {
    render(<ValueBetCard valueBet={makeValueBet()} bankroll={null} />)

    expect(screen.getAllByText(/Arsenal/).length).toBeGreaterThan(0)
    expect(screen.getByText(/Chelsea/)).toBeInTheDocument()
    expect(screen.getByText('8.4%')).toBeInTheDocument()
    expect(screen.getByTitle('Grado A')).toBeInTheDocument()
    expect(screen.getByText(/2\.15/)).toBeInTheDocument()
  })

  it('shows stake as a percentage of bankroll when bankroll is null', () => {
    render(<ValueBetCard valueBet={makeValueBet({ stake_pct: 2.1 })} bankroll={null} />)

    expect(screen.getByText(/2\.1%/)).toBeInTheDocument()
  })

  it('shows the € stake amount when bankroll is set', () => {
    render(<ValueBetCard valueBet={makeValueBet({ stake_pct: 2.1 })} bankroll={1000} />)

    expect(screen.getByText(/21/)).toBeInTheDocument()
  })

  it('renders a risk flag chip for stale odds, without hiding the row', () => {
    render(
      <ValueBetCard
        valueBet={makeValueBet({ risk_flags: ['stale_odds', 'unvalidated_model'] })}
        bankroll={null}
      />,
    )

    expect(screen.getByText(/desactualizada/i)).toBeInTheDocument()
    // The row itself still renders — flags do not exclude the bet.
    expect(screen.getAllByText(/Arsenal/).length).toBeGreaterThan(0)
  })

  it('renders a risk flag chip for high overround', () => {
    render(
      <ValueBetCard
        valueBet={makeValueBet({ risk_flags: ['high_overround'] })}
        bankroll={null}
      />,
    )

    expect(screen.getByText(/margen/i)).toBeInTheDocument()
  })

  it('renders the corners market chip', () => {
    render(
      <ValueBetCard
        valueBet={makeValueBet({
          market: 'corners',
          selection: 'over',
          selection_label: 'Over 9.5',
          line: 9.5,
          model_line: 9.5,
        })}
        bankroll={null}
      />,
    )

    expect(screen.getByText('Córners')).toBeInTheDocument()
    expect(screen.getByText('Over 9.5')).toBeInTheDocument()
  })

  it('renders a risk flag chip for an approximated corners line', () => {
    render(
      <ValueBetCard
        valueBet={makeValueBet({
          market: 'corners',
          selection: 'over',
          selection_label: 'Over 8.5',
          line: 8.5,
          model_line: 9.5,
          risk_flags: ['line_approximated', 'unvalidated_model'],
        })}
        bankroll={null}
      />,
    )

    expect(screen.getByText('Córners')).toBeInTheDocument()
    expect(screen.getAllByText(/l.nea/i).length).toBeGreaterThan(0)
  })
})
