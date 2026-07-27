import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import {
  FixtureContext,
  formatAdjacentOpponent,
  formatDaysUntilNext,
  formatRestDays,
  shouldFlagDifferentLeagueType,
  stakesLabel,
} from './FixtureContext'
import type { AdjacentMatch, FixtureContext as FixtureContextData, FixtureContextSide } from './types'
import type { TeamMini } from '../home/types'

const homeTeam: TeamMini = { id: 1, name: 'Real Madrid', tla: 'RMA', crest_url: null }
const awayTeam: TeamMini = { id: 2, name: 'Barcelona', tla: 'BAR', crest_url: null }

function makeAdjacentMatch(overrides: Partial<AdjacentMatch> = {}): AdjacentMatch {
  return {
    match_id: 10,
    utc_date: '2026-08-01T00:00:00Z',
    opponent: { id: 3, name: 'Sevilla' },
    competition: { id: 1, name: 'La Liga', code: 'PD', league_type: 'League' },
    different_competition: false,
    different_league_type: false,
    opponent_standing: null,
    opponent_stakes: null,
    ...overrides,
  }
}

function makeSide(overrides: Partial<FixtureContextSide> = {}): FixtureContextSide {
  return {
    rest_days_since_prev: 5,
    days_until_next: 6,
    previous: makeAdjacentMatch(),
    next: makeAdjacentMatch({ match_id: 11 }),
    ...overrides,
  }
}

describe('formatRestDays', () => {
  it('formats a known rest-day count', () => {
    expect(formatRestDays(5)).toBe('Descanso: 5 días')
  })

  it('uses singular for 1 day', () => {
    expect(formatRestDays(1)).toBe('Descanso: 1 día')
  })

  it('shows a fixed message when there is no previous match on record', () => {
    expect(formatRestDays(null)).toBe('Sin partido previo registrado')
  })
})

describe('formatDaysUntilNext', () => {
  it('formats a known days-until-next count', () => {
    expect(formatDaysUntilNext(6)).toBe('Próximo partido en 6 días')
  })

  it('uses singular for 1 day', () => {
    expect(formatDaysUntilNext(1)).toBe('Próximo partido en 1 día')
  })

  it('shows a fixed message when there is no next scheduled match', () => {
    expect(formatDaysUntilNext(null)).toBe('Sin próximo partido programado')
  })
})

describe('formatAdjacentOpponent', () => {
  it('shows only the opponent when it is the same competition', () => {
    expect(formatAdjacentOpponent(makeAdjacentMatch({ different_competition: false }))).toBe('vs Sevilla')
  })

  it('appends the competition name when it differs from the current match', () => {
    expect(
      formatAdjacentOpponent(
        makeAdjacentMatch({
          different_competition: true,
          competition: { id: 2, name: 'Copa del Rey', code: 'CDR', league_type: 'Cup' },
        }),
      ),
    ).toBe('vs Sevilla (Copa del Rey)')
  })
})

describe('shouldFlagDifferentLeagueType', () => {
  it('flags when different_league_type is true and the adjacent competition league_type is known', () => {
    expect(
      shouldFlagDifferentLeagueType(
        makeAdjacentMatch({ different_league_type: true, competition: { id: 2, name: 'Copa del Rey', code: 'CDR', league_type: 'Cup' } }),
      ),
    ).toBe(true)
  })

  it('does not flag when different_league_type is false', () => {
    expect(shouldFlagDifferentLeagueType(makeAdjacentMatch({ different_league_type: false }))).toBe(false)
  })

  it('does not flag when the adjacent competition league_type is null, even if different_league_type is true (avoids false positives from unsynced data)', () => {
    expect(
      shouldFlagDifferentLeagueType(
        makeAdjacentMatch({
          different_league_type: true,
          competition: { id: 2, name: 'Copa del Rey', code: 'CDR', league_type: null },
        }),
      ),
    ).toBe(false)
  })
})

describe('stakesLabel', () => {
  it('labels relegation stakes', () => {
    expect(stakesLabel('relegation')).toBe('Pelea descenso')
  })

  it('labels title stakes', () => {
    expect(stakesLabel('title')).toBe('Pelea título')
  })

  it('returns null when there are no stakes', () => {
    expect(stakesLabel(null)).toBeNull()
  })
})

describe('FixtureContext component', () => {
  it('renders nothing when fixtureContext is null', () => {
    const { container } = render(
      <FixtureContext fixtureContext={null} homeTeam={homeTeam} awayTeam={awayTeam} />,
    )
    expect(container).toBeEmptyDOMElement()
  })

  it('renders rest days and adjacent match info for both sides', () => {
    const data: FixtureContextData = { home: makeSide(), away: makeSide({ rest_days_since_prev: 3, days_until_next: 9 }) }
    render(<FixtureContext fixtureContext={data} homeTeam={homeTeam} awayTeam={awayTeam} />)

    expect(screen.getByText('Contexto de calendario')).toBeInTheDocument()
    expect(screen.getByText('Descanso: 5 días')).toBeInTheDocument()
    expect(screen.getByText('Descanso: 3 días')).toBeInTheDocument()
    expect(screen.getAllByText(/vs Sevilla/).length).toBeGreaterThan(0)
  })

  it('shows the "no adjacent match yet" fallback text when a side has no previous or next match', () => {
    const emptySide: FixtureContextSide = {
      rest_days_since_prev: null,
      days_until_next: null,
      previous: null,
      next: null,
    }
    const data: FixtureContextData = { home: emptySide, away: makeSide() }
    render(<FixtureContext fixtureContext={data} homeTeam={homeTeam} awayTeam={awayTeam} />)

    expect(screen.getByText('Sin partido previo registrado')).toBeInTheDocument()
    expect(screen.getByText('Sin próximo partido programado')).toBeInTheDocument()
  })

  it('shows a stakes badge when the adjacent opponent is in relegation zone', () => {
    const data: FixtureContextData = {
      home: makeSide({
        next: makeAdjacentMatch({
          match_id: 12,
          opponent_stakes: 'relegation',
          opponent_standing: { rank: 18, description: 'Relegation Round' },
        }),
      }),
      away: makeSide(),
    }
    render(<FixtureContext fixtureContext={data} homeTeam={homeTeam} awayTeam={awayTeam} />)

    expect(screen.getByText('Pelea descenso')).toBeInTheDocument()
  })
})
