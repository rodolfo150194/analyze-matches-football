import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import { Lineups } from './Lineups'
import type { LineupsBySide } from './types'

function makeLineups(overrides: Partial<LineupsBySide> = {}): LineupsBySide {
  return {
    home: [
      { player_api_id: 1, player_name: 'Home Starter', shirt_number: 9, position: 'F', started: true },
      { player_api_id: 2, player_name: 'Home Sub', shirt_number: 20, position: 'M', started: false },
    ],
    away: [
      { player_api_id: 3, player_name: 'Away Starter', shirt_number: 7, position: 'F', started: true },
    ],
    ...overrides,
  }
}

describe('Lineups', () => {
  it('renders the section title and both team names', () => {
    render(<Lineups lineups={makeLineups()} homeTeamName="Real Madrid" awayTeamName="Barcelona" />)

    expect(screen.getByText('Alineaciones')).toBeInTheDocument()
    expect(screen.getByText('Real Madrid')).toBeInTheDocument()
    expect(screen.getByText('Barcelona')).toBeInTheDocument()
  })

  it('splits players into Titulares and Suplentes per side', () => {
    render(<Lineups lineups={makeLineups()} homeTeamName="Real Madrid" awayTeamName="Barcelona" />)

    expect(screen.getByText('Home Starter')).toBeInTheDocument()
    expect(screen.getByText('Home Sub')).toBeInTheDocument()
    expect(screen.getByText('Away Starter')).toBeInTheDocument()
    expect(screen.getAllByText('Titulares')).toHaveLength(2)
    expect(screen.getAllByText('Suplentes')).toHaveLength(2)
  })

  it('shows shirt numbers and positions', () => {
    render(<Lineups lineups={makeLineups()} homeTeamName="Real Madrid" awayTeamName="Barcelona" />)

    expect(screen.getByText('9')).toBeInTheDocument()
    expect(screen.getByText('7')).toBeInTheDocument()
  })

  it('renders nothing when both sides are empty', () => {
    const { container } = render(
      <Lineups lineups={{ home: [], away: [] }} homeTeamName="Real Madrid" awayTeamName="Barcelona" />,
    )

    expect(container).toBeEmptyDOMElement()
  })
})
