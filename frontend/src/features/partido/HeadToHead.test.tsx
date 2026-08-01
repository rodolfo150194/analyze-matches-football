import { describe, expect, it } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { HeadToHead } from './HeadToHead'
import type { HeadToHead as HeadToHeadData } from './types'
import type { TeamMini } from '../home/types'

const homeTeam: TeamMini = { id: 1, name: 'Real Madrid', tla: 'RMA', crest_url: null }
const awayTeam: TeamMini = { id: 2, name: 'Barcelona', tla: 'FCB', crest_url: null }

describe('HeadToHead', () => {
  it('renders the aggregate summary and recent meetings', () => {
    const headToHead: HeadToHeadData = {
      source: 'computed',
      home_wins: 3,
      draws: 1,
      away_wins: 2,
      total: 6,
      home_goals: null,
      away_goals: null,
      recent: [
        {
          key: 'm-10',
          date: '2025-01-15T20:00:00Z',
          home_team_id: 1,
          away_team_id: 2,
          home_score: 2,
          away_score: 1,
        },
        {
          key: 'm-9',
          date: '2024-08-20T18:00:00Z',
          home_team_id: 2,
          away_team_id: 1,
          home_score: 0,
          away_score: 0,
        },
      ],
    }

    render(<HeadToHead headToHead={headToHead} homeTeam={homeTeam} awayTeam={awayTeam} />)

    expect(screen.getByText('Historial de enfrentamientos')).toBeInTheDocument()
    expect(screen.getByText('3')).toBeInTheDocument()
    expect(screen.getByText('1')).toBeInTheDocument()
    expect(screen.getByText('2')).toBeInTheDocument()
    expect(screen.getByText('2 – 1')).toBeInTheDocument()
    expect(screen.getByText('0 – 0')).toBeInTheDocument()
    expect(screen.getByText('últimos 2 de 6')).toBeInTheDocument()
  })

  it('condenses the meeting list inline and opens the full history in a modal', async () => {
    const headToHead: HeadToHeadData = {
      source: 'computed',
      home_wins: 4,
      draws: 1,
      away_wins: 1,
      total: 6,
      home_goals: null,
      away_goals: null,
      recent: Array.from({ length: 6 }, (_, index) => ({
        key: `m-${index}`,
        date: `2025-0${index + 1}-15T20:00:00Z`,
        home_team_id: 1,
        away_team_id: 2,
        home_score: 2,
        away_score: 1,
      })),
    }
    const user = userEvent.setup()

    render(<HeadToHead headToHead={headToHead} homeTeam={homeTeam} awayTeam={awayTeam} />)

    // only the first 4 of 6 meetings render inline
    expect(screen.getAllByText('2 – 1')).toHaveLength(4)

    await user.click(screen.getByRole('button', { name: /ver historial completo/i }))

    const dialog = await screen.findByRole('dialog', { name: 'Historial de enfrentamientos' })
    expect(within(dialog).getAllByText('2 – 1')).toHaveLength(6)

    await user.keyboard('{Escape}')
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('renders nothing when there are no prior meetings', () => {
    const headToHead: HeadToHeadData = {
      source: 'computed', home_wins: 0, draws: 0, away_wins: 0, total: 0,
      home_goals: null, away_goals: null, recent: [],
    }

    const { container } = render(
      <HeadToHead headToHead={headToHead} homeTeam={homeTeam} awayTeam={awayTeam} />,
    )

    expect(container).toBeEmptyDOMElement()
  })

  it('resolves each recent meeting side by team id, regardless of which team hosted', () => {
    const headToHead: HeadToHeadData = {
      source: 'official',
      home_wins: 0,
      draws: 0,
      away_wins: 1,
      total: 1,
      home_goals: 0,
      away_goals: 3,
      recent: [
        {
          key: 'o-0',
          date: '2023-05-01T00:00:00Z',
          home_team_id: 2,
          away_team_id: 1,
          home_score: 3,
          away_score: 0,
        },
      ],
    }

    render(<HeadToHead headToHead={headToHead} homeTeam={homeTeam} awayTeam={awayTeam} />)

    // Both names also appear in the aggregate summary row, so assert
    // presence rather than uniqueness.
    expect(screen.getAllByText('Barcelona').length).toBeGreaterThanOrEqual(1)
    expect(screen.getAllByText('Real Madrid').length).toBeGreaterThanOrEqual(1)
    expect(screen.getByText('3 – 0')).toBeInTheDocument()
    expect(screen.getByText('últimos 1 de 1')).toBeInTheDocument()
  })
})
