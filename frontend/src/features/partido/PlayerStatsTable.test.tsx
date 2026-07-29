import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { PlayerStatsTable } from './PlayerStatsTable'
import type { PlayerMatchStats, PlayerStatsBySide } from './types'

function makePlayer(overrides: Partial<PlayerMatchStats> = {}): PlayerMatchStats {
  return {
    player_id: 1,
    name: 'Vinícius Jr.',
    position: 'FW',
    started: true,
    substitute: false,
    minutes_played: 90,
    rating: 8.7,
    goals: 1,
    assists: 1,
    xg: 0.8,
    xa: 0.4,
    shots: 4,
    key_passes: 3,
    tackles: 1,
    shirt_number: 7,
    yellow_card: false,
    red_card: false,
    shots_on_target: 2,
    passes_attempted: 30,
    interceptions: 0,
    blocked_shots: 0,
    duels_won: 3,
    duels_lost: 2,
    dribbles_successful: 2,
    dribbles_attempted: 4,
    was_fouled: 1,
    fouls_committed: 0,
    offsides: 0,
    ...overrides,
  }
}

function makeGoalkeeper(overrides: Partial<PlayerMatchStats> = {}): PlayerMatchStats {
  return makePlayer({
    player_id: 99,
    name: 'Courtois',
    position: 'G',
    shirt_number: 1,
    xg: null,
    xa: null,
    saves: 4,
    ...overrides,
  })
}

function makeAwayPlayer(overrides: Partial<PlayerMatchStats> = {}): PlayerMatchStats {
  return makePlayer({
    player_id: 2,
    name: 'Lewandowski',
    shirt_number: 9,
    assists: 0,
    xg: 0.6,
    xa: null,
    shots: 3,
    key_passes: 1,
    tackles: 0,
    ...overrides,
  })
}

function makePlayerStats(overrides: Partial<PlayerStatsBySide> = {}): PlayerStatsBySide {
  return {
    home: [makePlayer()],
    away: [makeAwayPlayer()],
    ...overrides,
  }
}

describe('PlayerStatsTable', () => {
  it('renders the home team table by default on the Tiros sub-tab', () => {
    render(
      <PlayerStatsTable playerStats={makePlayerStats()} homeTeamName="Real Madrid" awayTeamName="Barcelona" />,
    )

    expect(screen.getByText('Estadísticas de jugadores')).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: 'Tiros' })).toHaveAttribute('aria-selected', 'true')
    expect(screen.getByText('Vinícius Jr.')).toBeInTheDocument()
    expect(screen.queryByText('Lewandowski')).not.toBeInTheDocument()
    expect(screen.getByRole('columnheader', { name: 'Goles' })).toBeInTheDocument()
    expect(screen.getByRole('columnheader', { name: 'Tiros a puerta' })).toBeInTheDocument()
  })

  it('switches to the away team table when Visitante is clicked, keeping the same category', async () => {
    const user = userEvent.setup()
    render(
      <PlayerStatsTable playerStats={makePlayerStats()} homeTeamName="Real Madrid" awayTeamName="Barcelona" />,
    )

    await user.click(screen.getByRole('tab', { name: 'Pases' }))
    await user.click(screen.getByRole('button', { name: /visitante/i }))

    expect(screen.getByText('Lewandowski')).toBeInTheDocument()
    expect(screen.queryByText('Vinícius Jr.')).not.toBeInTheDocument()
    expect(screen.getByRole('tab', { name: 'Pases' })).toHaveAttribute('aria-selected', 'true')
    expect(screen.getByRole('columnheader', { name: 'Pases clave' })).toBeInTheDocument()
  })

  it('switches back to Local', async () => {
    const user = userEvent.setup()
    render(
      <PlayerStatsTable playerStats={makePlayerStats()} homeTeamName="Real Madrid" awayTeamName="Barcelona" />,
    )

    await user.click(screen.getByRole('button', { name: /visitante/i }))
    await user.click(screen.getByRole('button', { name: /^local$/i }))

    expect(screen.getByText('Vinícius Jr.')).toBeInTheDocument()
  })

  it('clicking Pases swaps visible columns from Tiros to Pases stats', async () => {
    const user = userEvent.setup()
    render(
      <PlayerStatsTable playerStats={makePlayerStats()} homeTeamName="Real Madrid" awayTeamName="Barcelona" />,
    )

    await user.click(screen.getByRole('tab', { name: 'Pases' }))

    expect(screen.getByRole('columnheader', { name: 'Asist.' })).toBeInTheDocument()
    expect(screen.getByRole('columnheader', { name: 'Pases intentados' })).toBeInTheDocument()
    expect(screen.queryByRole('columnheader', { name: 'Goles' })).not.toBeInTheDocument()
  })

  it('clicking Defensivas/Duelos/Disciplina swaps visible columns accordingly', async () => {
    const user = userEvent.setup()
    render(
      <PlayerStatsTable playerStats={makePlayerStats()} homeTeamName="Real Madrid" awayTeamName="Barcelona" />,
    )

    await user.click(screen.getByRole('tab', { name: 'Defensivas' }))
    expect(screen.getByRole('columnheader', { name: 'Intercepciones' })).toBeInTheDocument()

    await user.click(screen.getByRole('tab', { name: 'Duelos' }))
    expect(screen.getByRole('columnheader', { name: 'Duelos ganados' })).toBeInTheDocument()
    expect(screen.queryByRole('columnheader', { name: 'Intercepciones' })).not.toBeInTheDocument()

    await user.click(screen.getByRole('tab', { name: 'Disciplina' }))
    expect(screen.getByRole('columnheader', { name: 'Fueras de juego' })).toBeInTheDocument()
    expect(screen.queryByRole('columnheader', { name: 'Duelos ganados' })).not.toBeInTheDocument()
  })

  it('shows xG on the Tiros tab but not xA', () => {
    render(
      <PlayerStatsTable playerStats={makePlayerStats()} homeTeamName="Real Madrid" awayTeamName="Barcelona" />,
    )

    expect(screen.getByText('0.80')).toBeInTheDocument()
    expect(screen.queryByText('0.40')).not.toBeInTheDocument()
  })

  it('shows xA only after switching to the Pases tab, and not xG', async () => {
    const user = userEvent.setup()
    render(
      <PlayerStatsTable playerStats={makePlayerStats()} homeTeamName="Real Madrid" awayTeamName="Barcelona" />,
    )

    await user.click(screen.getByRole('tab', { name: 'Pases' }))

    expect(screen.getByText('0.40')).toBeInTheDocument()
    expect(screen.queryByText('0.80')).not.toBeInTheDocument()
  })

  it('shows a placeholder for a null xA value on the Pases tab', async () => {
    const user = userEvent.setup()
    render(
      <PlayerStatsTable playerStats={makePlayerStats()} homeTeamName="Real Madrid" awayTeamName="Barcelona" />,
    )

    await user.click(screen.getByRole('button', { name: /visitante/i }))
    await user.click(screen.getByRole('tab', { name: 'Pases' }))

    expect(screen.getByText('—')).toBeInTheDocument()
  })

  it('renders #7 next to the player name (identity block)', () => {
    render(
      <PlayerStatsTable playerStats={makePlayerStats()} homeTeamName="Real Madrid" awayTeamName="Barcelona" />,
    )

    expect(screen.getByText('#7')).toBeInTheDocument()
    expect(screen.getByText('Vinícius Jr.')).toBeInTheDocument()
  })

  it('hides the Portero tab when the current side has no goalkeeper', () => {
    render(
      <PlayerStatsTable playerStats={makePlayerStats()} homeTeamName="Real Madrid" awayTeamName="Barcelona" />,
    )

    expect(screen.queryByRole('tab', { name: 'Portero' })).not.toBeInTheDocument()
  })

  it('shows the Portero tab and only goalkeeper rows when the current side has a goalkeeper', async () => {
    const user = userEvent.setup()
    const stats = makePlayerStats({ home: [makePlayer(), makeGoalkeeper()] })
    render(<PlayerStatsTable playerStats={stats} homeTeamName="Real Madrid" awayTeamName="Barcelona" />)

    const porteroTab = screen.getByRole('tab', { name: 'Portero' })
    await user.click(porteroTab)

    expect(screen.getByText('Courtois')).toBeInTheDocument()
    expect(screen.queryByText('Vinícius Jr.')).not.toBeInTheDocument()
    expect(screen.getByText('4')).toBeInTheDocument()
  })

  it('never renders the Paradas column outside the Portero tab', () => {
    const stats = makePlayerStats({ home: [makePlayer(), makeGoalkeeper()] })
    render(<PlayerStatsTable playerStats={stats} homeTeamName="Real Madrid" awayTeamName="Barcelona" />)

    expect(screen.queryByText(/paradas/i)).not.toBeInTheDocument()
  })

  it('falls back to Tiros when switching from a GK side to a side with no goalkeeper', async () => {
    const user = userEvent.setup()
    const stats = makePlayerStats({ home: [makePlayer(), makeGoalkeeper()] })
    render(<PlayerStatsTable playerStats={stats} homeTeamName="Real Madrid" awayTeamName="Barcelona" />)

    await user.click(screen.getByRole('tab', { name: 'Portero' }))
    await user.click(screen.getByRole('button', { name: /visitante/i }))

    expect(screen.queryByRole('tab', { name: 'Portero' })).not.toBeInTheDocument()
    expect(screen.getByRole('tab', { name: 'Tiros' })).toHaveAttribute('aria-selected', 'true')
    expect(screen.getByRole('columnheader', { name: 'Goles' })).toBeInTheDocument()
    expect(() => screen.getByText('Lewandowski')).not.toThrow()
  })

  it('renders nothing when both sides are empty', () => {
    const { container } = render(
      <PlayerStatsTable
        playerStats={{ home: [], away: [] }}
        homeTeamName="Real Madrid"
        awayTeamName="Barcelona"
      />,
    )

    expect(container).toBeEmptyDOMElement()
  })
})
