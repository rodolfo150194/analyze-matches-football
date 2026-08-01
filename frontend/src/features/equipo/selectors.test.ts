import { describe, expect, it } from 'vitest'
import {
  formSquares,
  formatFixtureDate,
  groupSquadByPosition,
  POSITION_LABEL,
  seasonTotals,
  xgTrendBars,
} from './selectors'
import type { SeasonPlayerStats, SquadPlayer, XgTrendItem } from './types'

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

function makeTrendItem(matchId: number, utcDate: string, xgFor: number | null, xgAgainst: number | null = 1): XgTrendItem {
  return { match_id: matchId, utc_date: utcDate, xg_for: xgFor, xg_against: xgAgainst }
}

describe('xgTrendBars', () => {
  it('reverses the API order (most-recent-first) to chronological (oldest-first)', () => {
    const trend = [
      makeTrendItem(3, '2026-01-03T00:00:00Z', 2.0),
      makeTrendItem(2, '2026-01-02T00:00:00Z', 1.0),
      makeTrendItem(1, '2026-01-01T00:00:00Z', 0.5),
    ]

    expect(xgTrendBars(trend).map((b) => b.matchId)).toEqual([1, 2, 3])
  })

  it('scales both series against the max value across for AND against', () => {
    const trend = [
      makeTrendItem(2, '2026-01-02T00:00:00Z', 1.0, 2.0),
      makeTrendItem(1, '2026-01-01T00:00:00Z', 2.0, 0.5),
    ]

    const bars = xgTrendBars(trend)
    // max across all values is 2.0 (match 1 for, match 2 against)
    expect(bars.find((b) => b.matchId === 1)?.forHeightPct).toBe(100)
    expect(bars.find((b) => b.matchId === 2)?.forHeightPct).toBe(50)
    expect(bars.find((b) => b.matchId === 2)?.againstHeightPct).toBe(100)
    expect(bars.find((b) => b.matchId === 1)?.againstHeightPct).toBe(25)
  })

  it('exposes the raw for/against values alongside the percentages', () => {
    const trend = [makeTrendItem(1, '2026-01-01T00:00:00Z', 1.75, 0.4)]
    const bar = xgTrendBars(trend)[0]
    expect(bar.forValue).toBe(1.75)
    expect(bar.againstValue).toBe(0.4)
  })

  it('floors the height at 8% when every match has 0 xg (avoids invisible bars)', () => {
    const trend = [makeTrendItem(1, '2026-01-01T00:00:00Z', 0, 0)]
    expect(xgTrendBars(trend)[0].forHeightPct).toBe(8)
    expect(xgTrendBars(trend)[0].againstHeightPct).toBe(8)
  })

  it('preserves fewer than 6 entries as-is (no padding)', () => {
    const trend = [makeTrendItem(1, '2026-01-01T00:00:00Z', 1.2)]
    expect(xgTrendBars(trend)).toHaveLength(1)
  })

  it('returns an empty array when there is no xG trend', () => {
    expect(xgTrendBars([])).toEqual([])
  })

  it('coalesces null xG (FINISHED match without xG data) to 0 instead of crashing', () => {
    const trend = [
      makeTrendItem(2, '2026-01-02T00:00:00Z', null, null),
      makeTrendItem(1, '2026-01-01T00:00:00Z', 1.5, null),
    ]

    const bars = xgTrendBars(trend)
    // xgTrendBars reverses to chronological order: match 1 (oldest) first
    expect(bars[0].matchId).toBe(1)
    expect(bars[0].forValue).toBe(1.5)
    expect(bars[0].againstValue).toBe(0)
    expect(bars[1].matchId).toBe(2)
    expect(bars[1].forValue).toBe(0)
    expect(bars[1].againstValue).toBe(0)
    // every bar must be a safe number the renderer can call .toFixed() on
    for (const bar of bars) {
      expect(typeof bar.forValue).toBe('number')
      expect(typeof bar.againstValue).toBe('number')
      expect(typeof bar.forHeightPct).toBe('number')
      expect(typeof bar.againstHeightPct).toBe('number')
    }
  })
})

function makePlayer(overrides: Partial<SquadPlayer> = {}): SquadPlayer {
  return { id: 1, name: 'Mohamed Salah', short_name: 'Salah', position: 'FW', photo: null, ...overrides }
}

describe('groupSquadByPosition', () => {
  it('groups players by position in GK -> DF -> MF -> FW order, dropping empty groups', () => {
    const squad = [makePlayer({ id: 1, position: 'FW' }), makePlayer({ id: 2, position: 'GK' })]

    const groups = groupSquadByPosition(squad)

    expect(groups.map((g) => g.position)).toEqual(['GK', 'FW'])
    expect(groups[0].label).toBe('Arqueros')
    expect(groups[1].label).toBe('Delanteros')
    expect(groups[0].players).toHaveLength(1)
  })

  it('returns an empty array for an empty squad', () => {
    expect(groupSquadByPosition([])).toEqual([])
  })
})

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

describe('formatFixtureDate', () => {
  it('formats a UTC ISO date as DD/MM regardless of local timezone', () => {
    expect(formatFixtureDate('2026-07-26T18:30:00Z')).toBe('26/07')
  })
})
