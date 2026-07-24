import type { BookmakerOdds, MatchDetailFull, MatchIncident } from './types'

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

/**
 * `/api/matches/:id/` has no per-team season aggregate at all (points,
 * goals-for/against per match) — that lives in `/api/teams/:id/`'s
 * `TeamStats`, a different endpoint this screen deliberately does not
 * fetch (would require 2 extra requests per page load, out of scope for
 * this batch). All 3 Prepartido rows are honestly `null`/`null` ("N/D")
 * rather than fabricated. Documented gap for a future batch.
 */
export function prepartidoRows(): StatRow[] {
  return [
    { label: 'Puntos', home: null, away: null },
    { label: 'Goles a favor / partido', home: null, away: null },
    { label: 'Goles en contra / partido', home: null, away: null },
  ]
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

