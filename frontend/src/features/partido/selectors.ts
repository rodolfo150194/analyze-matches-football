import type { MatchDetailFull, MatchIncident } from './types'

export interface StatRow {
  label: string
  home: number | null
  away: number | null
}

/**
 * `/api/matches/:id/` (`MatchDetailSerializer`) exposes only the aggregate
 * `xg_total`/`xg_difference` — NOT the per-side `possession_home/away`,
 * `shots_home/away`, `shots_on_target_home/away`, `corners_home/away`, or
 * `fouls_home/away` fields, even though the `Match` model itself HAS all of
 * those columns (confirmed by reading `predictions/models.py` directly —
 * the serializer's `fields` list simply omits them). xG is the only row
 * with real home/away numbers here, derived arithmetically from the two
 * exposed aggregates (same trick already used by Home's featured-match
 * quick-stat). The other 5 rows are `null`/`null` — rendered as "N/D"
 * rather than fabricated. Documented gap for a future backend-enrichment
 * batch: exposing the existing model columns would unlock real numbers
 * for all 6 rows.
 */
export function matchStatRows(match: MatchDetailFull): StatRow[] {
  let xgHome: number | null = null
  let xgAway: number | null = null
  if (match.xg_total !== null && match.xg_difference !== null) {
    xgHome = (match.xg_total + match.xg_difference) / 2
    xgAway = (match.xg_total - match.xg_difference) / 2
  }

  return [
    { label: 'Posesión', home: null, away: null },
    { label: 'Tiros', home: null, away: null },
    { label: 'Tiros a puerta', home: null, away: null },
    { label: 'xG', home: xgHome, away: xgAway },
    { label: 'Córners', home: null, away: null },
    { label: 'Faltas', home: null, away: null },
  ]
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
  minuteLabel: string
  icon: string
  iconClassName: string
  text: string
}

/**
 * `MatchIncidentSerializer` only exposes `player_name` (resolved from
 * `incident.player`) — substitutions store their in/out players on
 * `player_in`/`player_out` instead (`normalize_match_events.py` never sets
 * `player` for a substitution row), which the serializer does NOT expose
 * at all. Substitution rows can therefore never show real player names
 * from this endpoint (documented gap). Falls back to `description` (real
 * backend text, present for some incidents) first, else a constructed
 * label from incident_type + player_name (when available) + team side
 * (resolved via `is_home`, not `team_id`, so a null `team` FK — possible
 * per `on_delete=SET_NULL` — never breaks the label).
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
    const text =
      incident.description ??
      (incident.player_name
        ? `${typeLabel}: ${incident.player_name} (${teamName})`
        : `${typeLabel} (${teamName})`)

    return {
      key: incident.id,
      minuteLabel: incident.time_added ? `${incident.time}+${incident.time_added}'` : `${incident.time}'`,
      icon,
      iconClassName: className,
      text,
    }
  })
}

