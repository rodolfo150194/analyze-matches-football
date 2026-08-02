import type {
  BookmakerOdds,
  InsightCandidate,
  InsightCategoryKey,
  InsightMarket,
  InsightScope,
  InsightScopeName,
  InsightStrategy,
  MatchDetailFull,
  MatchIncident,
  StatMarketKey,
  TendenciasFirstHalfDistribution,
  TendenciasFirstHalfMatchTotals,
  TendenciasGoalDistribution,
  TendenciasHandicap,
  TendenciasMatchTotals,
  TendenciasStatDistribution,
} from './types'

export interface StatRow {
  label: string
  home: number | null
  away: number | null
}

export function matchStatRows(match: MatchDetailFull): StatRow[] {
  return [
    { label: 'Posesión', home: match.stats.possession.home, away: match.stats.possession.away },
    { label: 'Tiros', home: match.stats.shots.home, away: match.stats.shots.away },
    {
      label: 'Tiros a puerta',
      home: match.stats.shots_on_target.home,
      away: match.stats.shots_on_target.away,
    },
    { label: 'xG', home: match.stats.xg.home, away: match.stats.xg.away },
    { label: 'Córners', home: match.stats.corners.home, away: match.stats.corners.away },
    { label: 'Faltas', home: match.stats.fouls.home, away: match.stats.fouls.away },
  ]
}

/**
 * Returns the first available bookmaker decimal price for a side, preferring
 * Pinnacle (sharpest line) then Bet365, falling back to the market average
 * and finally the market max — whichever the current data source actually
 * populated (`football_data` has avg/max, `api_football` typically doesn't).
 */
export function bestBookmakerPrice(odds: BookmakerOdds, side: 'home' | 'draw' | 'away'): number | null {
  for (const prefix of ['pinnacle', 'b365', 'avg', 'max']) {
    const value = odds[`${prefix}_${side}`]
    if (typeof value === 'number') return value
  }
  return null
}

export function statBarPct(home: number, away: number): { homePct: number; awayPct: number } {
  const sum = home + away
  if (sum <= 0) return { homePct: 50, awayPct: 50 }
  return { homePct: (home / sum) * 100, awayPct: (away / sum) * 100 }
}

const INCIDENT_ICONS: Record<string, { icon: string; className: string }> = {
  goal: { icon: '⚽', className: 'text-accent' },
  ownGoal: { icon: '⚽', className: 'text-loss' },
  penalty: { icon: '⚽', className: 'text-accent' },
  missedPenalty: { icon: '✕', className: 'text-loss' },
  yellowCard: { icon: '▮', className: 'text-amber' },
  redCard: { icon: '▮', className: 'text-loss' },
  yellowRedCard: { icon: '▮', className: 'text-loss' },
  substitution: { icon: '⇄', className: 'text-text-muted' },
  injuryTime: { icon: 'i', className: 'text-text-muted' },
  var: { icon: 'VAR', className: 'text-text-muted' },
}

const INCIDENT_TYPE_LABEL: Record<string, string> = {
  goal: 'Gol',
  ownGoal: 'Gol en propia meta',
  penalty: 'Gol de penal',
  missedPenalty: 'Penal fallado',
  yellowCard: 'Amarilla',
  redCard: 'Roja',
  yellowRedCard: 'Segunda amarilla',
  substitution: 'Sustitución',
  injuryTime: 'Tiempo añadido',
  var: 'Decisión VAR',
}

export interface TimelineEntry {
  key: number
  minute: number
  minuteLabel: string
  icon: string
  iconClassName: string
  text: string
}

/**
 * Falls back to `description` (real backend text, present for some
 * incidents) first, else a constructed label from incident_type +
 * player_name (when available) + team side (resolved via `is_home`, not
 * `team_id`, so a null `team` FK — possible per `on_delete=SET_NULL` —
 * never breaks the label). Substitutions with real `player_in_name`/
 * `player_out_name` now take priority over `description`/the generic
 * fallback, since named substitution data is strictly better information.
 * Goal incidents additionally surface `assist_player_name` when there is
 * no `description` and a scorer name is known.
 */
export function timelineEntries(
  incidents: MatchIncident[],
  homeTeamName: string,
  awayTeamName: string,
): TimelineEntry[] {
  const sorted = [...incidents].sort((a, b) => {
    if (a.time !== b.time) return a.time - b.time
    return (a.time_added ?? 0) - (b.time_added ?? 0)
  })

  return sorted.map((incident) => {
    const { icon, className } = INCIDENT_ICONS[incident.incident_type] ?? {
      icon: '•',
      className: 'text-text-muted',
    }
    const teamName = incident.is_home ? homeTeamName : awayTeamName
    const typeLabel = INCIDENT_TYPE_LABEL[incident.incident_type] ?? incident.incident_type

    let text: string
    if (incident.incident_type === 'substitution' && incident.player_in_name && incident.player_out_name) {
      text = `Sustitución: ${incident.player_out_name} → ${incident.player_in_name} (${teamName})`
    } else if (
      incident.incident_type === 'goal' &&
      !incident.description &&
      incident.player_name &&
      incident.assist_player_name
    ) {
      text = `Gol: ${incident.player_name} (${teamName}) — asistencia de ${incident.assist_player_name}`
    } else {
      text =
        incident.description ??
        (incident.player_name
          ? `${typeLabel}: ${incident.player_name} (${teamName})`
          : `${typeLabel} (${teamName})`)
    }

    return {
      key: incident.id,
      minute: incident.time,
      minuteLabel: incident.time_added ? `${incident.time}+${incident.time_added}'` : `${incident.time}'`,
      icon,
      iconClassName: className,
      text,
    }
  })
}

export interface TimelineHalves {
  firstHalf: TimelineEntry[]
  secondHalf: TimelineEntry[]
}

/**
 * Partitions `timelineEntries()`'s output into first-half (minute <= 45,
 * which includes 45+N added-time incidents since their `minute` is still
 * 45) and second-half (minute > 45) buckets. Reuses each entry's own
 * `minute` rather than re-deriving anything from the raw incidents.
 */
export function splitTimelineByHalf(entries: TimelineEntry[]): TimelineHalves {
  return {
    firstHalf: entries.filter((entry) => entry.minute <= 45),
    secondHalf: entries.filter((entry) => entry.minute > 45),
  }
}

export type TendenciasFilter = 'all' | 'over' | 'under'

export interface TendenciasRow {
  label: string
  home: number | string
  away: number | string
  isPromedio: boolean
  /** Per-row denominator override for `highlightClass`, used when a row's
   * sample size differs from the outer pool's `matches` (e.g. stat markets
   * at ~93% coverage vs. the pool's overall match count). */
  homeMatches?: number
  awayMatches?: number
}

/**
 * Threshold rows shared by "Goles Anotados"/"Goles Recibidos"/"Totales" —
 * under the `'all'` filter both the over and under row render per
 * threshold; `'over'`/`'under'` narrow to just that flavor.
 */
const GOAL_THRESHOLDS: { key: 'over_15' | 'over_25' | 'over_35'; label: string }[] = [
  { key: 'over_15', label: '1.5' },
  { key: 'over_25', label: '2.5' },
  { key: 'over_35', label: '3.5' },
]

function underKey(overKey: 'over_15' | 'over_25' | 'over_35'): 'under_15' | 'under_25' | 'under_35' {
  return overKey.replace('over', 'under') as 'under_15' | 'under_25' | 'under_35'
}

/**
 * Builds the "Goles Anotados"/"Goles Recibidos" row list: a Promedio row
 * (unaffected by `filter`, `'N/D'` when the average isn't computable), an
 * always-shown "Al menos 1" row, then over/under threshold rows narrowed by
 * `filter`.
 */
export function goalsDistributionRows(
  homeAvg: number | null,
  awayAvg: number | null,
  homeDist: TendenciasGoalDistribution,
  awayDist: TendenciasGoalDistribution,
  filter: TendenciasFilter,
): TendenciasRow[] {
  const rows: TendenciasRow[] = [
    {
      label: 'Promedio',
      home: homeAvg !== null ? homeAvg.toFixed(2) : 'N/D',
      away: awayAvg !== null ? awayAvg.toFixed(2) : 'N/D',
      isPromedio: true,
    },
    { label: 'Al menos 1', home: homeDist.at_least_1, away: awayDist.at_least_1, isPromedio: false },
  ]

  for (const { key, label } of GOAL_THRESHOLDS) {
    if (filter === 'all' || filter === 'over') {
      rows.push({ label: `Over ${label}`, home: homeDist[key], away: awayDist[key], isPromedio: false })
    }
    if (filter === 'all' || filter === 'under') {
      const uKey = underKey(key)
      rows.push({ label: `Under ${label}`, home: homeDist[uKey], away: awayDist[uKey], isPromedio: false })
    }
  }

  return rows
}

/**
 * Builds the "Totales" row list from each team's own `match_totals`
 * (over/under total-goals rate across that team's last N matches) plus a
 * BTTS row. Kept as a home/away pair — like every other Tendencias row —
 * rather than collapsing to one team's numbers, since the two samples are
 * genuinely independent (each team's own match history).
 */
export function matchTotalsRows(
  homeTotals: TendenciasMatchTotals,
  awayTotals: TendenciasMatchTotals,
  filter: TendenciasFilter,
): TendenciasRow[] {
  const rows: TendenciasRow[] = []

  for (const { key, label } of GOAL_THRESHOLDS) {
    if (filter === 'all' || filter === 'over') {
      rows.push({ label: `Over ${label}`, home: homeTotals[key], away: awayTotals[key], isPromedio: false })
    }
    if (filter === 'all' || filter === 'under') {
      const uKey = underKey(key)
      rows.push({ label: `Under ${label}`, home: homeTotals[uKey], away: awayTotals[uKey], isPromedio: false })
    }
  }

  rows.push({ label: 'Ambos anotan', home: homeTotals.btts, away: awayTotals.btts, isPromedio: false })

  return rows
}

function statLineKey(line: number, prefix: 'over' | 'under'): string {
  return `${prefix}_${String(line).replace('.', '')}`
}

/**
 * Generalized Over/Under row builder for any `TendenciasStatDistribution`
 * pair (corners/shots/SOT/cards), reused across match-total and team-level
 * sections in `StatMarketsBreakdown`. `lines` are the raw numeric thresholds
 * (e.g. `8.5`); keys are generated the same way as the backend's
 * `_line_distribution` (`8.5` -> `over_85`/`under_85`). A `null` distribution
 * renders "—" for that side instead of a fabricated `0`, and its side's
 * `matches` denominator is `0` (skipped by `highlightClass`). Each row
 * carries its own block's `matches` count (not the outer pool's) — see
 * design D7/the `highlightClass` per-market-denominator fix.
 */
export function distributionRows(
  lines: number[],
  homeDist: TendenciasStatDistribution,
  awayDist: TendenciasStatDistribution,
  filter: TendenciasFilter,
): TendenciasRow[] {
  const rows: TendenciasRow[] = []
  const homeMatches = homeDist?.matches ?? 0
  const awayMatches = awayDist?.matches ?? 0

  for (const line of lines) {
    const label = String(line)
    if (filter === 'all' || filter === 'over') {
      const key = statLineKey(line, 'over')
      rows.push({
        label: `Over ${label}`,
        home: homeDist ? homeDist[key] : '—',
        away: awayDist ? awayDist[key] : '—',
        isPromedio: false,
        homeMatches,
        awayMatches,
      })
    }
    if (filter === 'all' || filter === 'under') {
      const key = statLineKey(line, 'under')
      rows.push({
        label: `Under ${label}`,
        home: homeDist ? homeDist[key] : '—',
        away: awayDist ? awayDist[key] : '—',
        isPromedio: false,
        homeMatches,
        awayMatches,
      })
    }
  }

  return rows
}

/** Reuses the exact Spanish wording from `StatMarketsBreakdown`'s
 * `STAT_MARKET_SECTIONS` for the shared categories. */
export const INSIGHT_CATEGORY_LABELS: Record<InsightCategoryKey, string> = {
  result: 'Resultado',
  goals: 'Goles',
  corners: 'Córners',
  shots: 'Tiros',
  shots_on_target: 'Tiros al arco',
  cards: 'Tarjetas',
}

export const INSIGHT_SCOPE_LABELS: Record<InsightScopeName, string> = {
  h2h: 'H2H',
  home: 'Local',
  away: 'Visitante',
}

const INSIGHT_SCOPE_NOUNS: Record<InsightScopeName, string> = {
  h2h: 'enfrentamientos',
  home: 'partidos como local',
  away: 'partidos como visitante',
}

const INSIGHT_UNIT_LABELS: Record<Exclude<InsightCategoryKey, 'result'>, string> = {
  goals: 'goles',
  corners: 'córners',
  shots: 'tiros',
  shots_on_target: 'tiros al arco',
  cards: 'tarjetas',
}

/**
 * Market label for one agreeing scope's `insightSentence` line. `result`
 * candidates are named from `teamNames` (`'1'`/`'2'` -> that side's win,
 * `'X'` -> a plain "Empate", `'1X'`/`'X2'` -> double-chance); every other
 * category is a plain "Over/Under <line> <unit>" line.
 */
function insightMarketLabel(
  categoryKey: InsightCategoryKey,
  market: InsightMarket,
  line: number | null,
  teamNames: { home: string; away: string },
): string {
  if (categoryKey === 'result') {
    switch (market) {
      case '1':
        return `Victoria de ${teamNames.home}`
      case '2':
        return `Victoria de ${teamNames.away}`
      case '1X':
        return `${teamNames.home} o empate`
      case 'X2':
        return `${teamNames.away} o empate`
      default:
        return 'Empate'
    }
  }
  const unit = INSIGHT_UNIT_LABELS[categoryKey]
  return `${market === 'over' ? 'Over' : 'Under'} ${line} ${unit}`
}

/**
 * One agreeing-scope line for a category's strategy banner, e.g.
 * "Over 9.5 córners en 7 de 8 enfrentamientos · 88%". `market`/`line` come
 * from the category's `strategy` (shared across scopes); `candidate` is
 * that scope's own `{rate, sample}` entry from `strategy.scopes`. `hits` is
 * derived from `rate * sample` since the backend doesn't send a raw count.
 */
export function insightSentence(
  categoryKey: InsightCategoryKey,
  market: InsightMarket,
  line: number | null,
  scope: InsightScopeName,
  candidate: InsightCandidate,
  teamNames: { home: string; away: string },
): string {
  const hits = Math.round(candidate.rate * candidate.sample)
  const pct = `${Math.round(candidate.rate * 100)}%`
  const marketLabel = insightMarketLabel(categoryKey, market, line, teamNames)

  return `${marketLabel} en ${hits} de ${candidate.sample} ${INSIGHT_SCOPE_NOUNS[scope]} · ${pct}`
}

const CONFIDENCE_TONES: Record<InsightStrategy['confidence'], string> = {
  high: 'text-accent',
  medium: 'text-amber',
  low: 'text-text-muted',
}

/** Tailwind text-color class for a strategy's confidence tint, mirroring `gradeTone`. */
export function confidenceTone(confidence: InsightStrategy['confidence']): string {
  return CONFIDENCE_TONES[confidence]
}

/** Total lines per stat category, hand-mirroring `STAT_MARKETS` in
 * `backend/predictions/api/services.py` (design D8 — no codegen exists).
 * Single source for this feature's total-line constants — `StatMarketsBreakdown`
 * imports these instead of redeclaring them (`_category_scope` only uses
 * match-total lines for insights). */
export const STAT_MARKET_TOTAL_LINES: Record<StatMarketKey, number[]> = {
  corners: [8.5, 9.5, 10.5],
  shots: [20.5, 22.5, 24.5],
  shots_on_target: [6.5, 7.5, 8.5],
  cards: [3.5, 4.5, 5.5],
}

export interface InsightRow {
  label: string
  value: number | string
}

/**
 * Single-column distribution rows for one category/scope pair: `result`'s
 * W/D/L split, `goals`' over/under + BTTS, or a stat market's over/under at
 * its `STAT_MARKETS` total lines. `null` (a stat scope below
 * `TREND_MIN_SAMPLE`) renders one placeholder row instead of a fabricated
 * distribution.
 */
export function insightScopeRows(categoryKey: InsightCategoryKey, scope: InsightScope): InsightRow[] {
  if (scope === null) return [{ label: 'Sin datos suficientes', value: '—' }]

  if (categoryKey === 'result') {
    return [
      { label: 'Ganados', value: scope.wins },
      { label: 'Empatados', value: scope.draws },
      { label: 'Perdidos', value: scope.losses },
    ]
  }

  if (categoryKey === 'goals') {
    const rows: InsightRow[] = []
    for (const { key, label } of GOAL_THRESHOLDS) {
      rows.push({ label: `Over ${label}`, value: scope[key] })
      rows.push({ label: `Under ${label}`, value: scope[underKey(key)] })
    }
    rows.push({ label: 'Ambos anotan', value: scope.btts })
    return rows
  }

  const rows: InsightRow[] = []
  for (const line of STAT_MARKET_TOTAL_LINES[categoryKey]) {
    const label = String(line)
    rows.push({ label: `Over ${label}`, value: scope[statLineKey(line, 'over')] })
    rows.push({ label: `Under ${label}`, value: scope[statLineKey(line, 'under')] })
  }
  return rows
}

/** Threshold rows for `firstHalfGoalsDistributionRows`, mirroring `GOAL_THRESHOLDS`'s shape. */
const FIRST_HALF_GOAL_THRESHOLDS: { key: 'over_05' | 'over_15'; label: string }[] = [
  { key: 'over_05', label: '0.5' },
  { key: 'over_15', label: '1.5' },
]

function firstHalfGoalUnderKey(overKey: 'over_05' | 'over_15'): 'under_05' | 'under_15' {
  return overKey.replace('over', 'under') as 'under_05' | 'under_15'
}

/** Threshold rows for `firstHalfMatchTotalsRows`, mirroring `GOAL_THRESHOLDS`'s shape. */
const FIRST_HALF_MATCH_TOTAL_THRESHOLDS: { key: 'over_05' | 'over_15' | 'over_25'; label: string }[] = [
  { key: 'over_05', label: '0.5' },
  { key: 'over_15', label: '1.5' },
  { key: 'over_25', label: '2.5' },
]

function firstHalfTotalUnderKey(overKey: 'over_05' | 'over_15' | 'over_25'): 'under_05' | 'under_15' | 'under_25' {
  return overKey.replace('over', 'under') as 'under_05' | 'under_15' | 'under_25'
}

/**
 * First-half analogue of `goalsDistributionRows`: the `first_half` payload
 * has no `avg`-based field, so there's no Promedio row. No "Al menos 1" row
 * either -- unlike the full-match version (`at_least_1` is a distinct field
 * from `over_15`), here it would be an exact alias of "Over 0.5" (same
 * `over_05` field), so it's skipped to avoid showing the same number twice.
 * The list opens directly with the Over/Under threshold loop. A `null`
 * distribution (below `TREND_MIN_SAMPLE`) renders "—" for that side,
 * matching the `distributionRows` idiom.
 */
export function firstHalfGoalsDistributionRows(
  homeDist: TendenciasFirstHalfDistribution | null,
  awayDist: TendenciasFirstHalfDistribution | null,
  filter: TendenciasFilter,
): TendenciasRow[] {
  const homeMatches = homeDist?.matches ?? 0
  const awayMatches = awayDist?.matches ?? 0

  const rows: TendenciasRow[] = []

  for (const { key, label } of FIRST_HALF_GOAL_THRESHOLDS) {
    if (filter === 'all' || filter === 'over') {
      rows.push({
        label: `Over ${label}`,
        home: homeDist ? homeDist[key] : '—',
        away: awayDist ? awayDist[key] : '—',
        isPromedio: false,
        homeMatches,
        awayMatches,
      })
    }
    if (filter === 'all' || filter === 'under') {
      const uKey = firstHalfGoalUnderKey(key)
      rows.push({
        label: `Under ${label}`,
        home: homeDist ? homeDist[uKey] : '—',
        away: awayDist ? awayDist[uKey] : '—',
        isPromedio: false,
        homeMatches,
        awayMatches,
      })
    }
  }

  return rows
}

/**
 * First-half analogue of `matchTotalsRows`: over/under at the 0.5/1.5/2.5
 * first-half total-goals lines plus a BTTS row, from each team's own
 * `first_half.match_totals`. `null` (below `TREND_MIN_SAMPLE`) renders "—".
 */
export function firstHalfMatchTotalsRows(
  homeTotals: TendenciasFirstHalfMatchTotals | null,
  awayTotals: TendenciasFirstHalfMatchTotals | null,
  filter: TendenciasFilter,
): TendenciasRow[] {
  const homeMatches = homeTotals?.matches ?? 0
  const awayMatches = awayTotals?.matches ?? 0
  const rows: TendenciasRow[] = []

  for (const { key, label } of FIRST_HALF_MATCH_TOTAL_THRESHOLDS) {
    if (filter === 'all' || filter === 'over') {
      rows.push({
        label: `Over ${label}`,
        home: homeTotals ? homeTotals[key] : '—',
        away: awayTotals ? awayTotals[key] : '—',
        isPromedio: false,
        homeMatches,
        awayMatches,
      })
    }
    if (filter === 'all' || filter === 'under') {
      const uKey = firstHalfTotalUnderKey(key)
      rows.push({
        label: `Under ${label}`,
        home: homeTotals ? homeTotals[uKey] : '—',
        away: awayTotals ? awayTotals[uKey] : '—',
        isPromedio: false,
        homeMatches,
        awayMatches,
      })
    }
  }

  rows.push({
    label: 'Ambos anotan',
    home: homeTotals ? homeTotals.btts : '—',
    away: awayTotals ? awayTotals.btts : '—',
    isPromedio: false,
    homeMatches,
    awayMatches,
  })

  return rows
}

/**
 * Builds the 3-row "Hándicap" section from each team's own `handicap` block:
 * cover/lose at the `-0.5` line (no push possible) and cover/push/lose at the
 * `-1` line. `null` (below `TREND_MIN_SAMPLE`) renders "—", matching the
 * `distributionRows` idiom.
 */
export function handicapRows(
  homeHandicap: TendenciasHandicap | null,
  awayHandicap: TendenciasHandicap | null,
): TendenciasRow[] {
  const homeMatches = homeHandicap?.matches ?? 0
  const awayMatches = awayHandicap?.matches ?? 0

  return [
    {
      label: 'Cubre -0.5',
      home: homeHandicap ? homeHandicap.cover_05 : '—',
      away: awayHandicap ? awayHandicap.cover_05 : '—',
      isPromedio: false,
      homeMatches,
      awayMatches,
    },
    {
      label: 'Cubre -1',
      home: homeHandicap ? homeHandicap.cover_1 : '—',
      away: awayHandicap ? awayHandicap.cover_1 : '—',
      isPromedio: false,
      homeMatches,
      awayMatches,
    },
    {
      label: 'Push -1',
      home: homeHandicap ? homeHandicap.push_1 : '—',
      away: awayHandicap ? awayHandicap.push_1 : '—',
      isPromedio: false,
      homeMatches,
      awayMatches,
    },
  ]
}

