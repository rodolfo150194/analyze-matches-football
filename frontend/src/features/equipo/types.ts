import type { MatchListItem } from '../home/types'

/**
 * Latest-season `TeamStats` row from `GET /api/teams/:id/`. `TeamStatsSerializer`
 * serializes every `TeamStats` model field (only `id`/`team`/`competition`
 * excluded) plus the `points`/`goal_difference` properties, so the frontend
 * can render a full season-stats breakdown without fabricating anything.
 */
export interface TeamStats {
  season: number
  matches_played: number
  wins: number
  draws: number
  losses: number
  goals_for: number
  goals_against: number
  home_matches: number
  home_wins: number
  home_draws: number
  home_losses: number
  home_goals_for: number
  home_goals_against: number
  away_matches: number
  away_wins: number
  away_draws: number
  away_losses: number
  away_goals_for: number
  away_goals_against: number
  form_points: number
  form_goals_for: number
  form_goals_against: number
  avg_goals_for: number
  avg_goals_against: number
  clean_sheets: number
  failed_to_score: number
  btts_count: number
  over_25_count: number
  avg_xg_for: number
  avg_xg_against: number
  xg_overperformance: number
  total_xg_for: number
  total_xg_against: number
  total_corners_for: number
  total_corners_against: number
  avg_corners_for: number
  avg_corners_against: number
  points: number
  goal_difference: number
}

export interface XgTrendItem {
  match_id: number
  utc_date: string
  /** Nullable: `Match.xg_home`/`xg_away` are `FloatField(null=True)`, so a
   * FINISHED match without xG data serializes as `null`, not `0`. */
  xg_for: number | null
  xg_against: number | null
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

/**
 * The team's competition (from its latest `TeamStats` row), exposed so the
 * team page can link to its standings: `GET /api/teams/:id/` -> `competition`.
 * `null` when the team has no stats row.
 */
export interface TeamProfileCompetition {
  id: number
  name: string
  code: string
}

/** A match on the team profile, oriented to the team's own perspective:
 * `team_result` is 'W'/'D'/'L' for FINISHED matches and null for upcoming
 * ones; `is_home` tells the venue. Used by the unified, paginated fixtures
 * panel that merges recent_fixtures + upcoming_fixtures. */
export interface TeamFixtureRow extends MatchListItem {
  team_result: 'W' | 'D' | 'L' | null
  is_home: boolean
}

export interface TeamProfile {
  id: number
  name: string
  short_name: string
  tla: string
  crest_url: string | null
  team_stats: TeamStats | null
  competition: TeamProfileCompetition | null
  form: string
  xg_trend: XgTrendItem[]
  upcoming_fixtures: MatchListItem[]
  recent_fixtures: TeamFixtureRow[]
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
