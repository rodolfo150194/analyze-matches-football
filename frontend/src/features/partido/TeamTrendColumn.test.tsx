import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { formatCoverageStatLine, TeamTrendColumn } from './TeamTrendColumn'
import type { TeamMini } from '../home/types'
import type { TendenciasCoverageStat, TendenciasTeamBlock } from './types'

const team: TeamMini = { id: 1, name: 'River Plate', tla: 'RIV', crest_url: null }

const baseData: TendenciasTeamBlock = {
  team_id: 1,
  rank: 3,
  matches: 10,
  wins: 6,
  draws: 2,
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
  first_half: { goals_scored_distribution: null, goals_conceded_distribution: null, match_totals: null },
  handicap: null,
}

function renderColumn(data: TendenciasTeamBlock) {
  render(
    <MemoryRouter>
      <TeamTrendColumn team={team} data={data} last={10} venue="all" onVenueChange={vi.fn()} />
    </MemoryRouter>,
  )
}

describe('formatCoverageStatLine', () => {
  it('formats a covered stat rounded to one decimal', () => {
    expect(formatCoverageStatLine({ total: 140, avg: 14, matches: 10 }, 'Tiros')).toBe('Tiros: 14')
  })

  it('applies a suffix when provided', () => {
    expect(formatCoverageStatLine({ total: 550, avg: 55.2, matches: 10 }, 'Posesión', '%')).toBe(
      'Posesión: 55.2%',
    )
  })

  it('renders a dash for an uncovered stat', () => {
    expect(formatCoverageStatLine(null as TendenciasCoverageStat, 'xG')).toBe('xG: —')
  })
})

describe('TeamTrendColumn', () => {
  it('renders corners using the covered average', () => {
    renderColumn(baseData)

    expect(screen.getByText('Córners: 5.5')).toBeInTheDocument()
  })

  it('renders a dash for stats with no coverage in the pool', () => {
    renderColumn(baseData)

    expect(screen.getByText('Posesión: —')).toBeInTheDocument()
    expect(screen.getByText('xG: —')).toBeInTheDocument()
  })

  it('renders the standing block fallback message when standing is null', () => {
    renderColumn(baseData)

    expect(screen.getByText('Sin datos de tabla disponibles')).toBeInTheDocument()
  })
})
