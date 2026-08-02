import { describe, expect, it } from 'vitest'
import { formSquares, POSITION_LABEL, seasonTotals } from './selectors'
import type { SeasonPlayerStats, SquadPlayer } from './types'

describe('POSITION_LABEL', () => {
  it('maps position codes to Spanish labels', () => {
    expect(POSITION_LABEL).toMatchObject({ GK: 'Arquero', DF: 'Defensor', MF: 'Mediocampista', FW: 'Delantero' })
  })
})

describe('formSquares', () => {
  it('maps W/D/L to the Spanish V/E/D letters in the same order', () => {
    expect(formSquares('WDL').map((s) => s.letter)).toEqual(['V', 'E', 'D'])
  })

  it('gives each letter its precedent color mapping (win=accent, draw=draw, loss=loss)', () => {
    const [win, draw, loss] = formSquares('WDL')
    expect(win.barClass).toContain('accent')
    expect(draw.barClass).toContain('draw')
    expect(loss.barClass).toContain('loss')
  })

  it('returns an empty array for an empty form string', () => {
    expect(formSquares('')).toEqual([])
  })
})

function makePlayer(overrides: Partial<SquadPlayer> = {}): SquadPlayer {
  return { id: 1, name: 'Mohamed Salah', short_name: 'Salah', position: 'FW', photo: null, ...overrides }
}

function makeStatsRow(overrides: Partial<SeasonPlayerStats> = {}): SeasonPlayerStats {
  return {
    id: 1,
    season: 2025,
    player: makePlayer(),
    matches_played: 28,
    minutes_played: 2400,
    starts: 27,
    goals: 18,
    assists: 9,
    penalties_scored: 3,
    penalties_attempted: 3,
    shots_total: 90,
    shots_on_target: 45,
    shot_accuracy_pct: 50.0,
    passes_attempted: 800,
    key_passes: 40,
    pass_completion_pct: 82.5,
    tackles: 12,
    interceptions: 8,
    blocks: 3,
    dribbles_attempted: 60,
    dribbles_completed: 30,
    dribble_success_pct: 50.0,
    fouls_committed: 10,
    fouls_drawn: 20,
    yellow_cards: 2,
    red_cards: 0,
    saves: null,
    goals_conceded: null,
    pens_saved: null,
    ...overrides,
  }
}

describe('seasonTotals', () => {
  it('sums goals and assists across all rows', () => {
    const totals = seasonTotals([
      makeStatsRow({ id: 1, goals: 18, assists: 9 }),
      makeStatsRow({ id: 2, goals: 5, assists: 3 }),
    ])
    expect(totals).toEqual({ goals: 23, assists: 12 })
  })

  it('returns zero totals for an empty array', () => {
    expect(seasonTotals([])).toEqual({ goals: 0, assists: 0 })
  })
})

