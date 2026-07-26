import { describe, expect, it } from 'vitest'
import {
  filterCountryGroupsByTrend,
  groupMatchesByCountryLeague,
  matchTrendIndicator,
  scoreLabel,
  statusLabel,
} from './selectors'
import type { Competition } from '../../api/types'
import type { MatchListItem, MatchTrends, MatchTrendsByMatch } from './types'

function makeMatch(overrides: Partial<MatchListItem>): MatchListItem {
  return {
    id: 1,
    competition_id: 1,
    season: 2026,
    matchday: 1,
    home_team: { id: 1, name: 'Home', tla: 'HOM', crest_url: null },
    away_team: { id: 2, name: 'Away', tla: 'AWY', crest_url: null },
    utc_date: '2026-01-01T00:00:00Z',
    status: 'SCHEDULED',
    home_score: null,
    away_score: null,
    result: null,
    ...overrides,
  }
}

function makeCompetition(overrides: Partial<Competition>): Competition {
  return {
    id: 1,
    name: 'Premier League',
    code: 'PL',
    country: 'England',
    country_code: 'GB',
    country_flag: null,
    logo_url: null,
    current_season: 2025,
    ...overrides,
  }
}

describe('groupMatchesByCountryLeague', () => {
  it('groups matches under their country and league', () => {
    const premierLeague = makeCompetition({ id: 1, name: 'Premier League', country: 'England' })
    const laLiga = makeCompetition({ id: 2, name: 'LaLiga', country: 'Spain' })
    const matches = [
      makeMatch({ id: 1, competition_id: 1 }),
      makeMatch({ id: 2, competition_id: 2 }),
    ]

    const groups = groupMatchesByCountryLeague(matches, [premierLeague, laLiga])

    expect(groups.map((g) => g.country)).toEqual(['England', 'Spain'])
    expect(groups[0].leagues[0].competition.name).toBe('Premier League')
    expect(groups[0].leagues[0].matches.map((m) => m.id)).toEqual([1])
  })

  it('groups multiple leagues from the same country together', () => {
    const premierLeague = makeCompetition({ id: 1, name: 'Premier League', country: 'England' })
    const championship = makeCompetition({ id: 2, name: 'Championship', country: 'England' })
    const matches = [
      makeMatch({ id: 1, competition_id: 1 }),
      makeMatch({ id: 2, competition_id: 2 }),
    ]

    const groups = groupMatchesByCountryLeague(matches, [premierLeague, championship])

    expect(groups).toHaveLength(1)
    expect(groups[0].country).toBe('England')
    // Sorted alphabetically within the country: Championship before Premier League.
    expect(groups[0].leagues.map((l) => l.competition.name)).toEqual(['Championship', 'Premier League'])
  })

  it('sorts matches within a league by kickoff time ascending', () => {
    const competition = makeCompetition({ id: 1 })
    const matches = [
      makeMatch({ id: 1, competition_id: 1, utc_date: '2026-01-01T18:00:00Z' }),
      makeMatch({ id: 2, competition_id: 1, utc_date: '2026-01-01T12:00:00Z' }),
    ]

    const groups = groupMatchesByCountryLeague(matches, [competition])

    expect(groups[0].leagues[0].matches.map((m) => m.id)).toEqual([2, 1])
  })

  it('skips matches whose competition is not in the provided list', () => {
    const matches = [makeMatch({ id: 1, competition_id: 999 })]

    expect(groupMatchesByCountryLeague(matches, [])).toEqual([])
  })

  it('returns an empty list when there are no matches', () => {
    expect(groupMatchesByCountryLeague([], [makeCompetition({})])).toEqual([])
  })
})

describe('scoreLabel', () => {
  it('formats a played match as "home – away"', () => {
    expect(scoreLabel(makeMatch({ home_score: 2, away_score: 1 }))).toBe('2 – 1')
  })

  it('falls back to "vs" before kickoff (null scores)', () => {
    expect(scoreLabel(makeMatch({ home_score: null, away_score: null }))).toBe('vs')
  })
})

describe('statusLabel', () => {
  it('labels an IN_PLAY match as "EN VIVO" in the accent color', () => {
    expect(statusLabel(makeMatch({ status: 'IN_PLAY' }))).toEqual({
      text: 'EN VIVO',
      className: 'text-accent',
    })
  })

  it('labels a FINISHED match as "FINALIZADO"', () => {
    expect(statusLabel(makeMatch({ status: 'FINISHED' })).text).toBe('FINALIZADO')
  })

  it('labels a CANCELLED match as "CANCELADO" in the loss color', () => {
    expect(statusLabel(makeMatch({ status: 'CANCELLED' }))).toEqual({
      text: 'CANCELADO',
      className: 'text-loss',
    })
  })

  it('labels a SCHEDULED match with its localized kickoff time', () => {
    const result = statusLabel(makeMatch({ status: 'SCHEDULED', utc_date: '2026-01-01T18:30:00Z' }))
    expect(result.className).toBe('text-info')
    expect(result.text).toMatch(/\d{1,2}:\d{2}/)
  })
})

function makeTrendValue(overrides: Partial<MatchTrends['over_25']> = {}): MatchTrends['over_25'] {
  return { home: 0.8, away: 0.8, home_active: true, away_active: true, both: true, ...overrides }
}

function makeMatchTrends(overrides: Partial<MatchTrends> = {}): MatchTrends {
  const inactive = makeTrendValue({ home: 0, away: 0, home_active: false, away_active: false, both: false })
  return {
    over_15: inactive,
    over_25: inactive,
    btts: inactive,
    corners: inactive,
    cards: inactive,
    shots_on_target: inactive,
    win_streak: inactive,
    lose_streak: inactive,
    ...overrides,
  }
}

describe('matchTrendIndicator', () => {
  it('returns null when the match has no trends data (still loading)', () => {
    expect(matchTrendIndicator(makeMatch({ id: 1 }), {}, 'over_25')).toBeNull()
  })

  it('returns null when neither team clears the threshold', () => {
    const trends: MatchTrendsByMatch = { 1: makeMatchTrends() }
    expect(matchTrendIndicator(makeMatch({ id: 1 }), trends, 'over_25')).toBeNull()
  })

  it('returns both: true when both teams clear the threshold', () => {
    const trends: MatchTrendsByMatch = {
      1: makeMatchTrends({ over_25: makeTrendValue({ both: true }) }),
    }
    expect(matchTrendIndicator(makeMatch({ id: 1 }), trends, 'over_25')).toEqual({
      active: true,
      both: true,
    })
  })

  it('returns both: false when only one team clears the threshold', () => {
    const trends: MatchTrendsByMatch = {
      1: makeMatchTrends({
        over_25: makeTrendValue({ home_active: true, away_active: false, both: false }),
      }),
    }
    expect(matchTrendIndicator(makeMatch({ id: 1 }), trends, 'over_25')).toEqual({
      active: true,
      both: false,
    })
  })
})

describe('filterCountryGroupsByTrend', () => {
  const premierLeague = makeCompetition({ id: 1, name: 'Premier League', country: 'England' })

  it('returns the groups unchanged when no trend is selected', () => {
    const matches = [makeMatch({ id: 1, competition_id: 1 })]
    const groups = groupMatchesByCountryLeague(matches, [premierLeague])

    expect(filterCountryGroupsByTrend(groups, {}, null)).toBe(groups)
  })

  it('drops matches without an active trend for the selected market', () => {
    const matches = [
      makeMatch({ id: 1, competition_id: 1 }),
      makeMatch({ id: 2, competition_id: 1 }),
    ]
    const groups = groupMatchesByCountryLeague(matches, [premierLeague])
    const trends: MatchTrendsByMatch = {
      1: makeMatchTrends({ over_25: makeTrendValue({ both: true }) }),
      2: makeMatchTrends(),
    }

    const filtered = filterCountryGroupsByTrend(groups, trends, 'over_25')

    expect(filtered[0].leagues[0].matches.map((m) => m.id)).toEqual([1])
  })

  it('drops a league/country section entirely when it has no matching matches', () => {
    const matches = [makeMatch({ id: 1, competition_id: 1 })]
    const groups = groupMatchesByCountryLeague(matches, [premierLeague])
    const trends: MatchTrendsByMatch = { 1: makeMatchTrends() }

    expect(filterCountryGroupsByTrend(groups, trends, 'over_25')).toEqual([])
  })
})
