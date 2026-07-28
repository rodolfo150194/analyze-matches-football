import type {
  BookmakerOdds,
  MatchDetailFull,
  MatchIncident,
  TendenciasGoalDistribution,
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

