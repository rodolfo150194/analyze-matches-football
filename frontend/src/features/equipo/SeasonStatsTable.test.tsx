import { describe, expect, it } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import { SeasonStatsTable } from './SeasonStatsTable'
import type { SeasonPlayerStats } from './types'

function makeRow(overrides: Partial<SeasonPlayerStats> = {}): SeasonPlayerStats {
  return {
    id: 1,
    season: 2025,
    player: { id: 10, name: 'Mohamed Salah', short_name: 'Salah', position: 'FW', photo: null },
    matches_played: 28,
    minutes_played: 2400,
    starts: 27,
    goals: 18,
    assists: 9,
    penalties_scored: 3,
    penalties_attempted: 3,
    shots_total: 90,
    shots_on_target: 45,
    shot_accuracy_pct: 50.0,
    passes_attempted: 800,
    key_passes: 40,
    pass_completion_pct: 82.5,
    tackles: 12,
    interceptions: 8,
    blocks: 3,
    dribbles_attempted: 60,
    dribbles_completed: 30,
    dribble_success_pct: 50.0,
    fouls_committed: 10,
    fouls_drawn: 20,
    yellow_cards: 2,
    red_cards: 0,
    saves: null,
    goals_conceded: null,
    pens_saved: null,
    ...overrides,
  }
}

describe('SeasonStatsTable', () => {
  it('renders nothing when rows is empty', () => {
    const { container } = render(<SeasonStatsTable rows={[]} />)

    expect(container).toBeEmptyDOMElement()
  })

  it('renders the season label and player count from the first row', () => {
    render(<SeasonStatsTable rows={[makeRow({ season: 2025 })]} />)

    expect(screen.getByText('Temporada 2025')).toBeInTheDocument()
    expect(screen.getByText('1 jugadores')).toBeInTheDocument()
  })

  it('renders the grouped column headers', () => {
    render(<SeasonStatsTable rows={[makeRow()]} />)

    for (const label of ['General', 'Ataque', 'Pases', 'Defensa', 'Disciplina']) {
      expect(screen.getByRole('columnheader', { name: label })).toBeInTheDocument()
    }
    for (const label of ['PJ', 'Tit', 'Min', 'G', 'A', 'T', 'TP', '%Tir', 'PC', '%Pases', 'Ent', 'Int', 'Drib', 'FR', 'TA', 'TR']) {
      expect(screen.getByRole('columnheader', { name: label })).toBeInTheDocument()
    }
  })

  it('renders a row with the player name, position and real stat values', () => {
    render(<SeasonStatsTable rows={[makeRow()]} />)

    expect(screen.getByText('Salah')).toBeInTheDocument()
    expect(screen.getByText('Delantero')).toBeInTheDocument()
    expect(screen.getByText('2400')).toBeInTheDocument()
    expect(screen.getByText('18')).toBeInTheDocument()
    expect(screen.getByText('82.5%')).toBeInTheDocument()
    expect(screen.getByText('2')).toBeInTheDocument()
    expect(screen.getByText('0')).toBeInTheDocument()
  })

  it('preserves row order as received (server pre-sorts by minutes played)', () => {
    const rows = [
      makeRow({ id: 1, player: { id: 10, name: 'A', short_name: 'A', position: 'FW', photo: null }, minutes_played: 2400 }),
      makeRow({ id: 2, player: { id: 11, name: 'B', short_name: 'B', position: 'MF', photo: null }, minutes_played: 1200 }),
    ]
    render(<SeasonStatsTable rows={rows} />)

    const cells = screen.getAllByText(/^(2400|1200)$/)
    expect(cells.map((cell) => cell.textContent)).toEqual(['2400', '1200'])
  })

  it('scopes column headers inside the table (not page-wide)', () => {
    render(<SeasonStatsTable rows={[makeRow()]} />)

    const table = screen.getByRole('table')
    expect(within(table).getByRole('columnheader', { name: 'G' })).toBeInTheDocument()
  })
})
