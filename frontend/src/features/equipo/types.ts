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

/**
 * One season-aggregate row from `GET /api/teams/:id/player-stats/`.
 * `PlayerSeasonStatsSerializer` exposes exactly the 26 fields the sync
 * writer populates — `saves`/`goals_conceded`/`pens_saved` are `null` for
 * outfield players, never `0`.
 */
export interface SeasonPlayerStats {
  id: number
  season: number
  player: SquadPlayer
  matches_played: number
  minutes_played: number
  starts: number
  goals: number
  assists: number
  penalties_scored: number
  penalties_attempted: number
  shots_total: number
  shots_on_target: number
  shot_accuracy_pct: number
  passes_attempted: number
  key_passes: number
  pass_completion_pct: number
  tackles: number
  interceptions: number
  blocks: number
  dribbles_attempted: number
  dribbles_completed: number
  dribble_success_pct: number
  fouls_committed: number
  fouls_drawn: number
  yellow_cards: number
  red_cards: number
  saves: number | null
  goals_conceded: number | null
  pens_saved: number | null
}
