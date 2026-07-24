import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import { BestPlayers } from './BestPlayers'
import type { BestPlayers as BestPlayersData } from './types'

describe('BestPlayers', () => {
  it('renders both cards when both sides are present', () => {
    const bestPlayers: BestPlayersData = {
      bestHomeTeamPlayer: { player: { name: 'Vinícius Jr.', position: 'FW' }, value: 8.7 },
      bestAwayTeamPlayer: { player: { name: 'Lewandowski', position: 'FW' }, value: 7.9 },
    }

    render(<BestPlayers bestPlayers={bestPlayers} homeTeamName="Real Madrid" awayTeamName="Barcelona" />)

    expect(screen.getByText('Mejores jugadores')).toBeInTheDocument()
    expect(screen.getByText('Vinícius Jr.')).toBeInTheDocument()
    expect(screen.getByText('Lewandowski')).toBeInTheDocument()
    expect(screen.getByText('Real Madrid')).toBeInTheDocument()
    expect(screen.getByText('Barcelona')).toBeInTheDocument()
    expect(screen.getAllByText('FW')).toHaveLength(2)
    expect(screen.getByText('8.7')).toBeInTheDocument()
    expect(screen.getByText('7.9')).toBeInTheDocument()
  })

  it('renders only the home card when only the home side is present', () => {
    const bestPlayers: BestPlayersData = {
      bestHomeTeamPlayer: { player: { name: 'Vinícius Jr.', position: 'FW' }, value: 8.7 },
    }

    render(<BestPlayers bestPlayers={bestPlayers} homeTeamName="Real Madrid" awayTeamName="Barcelona" />)

    expect(screen.getByText('Vinícius Jr.')).toBeInTheDocument()
    expect(screen.queryByText('Lewandowski')).not.toBeInTheDocument()
  })

  it('renders only the away card when only the away side is present', () => {
    const bestPlayers: BestPlayersData = {
      bestAwayTeamPlayer: { player: { name: 'Lewandowski', position: 'FW' }, value: 7.9 },
    }

    render(<BestPlayers bestPlayers={bestPlayers} homeTeamName="Real Madrid" awayTeamName="Barcelona" />)

    expect(screen.getByText('Lewandowski')).toBeInTheDocument()
    expect(screen.queryByText('Vinícius Jr.')).not.toBeInTheDocument()
  })

  it('renders nothing when both sides are absent', () => {
    const { container } = render(
      <BestPlayers bestPlayers={{}} homeTeamName="Real Madrid" awayTeamName="Barcelona" />,
    )

    expect(container).toBeEmptyDOMElement()
  })

  it('does not render a rating pill when value is absent', () => {
    const bestPlayers: BestPlayersData = {
      bestHomeTeamPlayer: { player: { name: 'Vinícius Jr.', position: 'FW' } },
    }

    render(<BestPlayers bestPlayers={bestPlayers} homeTeamName="Real Madrid" awayTeamName="Barcelona" />)

    expect(screen.getByText('Vinícius Jr.')).toBeInTheDocument()
    expect(screen.getByText('FW')).toBeInTheDocument()
  })
})
