import type { MatchListItem } from '../home/types'

/**
 * Only the fields this screen actually reads (`avg_xg_for`/`avg_xg_against`)
 * are typed — `TeamStatsSerializer` excludes only `id`/`team`/`competition`
 * and serializes every other `TeamStats` model field, but "Posesión media"
 * and "Ataque" have no backing field anywhere in that model, so they are
 * rendered as "N/D" rather than fabricated (see `EquipoPage.tsx`).
 */
export interface TeamStats {
  avg_xg_for: number
  avg_xg_against: number
}

export interface XgTrendItem {
  match_id: number
  utc_date: string
  xg_for: number
  xg_against: number
}

export interface SquadPlayer {
  id: number
  name: string
  short_name: string
  position: string
  photo: string | null
}

export interface TeamVenue {
  name: string
  city: string | null
  capacity: number | null
  surface: string | null
  image: string | null
}

export interface TeamCoach {
  name: string
  photo: string | null
  nationality: string | null
  tenure_start_date: string | null
}

export interface TeamProfile {
  id: number
  name: string
  short_name: string
  tla: string
  crest_url: string | null
  team_stats: TeamStats | null
  form: string
  xg_trend: XgTrendItem[]
  upcoming_fixtures: MatchListItem[]
  squad: SquadPlayer[]
  venue: TeamVenue | null
  coach: TeamCoach | null
}
