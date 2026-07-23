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
