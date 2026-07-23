import { describe, expect, it } from 'vitest'
import { matchStatRows, prepartidoRows, statBarPct, timelineEntries } from './selectors'
import type { MatchDetailFull, MatchIncident } from './types'

function makeMatch(overrides: Partial<MatchDetailFull> = {}): MatchDetailFull {
  return {
    id: 1,
    competition_id: 1,
    season: 2026,
    matchday: 10,
    home_team: { id: 1, name: 'Real Madrid', tla: 'RMA', crest_url: null },
    away_team: { id: 2, name: 'Barcelona', tla: 'FCB', crest_url: null },
    utc_date: '2026-07-23T18:00:00Z',
    status: 'FINISHED',
    home_score: 2,
    away_score: 1,
    result: 'H',
    total_goals: 3,
    both_teams_scored: true,
    xg_total: 3.7,
    xg_difference: 0.9,
    incidents: [],
    odds: null,
    prediction: null,
    ...overrides,
  }
}

describe('matchStatRows', () => {
  it('derives real home/away xG from the aggregate xg_total/xg_difference', () => {
    const rows = matchStatRows(makeMatch({ xg_total: 3.7, xg_difference: 0.9 }))
    const xgRow = rows.find((r) => r.label === 'xG')

    expect(xgRow?.home).toBeCloseTo(2.3)
    expect(xgRow?.away).toBeCloseTo(1.4)
  })

  it('renders every other row as null (N/D) — no per-side data exposed by this endpoint', () => {
    const rows = matchStatRows(makeMatch())
    const others = rows.filter((r) => r.label !== 'xG')

    expect(others).toHaveLength(5)
    for (const row of others) {
      expect(row.home).toBeNull()
      expect(row.away).toBeNull()
    }
  })

  it('renders xG as null too when the aggregate itself is null', () => {
    const rows = matchStatRows(makeMatch({ xg_total: null, xg_difference: null }))
    const xgRow = rows.find((r) => r.label === 'xG')

    expect(xgRow?.home).toBeNull()
    expect(xgRow?.away).toBeNull()
  })
})

describe('prepartidoRows', () => {
  it('returns 3 rows, all N/D — no per-team season aggregate in this endpoint', () => {
    const rows = prepartidoRows()

    expect(rows).toHaveLength(3)
    for (const row of rows) {
      expect(row.home).toBeNull()
      expect(row.away).toBeNull()
    }
  })
})

describe('statBarPct', () => {
  it('computes a proportional split', () => {
    expect(statBarPct(60, 40)).toEqual({ homePct: 60, awayPct: 40 })
  })

  it('falls back to a neutral 50/50 split when both sides are zero', () => {
    expect(statBarPct(0, 0)).toEqual({ homePct: 50, awayPct: 50 })
  })
})

describe('timelineEntries', () => {
  function makeIncident(overrides: Partial<MatchIncident>): MatchIncident {
    return {
      id: 1,
      incident_type: 'goal',
      time: 10,
      time_added: null,
      is_home: true,
      team_id: 1,
      player_name: 'Vinícius Jr.',
      description: null,
      score_home: 1,
      score_away: 0,
      ...overrides,
    }
  }

  it('orders entries by minute, then added time', () => {
    const incidents = [
      makeIncident({ id: 1, time: 70 }),
      makeIncident({ id: 2, time: 12 }),
      makeIncident({ id: 3, time: 45, time_added: 2 }),
      makeIncident({ id: 4, time: 45, time_added: 1 }),
    ]

    const entries = timelineEntries(incidents, 'Real Madrid', 'Barcelona')

    expect(entries.map((e) => e.key)).toEqual([2, 4, 3, 1])
  })

  it('prefers the real description text when present', () => {
    const entries = timelineEntries(
      [makeIncident({ description: 'Gol de Vinícius Jr. (Real Madrid)' })],
      'Real Madrid',
      'Barcelona',
    )

    expect(entries[0].text).toBe('Gol de Vinícius Jr. (Real Madrid)')
  })

  it('falls back to a constructed label using player_name + team side when there is no description', () => {
    const entries = timelineEntries(
      [makeIncident({ description: null, player_name: 'Araujo', incident_type: 'yellowCard', is_home: false })],
      'Real Madrid',
      'Barcelona',
    )

    expect(entries[0].text).toBe('Amarilla: Araujo (Barcelona)')
  })

  it('falls back further to a generic team-only label when neither description nor player_name exist (substitutions)', () => {
    const entries = timelineEntries(
      [makeIncident({ description: null, player_name: null, incident_type: 'substitution', is_home: true })],
      'Real Madrid',
      'Barcelona',
    )

    expect(entries[0].text).toBe('Sustitución (Real Madrid)')
  })

  it('formats minute with added time when present', () => {
    const entries = timelineEntries([makeIncident({ time: 45, time_added: 2 })], 'Real Madrid', 'Barcelona')

    expect(entries[0].minuteLabel).toBe("45+2'")
  })
})
