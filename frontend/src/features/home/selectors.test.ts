import { describe, expect, it } from 'vitest'
import { scoreLabel, selectFeaturedMatch, selectLiveMatches, statusLabel, topStandingsRows } from './selectors'
import type { MatchListItem, StandingRow } from './types'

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

function makeStandingRow(position: number): StandingRow {
  return {
    position,
    team_id: position,
    team: { name: `Team ${position}`, short_name: `T${position}`, tla: `T${position}`, crest_url: null },
    played: 10,
    won: 5,
    drawn: 2,
    lost: 3,
    goals_for: 15,
    goals_against: 10,
    goal_difference: 5,
    points: 17,
    team_stats: null,
  }
}

describe('selectFeaturedMatch', () => {
  it('prefers an IN_PLAY match over anything else', () => {
    const matches = [
      makeMatch({ id: 1, status: 'FINISHED', utc_date: '2026-01-05T00:00:00Z' }),
      makeMatch({ id: 2, status: 'IN_PLAY', utc_date: '2026-01-03T00:00:00Z' }),
      makeMatch({ id: 3, status: 'SCHEDULED', utc_date: '2026-01-10T00:00:00Z' }),
    ]

    expect(selectFeaturedMatch(matches)?.id).toBe(2)
  })

  it('falls back to the most recently played FINISHED match when nothing is live', () => {
    const matches = [
      makeMatch({ id: 1, status: 'FINISHED', utc_date: '2026-01-01T00:00:00Z' }),
      makeMatch({ id: 2, status: 'FINISHED', utc_date: '2026-01-05T00:00:00Z' }),
    ]

    expect(selectFeaturedMatch(matches)?.id).toBe(2)
  })

  it('returns null when there are no matches at all', () => {
    expect(selectFeaturedMatch([])).toBeNull()
  })

  it('returns null when only SCHEDULED matches exist (no reliable "soonest" ordering from the API)', () => {
    const matches = [
      makeMatch({ id: 1, status: 'SCHEDULED', utc_date: '2027-05-30T00:00:00Z' }),
      makeMatch({ id: 2, status: 'SCHEDULED', utc_date: '2027-05-30T00:00:00Z' }),
    ]

    expect(selectFeaturedMatch(matches)).toBeNull()
  })
})

describe('selectLiveMatches', () => {
  it('excludes the featured match id and caps the result at the limit', () => {
    const matches = [1, 2, 3, 4, 5, 6].map((id) => makeMatch({ id }))

    expect(selectLiveMatches(matches, 3, 4).map((m) => m.id)).toEqual([1, 2, 4, 5])
  })

  it('keeps all matches when featuredMatchId is null', () => {
    const matches = [1, 2].map((id) => makeMatch({ id }))

    expect(selectLiveMatches(matches, null, 5).map((m) => m.id)).toEqual([1, 2])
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

describe('topStandingsRows', () => {
  it('returns only the first N rows, preserving order', () => {
    const rows = [1, 2, 3, 4, 5].map(makeStandingRow)

    expect(topStandingsRows(rows).map((r) => r.position)).toEqual([1, 2, 3, 4])
  })

  it('returns fewer rows than the limit when input is smaller', () => {
    const rows = [1, 2].map(makeStandingRow)

    expect(topStandingsRows(rows).map((r) => r.position)).toEqual([1, 2])
  })
})
