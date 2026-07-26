export interface TeamMini {
  id: number
  name: string
  tla: string
  crest_url: string | null
}

export type MatchStatus = 'SCHEDULED' | 'FINISHED' | 'POSTPONED' | 'CANCELLED' | 'IN_PLAY'

export interface MatchListItem {
  id: number
  competition_id: number
  season: number
  matchday: number | null
  home_team: TeamMini
  away_team: TeamMini
  utc_date: string
  status: MatchStatus
  home_score: number | null
  away_score: number | null
  result: 'H' | 'D' | 'A' | null
}

export type TrendMarketKey =
  | 'over_15'
  | 'over_25'
  | 'btts'
  | 'corners'
  | 'cards'
  | 'shots_on_target'
  | 'win_streak'
  | 'lose_streak'

export interface TrendValue {
  home: number | null
  away: number | null
  home_active: boolean
  away_active: boolean
  both: boolean
}

export type MatchTrends = Record<TrendMarketKey, TrendValue>

/** `GET /matches/trends/` response — keyed by match id (JSON coerces this to a string key, but plain numeric lookup still works from JS/TS). */
export type MatchTrendsByMatch = Record<number, MatchTrends>

export interface MatchDetail extends MatchListItem {
  total_goals: number | null
  both_teams_scored: boolean | null
  xg_total: number | null
  xg_difference: number | null
}

// StandingRow/StandingTeam moved to `src/api/types.ts` (re-exported here for
// backward compatibility) since Tabla (Batch C2) needs the same shape —
// mirrors the same move already done for `Competition`/`useLeaguesQuery`.
export type { StandingRow, StandingTeam } from '../../api/types'
