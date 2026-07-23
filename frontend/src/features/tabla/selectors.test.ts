import { describe, expect, it } from 'vitest'
import { filterStandingsBySearch, isTopZone } from './selectors'
import type { StandingRow } from '../../api/types'

function makeRow(position: number, name: string): StandingRow {
  return {
    position,
    team_id: position,
    team: { name, short_name: name, tla: name.slice(0, 3).toUpperCase(), crest_url: null },
    played: 20,
    won: 10,
    drawn: 5,
    lost: 5,
    goals_for: 30,
    goals_against: 20,
    goal_difference: 10,
    points: 35,
    team_stats: null,
  }
}

describe('filterStandingsBySearch', () => {
  const rows = [makeRow(1, 'Real Madrid'), makeRow(2, 'Barcelona')]

  it('returns all rows when the search is empty', () => {
    expect(filterStandingsBySearch(rows, '')).toEqual(rows)
  })

  it('filters by case-insensitive substring match on team name', () => {
    expect(filterStandingsBySearch(rows, 'real').map((r) => r.team.name)).toEqual(['Real Madrid'])
    expect(filterStandingsBySearch(rows, 'REAL').map((r) => r.team.name)).toEqual(['Real Madrid'])
    expect(filterStandingsBySearch(rows, 'rce').map((r) => r.team.name)).toEqual(['Barcelona'])
  })

  it('returns an empty array when nothing matches', () => {
    expect(filterStandingsBySearch(rows, 'liverpool')).toEqual([])
  })
})

describe('isTopZone', () => {
  it('is true for positions 1 through 4 (Champions League qualification zone)', () => {
    expect(isTopZone(1)).toBe(true)
    expect(isTopZone(4)).toBe(true)
  })

  it('is false for position 5 and beyond', () => {
    expect(isTopZone(5)).toBe(false)
    expect(isTopZone(10)).toBe(false)
  })
})
