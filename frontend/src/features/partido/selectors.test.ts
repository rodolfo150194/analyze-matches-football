import { describe, expect, it } from 'vitest'
import {
  bestBookmakerPrice,
  confidenceTone,
  distributionRows,
  firstHalfGoalsDistributionRows,
  firstHalfMatchTotalsRows,
  handicapRows,
  INSIGHT_CATEGORY_LABELS,
  insightScopeRows,
  insightSentence,
  matchStatRows,
  splitTimelineByHalf,
  statBarPct,
  timelineEntries,
} from './selectors'
import type {
  BookmakerOdds,
  InsightCandidate,
  InsightScope,
  MatchDetailFull,
  MatchIncident,
  TendenciasFirstHalfDistribution,
  TendenciasFirstHalfMatchTotals,
  TendenciasHandicap,
  TendenciasStatDistribution,
} from './types'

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
    stats: {
      possession: { home: 58, away: 42 },
      shots: { home: 14, away: 9 },
      shots_on_target: { home: 6, away: 3 },
      shots_off_target: { home: null, away: null },
      shots_blocked: { home: null, away: null },
      corners: { home: 6, away: 4 },
      fouls: { home: null, away: null },
      offsides: { home: null, away: null },
      yellow_cards: { home: null, away: null },
      red_cards: { home: null, away: null },
      hit_woodwork: { home: null, away: null },
      free_kicks_conceded: { home: null, away: null },
      booking_points: { home: null, away: null },
      xg: { home: 2.3, away: 1.4 },
    },
    venue: 'Santiago Bernabéu',
    referee: 'A. Mateu Lahoz',
    attendance: 73000,
    bookmaker_odds: null,
    advanced_data: {
      momentum_graph: null,
      best_players: null,
      lineups: null,
      shotmap_data: null,
      events_data: null,
      lineups_data: null,
      players_data: null,
      injuries_data: null,
      odds_data: null,
    },
    half_time: null,
    head_to_head: {
      source: 'computed', home_wins: 0, draws: 0, away_wins: 0, total: 0,
      home_goals: null, away_goals: null, recent: [],
    },
    player_stats: { home: [], away: [] },
    fixture_context: null,
    injuries: null,
    ...overrides,
  }
}

describe('matchStatRows', () => {
  it('reads Posesión from stats.possession', () => {
    const rows = matchStatRows(makeMatch())
    const row = rows.find((r) => r.label === 'Posesión')

    expect(row?.home).toBe(58)
    expect(row?.away).toBe(42)
  })

  it('reads Tiros from stats.shots', () => {
    const rows = matchStatRows(makeMatch())
    const row = rows.find((r) => r.label === 'Tiros')

    expect(row?.home).toBe(14)
    expect(row?.away).toBe(9)
  })

  it('reads Tiros a puerta from stats.shots_on_target', () => {
    const rows = matchStatRows(makeMatch())
    const row = rows.find((r) => r.label === 'Tiros a puerta')

    expect(row?.home).toBe(6)
    expect(row?.away).toBe(3)
  })

  it('reads xG from stats.xg', () => {
    const rows = matchStatRows(makeMatch())
    const row = rows.find((r) => r.label === 'xG')

    expect(row?.home).toBe(2.3)
    expect(row?.away).toBe(1.4)
  })

  it('reads Córners from stats.corners', () => {
    const rows = matchStatRows(makeMatch())
    const row = rows.find((r) => r.label === 'Córners')

    expect(row?.home).toBe(6)
    expect(row?.away).toBe(4)
  })

  it('reads Faltas as null when stats.fouls is null', () => {
    const rows = matchStatRows(makeMatch())
    const row = rows.find((r) => r.label === 'Faltas')

    expect(row?.home).toBeNull()
    expect(row?.away).toBeNull()
  })

  it('reads Faltas from stats.fouls when populated', () => {
    const rows = matchStatRows(
      makeMatch({ stats: { ...makeMatch().stats, fouls: { home: 11, away: 13 } } }),
    )
    const row = rows.find((r) => r.label === 'Faltas')

    expect(row?.home).toBe(11)
    expect(row?.away).toBe(13)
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

describe('bestBookmakerPrice', () => {
  function makeOdds(overrides: Partial<BookmakerOdds> = {}): BookmakerOdds {
    return {
      source: 'football_data',
      pinnacle_home: null,
      pinnacle_draw: null,
      pinnacle_away: null,
      b365_home: null,
      b365_draw: null,
      b365_away: null,
      avg_home: null,
      avg_draw: null,
      avg_away: null,
      max_home: null,
      max_draw: null,
      max_away: null,
      ...overrides,
    }
  }

  it('prefers pinnacle when present', () => {
    const odds = makeOdds({ pinnacle_home: 1.85, b365_home: 1.9, avg_home: 1.88, max_home: 1.95 })

    expect(bestBookmakerPrice(odds, 'home')).toBe(1.85)
  })

  it('falls back to b365 when pinnacle is missing', () => {
    const odds = makeOdds({ b365_draw: 3.5, avg_draw: 3.4, max_draw: 3.6 })

    expect(bestBookmakerPrice(odds, 'draw')).toBe(3.5)
  })

  it('falls back to avg when pinnacle and b365 are missing', () => {
    const odds = makeOdds({ avg_away: 4.1, max_away: 4.3 })

    expect(bestBookmakerPrice(odds, 'away')).toBe(4.1)
  })

  it('falls back to max when only max is present', () => {
    const odds = makeOdds({ max_home: 2.05 })

    expect(bestBookmakerPrice(odds, 'home')).toBe(2.05)
  })

  it('returns null when no price is present for that side', () => {
    const odds = makeOdds()

    expect(bestBookmakerPrice(odds, 'home')).toBeNull()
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
      player_in_name: null,
      player_out_name: null,
      assist_player_name: null,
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

  it('renders a named substitution using player_in_name/player_out_name when both are present', () => {
    const entries = timelineEntries(
      [
        makeIncident({
          incident_type: 'substitution',
          description: null,
          player_name: null,
          player_in_name: 'Bellingham',
          player_out_name: 'Modrić',
          is_home: true,
        }),
      ],
      'Real Madrid',
      'Barcelona',
    )

    expect(entries[0].text).toBe('Sustitución: Modrić → Bellingham (Real Madrid)')
  })

  it('adds assist_player_name to a goal label when there is no description', () => {
    const entries = timelineEntries(
      [
        makeIncident({
          incident_type: 'goal',
          description: null,
          player_name: 'Vinícius Jr.',
          assist_player_name: 'Bellingham',
          is_home: true,
        }),
      ],
      'Real Madrid',
      'Barcelona',
    )

    expect(entries[0].text).toBe('Gol: Vinícius Jr. (Real Madrid) — asistencia de Bellingham')
  })

  it('formats minute with added time when present', () => {
    const entries = timelineEntries([makeIncident({ time: 45, time_added: 2 })], 'Real Madrid', 'Barcelona')

    expect(entries[0].minuteLabel).toBe("45+2'")
  })

  it('exposes the raw incident minute (ignoring added time) on each entry', () => {
    const entries = timelineEntries([makeIncident({ time: 45, time_added: 2 })], 'Real Madrid', 'Barcelona')

    expect(entries[0].minute).toBe(45)
  })
})

describe('distributionRows', () => {
  const homeDist: TendenciasStatDistribution = { matches: 9, over_85: 6, under_85: 3, over_95: 4, under_95: 5 }
  const awayDist: TendenciasStatDistribution = { matches: 8, over_85: 5, under_85: 3, over_95: 3, under_95: 5 }

  it('builds one Over and one Under row per line under the "all" filter', () => {
    const rows = distributionRows([8.5, 9.5], homeDist, awayDist, 'all')

    expect(rows.map((r) => r.label)).toEqual(['Over 8.5', 'Under 8.5', 'Over 9.5', 'Under 9.5'])
  })

  it('reads the over_XX/under_XX keys generated from each line', () => {
    const rows = distributionRows([8.5], homeDist, awayDist, 'all')

    expect(rows[0]).toMatchObject({ label: 'Over 8.5', home: 6, away: 5 })
    expect(rows[1]).toMatchObject({ label: 'Under 8.5', home: 3, away: 3 })
  })

  it('narrows to only Over rows when filter is "over"', () => {
    const rows = distributionRows([8.5, 9.5], homeDist, awayDist, 'over')

    expect(rows.map((r) => r.label)).toEqual(['Over 8.5', 'Over 9.5'])
  })

  it('narrows to only Under rows when filter is "under"', () => {
    const rows = distributionRows([8.5, 9.5], homeDist, awayDist, 'under')

    expect(rows.map((r) => r.label)).toEqual(['Under 8.5', 'Under 9.5'])
  })

  it('carries each block\'s own matches count as the row denominator, not a shared pool count', () => {
    const rows = distributionRows([8.5], homeDist, awayDist, 'all')

    expect(rows[0].homeMatches).toBe(9)
    expect(rows[0].awayMatches).toBe(8)
  })

  it('renders "—" for a side whose distribution is null', () => {
    const rows = distributionRows([8.5], null, awayDist, 'all')

    expect(rows[0].home).toBe('—')
    expect(rows[0].away).toBe(5)
    expect(rows[0].homeMatches).toBe(0)
  })

  it('renders "—" for both sides when both distributions are null', () => {
    const rows = distributionRows([8.5], null, null, 'all')

    expect(rows[0].home).toBe('—')
    expect(rows[0].away).toBe('—')
  })
})

describe('splitTimelineByHalf', () => {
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
      player_in_name: null,
      player_out_name: null,
      assist_player_name: null,
      ...overrides,
    }
  }

  it('puts minute <= 45 (including 45+N added time) in firstHalf, and > 45 in secondHalf', () => {
    const incidents = [
      makeIncident({ id: 1, time: 20 }),
      makeIncident({ id: 2, time: 45 }),
      makeIncident({ id: 3, time: 45, time_added: 2 }),
      makeIncident({ id: 4, time: 70 }),
    ]
    const entries = timelineEntries(incidents, 'Real Madrid', 'Barcelona')

    const { firstHalf, secondHalf } = splitTimelineByHalf(entries)

    expect(firstHalf.map((e) => e.key)).toEqual([1, 2, 3])
    expect(secondHalf.map((e) => e.key)).toEqual([4])
  })

  it('returns empty buckets when there are no entries', () => {
    expect(splitTimelineByHalf([])).toEqual({ firstHalf: [], secondHalf: [] })
  })
})

describe('INSIGHT_CATEGORY_LABELS', () => {
  it('reuses the exact Spanish wording already used by StatMarketsBreakdown for shared categories', () => {
    expect(INSIGHT_CATEGORY_LABELS.corners).toBe('Córners')
    expect(INSIGHT_CATEGORY_LABELS.shots).toBe('Tiros')
    expect(INSIGHT_CATEGORY_LABELS.shots_on_target).toBe('Tiros al arco')
    expect(INSIGHT_CATEGORY_LABELS.cards).toBe('Tarjetas')
  })

  it('labels the two new categories in the same tone', () => {
    expect(INSIGHT_CATEGORY_LABELS.result).toBe('Resultado')
    expect(INSIGHT_CATEGORY_LABELS.goals).toBe('Goles')
  })
})

describe('insightSentence', () => {
  const teamNames = { home: 'Real Madrid', away: 'Barcelona' }

  it('formats an over/under stat market candidate', () => {
    const candidate: InsightCandidate = { rate: 0.875, sample: 8 }

    const sentence = insightSentence('corners', 'over', 9.5, 'h2h', candidate, teamNames)

    expect(sentence).toBe('Over 9.5 córners en 7 de 8 enfrentamientos · 88%')
  })

  it('formats a goals candidate using the goals unit label', () => {
    const candidate: InsightCandidate = { rate: 0.8, sample: 5 }

    const sentence = insightSentence('goals', 'under', 3.5, 'home', candidate, teamNames)

    expect(sentence).toBe('Under 3.5 goles en 4 de 5 partidos como local · 80%')
  })

  it('names the home team for a "1" result market', () => {
    const candidate: InsightCandidate = { rate: 1, sample: 5 }

    const sentence = insightSentence('result', '1', null, 'away', candidate, teamNames)

    expect(sentence).toBe('Victoria de Real Madrid en 5 de 5 partidos como visitante · 100%')
  })

  it('names the away team for a "2" result market', () => {
    const candidate: InsightCandidate = { rate: 1, sample: 5 }

    const sentence = insightSentence('result', '2', null, 'away', candidate, teamNames)

    expect(sentence).toBe('Victoria de Barcelona en 5 de 5 partidos como visitante · 100%')
  })

  it('labels a draw ("X") result market without a team name', () => {
    const candidate: InsightCandidate = { rate: 0.7, sample: 10 }

    const sentence = insightSentence('result', 'X', null, 'h2h', candidate, teamNames)

    expect(sentence).toBe('Empate en 7 de 10 enfrentamientos · 70%')
  })
})

describe('confidenceTone', () => {
  it('returns distinct tint classes for high/medium/low', () => {
    expect(confidenceTone('high')).toBe('text-accent')
    expect(confidenceTone('medium')).toBe('text-amber')
    expect(confidenceTone('low')).toBe('text-text-muted')
  })
})

describe('insightScopeRows', () => {
  it('builds W/D/L rows for the result category', () => {
    const scope: InsightScope = { wins: 3, draws: 1, losses: 2, matches: 6 }

    const rows = insightScopeRows('result', scope)

    expect(rows).toEqual([
      { label: 'Ganados', value: 3 },
      { label: 'Empatados', value: 1 },
      { label: 'Perdidos', value: 2 },
    ])
  })

  it('builds over/under + BTTS rows for the goals category', () => {
    const scope: InsightScope = {
      over_15: 5, under_15: 1, over_25: 4, under_25: 2, over_35: 2, under_35: 4, btts: 3, matches: 6,
    }

    const rows = insightScopeRows('goals', scope)

    expect(rows.map((r) => r.label)).toEqual([
      'Over 1.5', 'Under 1.5', 'Over 2.5', 'Under 2.5', 'Over 3.5', 'Under 3.5', 'Ambos anotan',
    ])
    expect(rows[0]).toEqual({ label: 'Over 1.5', value: 5 })
    expect(rows[6]).toEqual({ label: 'Ambos anotan', value: 3 })
  })

  it('builds over/under rows at each STAT_MARKETS total line for a stat category', () => {
    const scope: InsightScope = { matches: 8, over_85: 6, under_85: 2, over_95: 4, under_95: 4, over_105: 2, under_105: 6 }

    const rows = insightScopeRows('corners', scope)

    expect(rows.map((r) => r.label)).toEqual([
      'Over 8.5', 'Under 8.5', 'Over 9.5', 'Under 9.5', 'Over 10.5', 'Under 10.5',
    ])
    expect(rows[0]).toEqual({ label: 'Over 8.5', value: 6 })
  })

  it('returns a placeholder row when a stat category scope is null (below sample size)', () => {
    const rows = insightScopeRows('corners', null)

    expect(rows).toEqual([{ label: 'Sin datos suficientes', value: '—' }])
  })
})

describe('firstHalfGoalsDistributionRows', () => {
  const homeDist: TendenciasFirstHalfDistribution = { matches: 9, over_05: 7, under_05: 2, over_15: 3, under_15: 6 }
  const awayDist: TendenciasFirstHalfDistribution = { matches: 8, over_05: 5, under_05: 3, over_15: 2, under_15: 6 }

  it('skips the Promedio row and starts directly with "Over 0.5" (no separate "Al menos 1" alias)', () => {
    const rows = firstHalfGoalsDistributionRows(homeDist, awayDist, 'all')

    expect(rows[0]).toMatchObject({ label: 'Over 0.5', home: 7, away: 5 })
  })

  it('lists the Over/Under 0.5 and 1.5 threshold rows under the "all" filter', () => {
    const rows = firstHalfGoalsDistributionRows(homeDist, awayDist, 'all')

    expect(rows.map((r) => r.label)).toEqual(['Over 0.5', 'Under 0.5', 'Over 1.5', 'Under 1.5'])
  })

  it('narrows to Over rows when filter is "over"', () => {
    const rows = firstHalfGoalsDistributionRows(homeDist, awayDist, 'over')

    expect(rows.map((r) => r.label)).toEqual(['Over 0.5', 'Over 1.5'])
  })

  it('narrows to Under rows when filter is "under"', () => {
    const rows = firstHalfGoalsDistributionRows(homeDist, awayDist, 'under')

    expect(rows.map((r) => r.label)).toEqual(['Under 0.5', 'Under 1.5'])
  })

  it('carries each block\'s own matches count as the row denominator', () => {
    const rows = firstHalfGoalsDistributionRows(homeDist, awayDist, 'all')

    expect(rows[0].homeMatches).toBe(9)
    expect(rows[0].awayMatches).toBe(8)
  })

  it('renders "—" for both sides when both distributions are null (below sample gate)', () => {
    const rows = firstHalfGoalsDistributionRows(null, null, 'all')

    expect(rows[0]).toMatchObject({ home: '—', away: '—', homeMatches: 0, awayMatches: 0 })
    expect(rows[1]).toMatchObject({ home: '—', away: '—' })
  })
})

describe('firstHalfMatchTotalsRows', () => {
  const homeTotals: TendenciasFirstHalfMatchTotals = {
    matches: 9, over_05: 8, under_05: 1, over_15: 5, under_15: 4, over_25: 2, under_25: 7, btts: 3,
  }
  const awayTotals: TendenciasFirstHalfMatchTotals = {
    matches: 8, over_05: 6, under_05: 2, over_15: 4, under_15: 4, over_25: 1, under_25: 7, btts: 2,
  }

  it('builds Over/Under rows at 0.5/1.5/2.5 plus a BTTS row under the "all" filter', () => {
    const rows = firstHalfMatchTotalsRows(homeTotals, awayTotals, 'all')

    expect(rows.map((r) => r.label)).toEqual([
      'Over 0.5', 'Under 0.5', 'Over 1.5', 'Under 1.5', 'Over 2.5', 'Under 2.5', 'Ambos anotan',
    ])
    expect(rows[0]).toMatchObject({ home: 8, away: 6 })
    expect(rows[6]).toMatchObject({ label: 'Ambos anotan', home: 3, away: 2 })
  })

  it('narrows to only Over rows (plus BTTS) when filter is "over"', () => {
    const rows = firstHalfMatchTotalsRows(homeTotals, awayTotals, 'over')

    expect(rows.map((r) => r.label)).toEqual(['Over 0.5', 'Over 1.5', 'Over 2.5', 'Ambos anotan'])
  })

  it('renders "—" for both sides when both totals are null (below sample gate)', () => {
    const rows = firstHalfMatchTotalsRows(null, null, 'all')

    expect(rows[0]).toMatchObject({ home: '—', away: '—', homeMatches: 0, awayMatches: 0 })
    expect(rows[6]).toMatchObject({ label: 'Ambos anotan', home: '—', away: '—' })
  })
})

describe('handicapRows', () => {
  const homeHandicap: TendenciasHandicap = { matches: 9, cover_05: 6, lose_05: 3, cover_1: 4, push_1: 2, lose_1: 3 }
  const awayHandicap: TendenciasHandicap = { matches: 8, cover_05: 5, lose_05: 3, cover_1: 3, push_1: 1, lose_1: 4 }

  it('builds 3 rows: Cubre -0.5, Cubre -1, Push -1', () => {
    const rows = handicapRows(homeHandicap, awayHandicap)

    expect(rows.map((r) => r.label)).toEqual(['Cubre -0.5', 'Cubre -1', 'Push -1'])
    expect(rows[0]).toMatchObject({ home: 6, away: 5 })
    expect(rows[1]).toMatchObject({ home: 4, away: 3 })
    expect(rows[2]).toMatchObject({ home: 2, away: 1 })
  })

  it('carries each side\'s own matches count as the row denominator', () => {
    const rows = handicapRows(homeHandicap, awayHandicap)

    expect(rows[0].homeMatches).toBe(9)
    expect(rows[0].awayMatches).toBe(8)
  })

  it('renders "—" for a side whose handicap is null', () => {
    const rows = handicapRows(null, awayHandicap)

    expect(rows[0]).toMatchObject({ home: '—', away: 5, homeMatches: 0, awayMatches: 8 })
  })

  it('renders "—" for both sides when both handicaps are null', () => {
    const rows = handicapRows(null, null)

    expect(rows[0]).toMatchObject({ home: '—', away: '—' })
  })
})
