import { describe, expect, it } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'
import { FirstHalfBreakdown } from './FirstHalfBreakdown'
import type { TendenciasConfig, TendenciasFirstHalf, TendenciasTeamBlock } from './types'

const TEST_CONFIG: TendenciasConfig = {
  trend_threshold: 0.7,
  trend_min_sample: 5,
  trend_window: 10,
  confidence: 0.8,
  z: 1.2816,
  confidence_scope: 'default',
}

function makeFirstHalf(overrides: Partial<TendenciasFirstHalf> = {}): TendenciasFirstHalf {
  return {
    goals_scored_distribution: { matches: 9, over_05: 7, under_05: 2, over_15: 3, under_15: 6 },
    goals_conceded_distribution: { matches: 9, over_05: 4, under_05: 5, over_15: 2, under_15: 7 },
    match_totals: {
      matches: 9, over_05: 8, under_05: 1, over_15: 5, under_15: 4, over_25: 2, under_25: 7, btts: 3,
    },
    ...overrides,
  }
}

function makeTeamBlock(overrides: Partial<TendenciasTeamBlock> = {}): TendenciasTeamBlock {
  return {
    team_id: 1,
    rank: 1,
    matches: 10,
    wins: 5,
    draws: 3,
    losses: 2,
    goals_for: { total: 18, avg: 1.8 },
    goals_against: { total: 9, avg: 0.9 },
    clean_sheets: 4,
    failed_to_score: 1,
    yellow_cards: { total: 20, avg: 2, matches: 10 },
    corners: { total: 55, avg: 5.5, matches: 10 },
    shots: { total: 140, avg: 14, matches: 10 },
    shots_on_target: { total: 50, avg: 5, matches: 10 },
    fouls: { total: 110, avg: 11, matches: 10 },
    offsides: { total: 20, avg: 2, matches: 10 },
    possession: null,
    xg: null,
    standing: null,
    form: ['W', 'W', 'D', 'L', 'W'],
    goals_scored_distribution: {
      at_least_1: 9, over_15: 7, under_15: 3, over_25: 5, under_25: 5, over_35: 2, under_35: 8,
    },
    goals_conceded_distribution: {
      at_least_1: 6, over_15: 3, under_15: 7, over_25: 2, under_25: 8, over_35: 1, under_35: 9,
    },
    match_totals: { over_15: 8, under_15: 2, over_25: 5, under_25: 5, over_35: 3, under_35: 7, btts: 6 },
    stat_markets: {
      match_totals: { corners: null, shots: null, shots_on_target: null, cards: null },
      team: { corners: null, shots: null, shots_on_target: null, cards: null },
    },
    first_half: makeFirstHalf(),
    handicap: { matches: 10, cover_05: 6, lose_05: 4, cover_1: 4, push_1: 2, lose_1: 4 },
    ...overrides,
  }
}

describe('FirstHalfBreakdown', () => {
  it('renders "Goles 1T Anotados" and "Goles 1T Recibidos" section headers under "Por Equipo"', () => {
    render(<FirstHalfBreakdown home={makeTeamBlock()} away={makeTeamBlock({ team_id: 2 })} config={TEST_CONFIG} />)

    expect(screen.getByText('Goles 1T Anotados')).toBeInTheDocument()
    expect(screen.getByText('Goles 1T Recibidos')).toBeInTheDocument()
    expect(screen.getAllByText('Over 0.5').length).toBe(2)
  })

  it('switches to first-half match-total rows under the "Totales" section', () => {
    render(<FirstHalfBreakdown home={makeTeamBlock()} away={makeTeamBlock({ team_id: 2 })} config={TEST_CONFIG} />)

    fireEvent.click(screen.getByRole('tab', { name: 'Totales' }))

    expect(screen.getByText('Over 0.5')).toBeInTheDocument()
    expect(screen.getByText('Ambos anotan')).toBeInTheDocument()
  })

  it('renders "—" placeholders when a first-half block is null (below sample gate)', () => {
    render(
      <FirstHalfBreakdown
        home={makeTeamBlock({ first_half: makeFirstHalf({ goals_scored_distribution: null }) })}
        away={makeTeamBlock({ team_id: 2 })}
        config={TEST_CONFIG}
      />,
    )

    const dashes = screen.getAllByText('—')
    expect(dashes.length).toBeGreaterThan(0)
  })
})
