import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import { HandicapBreakdown } from './HandicapBreakdown'
import type { TendenciasConfig, TendenciasTeamBlock } from './types'

const TEST_CONFIG: TendenciasConfig = {
  trend_threshold: 0.7,
  trend_min_sample: 5,
  trend_window: 10,
  confidence: 0.8,
  z: 1.2816,
  confidence_scope: 'default',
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
    first_half: {
      goals_scored_distribution: null,
      goals_conceded_distribution: null,
      match_totals: null,
    },
    handicap: { matches: 10, cover_05: 6, lose_05: 4, cover_1: 4, push_1: 2, lose_1: 4 },
    ...overrides,
  }
}

describe('HandicapBreakdown', () => {
  it('renders the 3 handicap rows', () => {
    render(
      <HandicapBreakdown
        home={makeTeamBlock()}
        away={makeTeamBlock({ team_id: 2, handicap: { matches: 8, cover_05: 5, lose_05: 3, cover_1: 3, push_1: 1, lose_1: 4 } })}
        config={TEST_CONFIG}
      />,
    )

    expect(screen.getByText('Cubre -0.5')).toBeInTheDocument()
    expect(screen.getByText('Cubre -1')).toBeInTheDocument()
    expect(screen.getByText('Push -1')).toBeInTheDocument()
  })

  it('renders "—" placeholders when a side\'s handicap is null (below sample gate)', () => {
    render(
      <HandicapBreakdown home={makeTeamBlock({ handicap: null })} away={makeTeamBlock({ team_id: 2 })} config={TEST_CONFIG} />,
    )

    expect(screen.getAllByText('—').length).toBeGreaterThan(0)
  })
})
