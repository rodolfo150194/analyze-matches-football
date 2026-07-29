import { describe, expect, it } from 'vitest'
import { CATEGORY_TABS, CATEGORY_COLUMNS } from './playerStatColumns'
import type { PlayerMatchStats } from './types'

const VALID_PLAYER_MATCH_STATS_KEYS: (keyof PlayerMatchStats)[] = [
  'player_id',
  'name',
  'position',
  'started',
  'substitute',
  'minutes_played',
  'rating',
  'goals',
  'assists',
  'xg',
  'xa',
  'shots',
  'key_passes',
  'tackles',
  'shirt_number',
  'yellow_card',
  'red_card',
  'shots_on_target',
  'passes_attempted',
  'interceptions',
  'blocked_shots',
  'duels_won',
  'duels_lost',
  'dribbles_successful',
  'dribbles_attempted',
  'was_fouled',
  'fouls_committed',
  'offsides',
  'saves',
]

describe('playerStatColumns', () => {
  it('has exactly 6 category tabs: tiros, pases, defensivas, duelos, disciplina, portero', () => {
    expect(CATEGORY_TABS).toHaveLength(6)
    expect(CATEGORY_TABS.map((tab) => tab.id)).toEqual([
      'tiros',
      'pases',
      'defensivas',
      'duelos',
      'disciplina',
      'portero',
    ])
  })

  it('has a CATEGORY_COLUMNS entry for every CATEGORY_TABS id', () => {
    CATEGORY_TABS.forEach((tab) => {
      expect(CATEGORY_COLUMNS[tab.id]).toBeDefined()
      expect(CATEGORY_COLUMNS[tab.id].length).toBeGreaterThan(0)
    })
  })

  it('only uses valid PlayerMatchStats keys for every column', () => {
    Object.values(CATEGORY_COLUMNS).forEach((columns) => {
      columns.forEach((column) => {
        expect(VALID_PLAYER_MATCH_STATS_KEYS).toContain(column.key)
      })
    })
  })

  it('does not reuse a stat key across categories (excluding identity fields)', () => {
    const identityFields = new Set(['shirt_number', 'name', 'position'])
    const seen = new Set<string>()
    Object.values(CATEGORY_COLUMNS).forEach((columns) => {
      columns.forEach((column) => {
        if (identityFields.has(column.key as string)) return
        expect(seen.has(column.key as string)).toBe(false)
        seen.add(column.key as string)
      })
    })
  })

  it("portero category's only column is saves", () => {
    expect(CATEGORY_COLUMNS.portero.map((column) => column.key)).toEqual(['saves'])
  })
})
