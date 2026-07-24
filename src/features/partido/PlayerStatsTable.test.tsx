import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { PlayerStatsTable } from './PlayerStatsTable'
import type { PlayerStatsBySide } from './types'

function makePlayerStats(overrides: Partial<PlayerStatsBySide> = {}): PlayerStatsBySide {
  return {
    home: [
      {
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
      },
    ],
    away: [
      {
        player_id: 2,
        name: 'Lewandowski',
        position: 'FW',
        started: true,
        substitute: false,
        minutes_played: 90,
        rating: 7.9,
        goals: 1,
        assists: 0,
        xg: 0.6,
        xa: null,
        shots: 3,
        key_passes: 1,
        tackles: 0,
      },
    ],
    ...overrides,
  }
}

describe('PlayerStatsTable', () => {
  it('renders the home team table by default', () => {
    render(
      <PlayerStatsTable playerStats={makePlayerStats()} homeTeamName="Real Madrid" awayTeamName="Barcelona" />,
    )

    expect(screen.getByText('Estadísticas de jugadores')).toBeInTheDocument()
    expect(screen.getByText('Vinícius Jr.')).toBeInTheDocument()
    expect(screen.queryByText('Lewandowski')).not.toBeInTheDocument()
  })

  it('switches to the away team table when Visitante is clicked', async () => {
    const user = userEvent.setup()
    render(
      <PlayerStatsTable playerStats={makePlayerStats()} homeTeamName="Real Madrid" awayTeamName="Barcelona" />,
    )

    await user.click(screen.getByRole('button', { name: /visitante/i }))

    expect(screen.getByText('Lewandowski')).toBeInTheDocument()
    expect(screen.queryByText('Vinícius Jr.')).not.toBeInTheDocument()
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

  it('renders minutes played, rating, and xG/xA with 2-decimal formatting', () => {
    render(
      <PlayerStatsTable playerStats={makePlayerStats()} homeTeamName="Real Madrid" awayTeamName="Barcelona" />,
    )

    expect(screen.getByText('90')).toBeInTheDocument()
    expect(screen.getByText('8.7')).toBeInTheDocument()
    expect(screen.getByText('0.80')).toBeInTheDocument()
    expect(screen.getByText('0.40')).toBeInTheDocument()
  })

  it('shows a placeholder for a null xA value', async () => {
    const user = userEvent.setup()
    render(
      <PlayerStatsTable playerStats={makePlayerStats()} homeTeamName="Real Madrid" awayTeamName="Barcelona" />,
    )

    await user.click(screen.getByRole('button', { name: /visitante/i }))

    expect(screen.getByText('—')).toBeInTheDocument()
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
