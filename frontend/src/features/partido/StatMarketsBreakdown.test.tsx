import { describe, expect, it } from 'vitest'
import { fireEvent, render, screen, within } from '@testing-library/react'
import { StatMarketsBreakdown } from './StatMarketsBreakdown'
import type { TendenciasConfig, TendenciasStatMarkets, TendenciasTeamBlock } from './types'

const TEST_CONFIG: TendenciasConfig = {
  trend_threshold: 0.7,
  trend_min_sample: 5,
  trend_window: 10,
  confidence: 0.8,
  z: 1.2816,
  confidence_scope: 'default',
}

function makeStatMarkets(overrides: Partial<TendenciasStatMarkets> = {}): TendenciasStatMarkets {
  return {
    match_totals: {
      corners: { matches: 9, over_85: 6, under_85: 3, over_95: 4, under_95: 5, over_105: 2, under_105: 7 },
      shots: { matches: 9, over_205: 5, under_205: 4, over_225: 3, under_225: 6, over_245: 2, under_245: 7 },
      shots_on_target: null,
      cards: { matches: 9, over_35: 5, under_35: 4, over_45: 3, under_45: 6, over_55: 1, under_55: 8 },
    },
    team: {
      corners: { matches: 9, over_35: 7, under_35: 2, over_45: 5, under_45: 4, over_55: 2, under_55: 7 },
      shots: { matches: 9, over_95: 6, under_95: 3, over_115: 4, under_115: 5, over_135: 2, under_135: 7 },
      shots_on_target: null,
      cards: { matches: 9, over_15: 6, under_15: 3, over_25: 2, under_25: 7 },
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
    stat_markets: makeStatMarkets(),
    first_half: { goals_scored_distribution: null, goals_conceded_distribution: null, match_totals: null },
    handicap: null,
    ...overrides,
  }
}

describe('StatMarketsBreakdown', () => {
  it('renders a section header for each stat family in "Por Equipo"', () => {
    render(<StatMarketsBreakdown home={makeTeamBlock()} away={makeTeamBlock({ team_id: 2 })} config={TEST_CONFIG} />)

    expect(screen.getByText('Córners')).toBeInTheDocument()
    expect(screen.getByText('Tiros')).toBeInTheDocument()
    expect(screen.getByText('Tiros al arco')).toBeInTheDocument()
    expect(screen.getByText('Tarjetas')).toBeInTheDocument()
  })

  it('renders team-level over/under rows from stat_markets.team', () => {
    render(<StatMarketsBreakdown home={makeTeamBlock()} away={makeTeamBlock({ team_id: 2 })} config={TEST_CONFIG} />)

    const cornersSection = within(screen.getByTestId('stat-markets-corners'))
    expect(cornersSection.getByText('Over 3.5')).toBeInTheDocument()
    expect(cornersSection.getAllByText('7').length).toBeGreaterThan(0)
  })

  it('renders "—" for a stat family with no coverage (shots_on_target null)', () => {
    render(<StatMarketsBreakdown home={makeTeamBlock()} away={makeTeamBlock({ team_id: 2 })} config={TEST_CONFIG} />)

    const sotSection = within(screen.getByTestId('stat-markets-shots_on_target'))
    const dashes = sotSection.getAllByText('—')
    expect(dashes.length).toBeGreaterThan(0)
  })

  it('switches to match-total rows under the "Totales" section', () => {
    render(<StatMarketsBreakdown home={makeTeamBlock()} away={makeTeamBlock({ team_id: 2 })} config={TEST_CONFIG} />)

    fireEvent.click(screen.getByRole('tab', { name: 'Totales' }))

    const cornersSection = within(screen.getByTestId('stat-markets-corners'))
    expect(cornersSection.getByText('Over 8.5')).toBeInTheDocument()
  })
})
