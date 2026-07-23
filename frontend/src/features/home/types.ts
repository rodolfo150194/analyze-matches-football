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

export interface StandingTeam {
  name: string
  short_name: string
  tla: string
  crest_url: string | null
}

export interface StandingRow {
  position: number
  team_id: number
  team: StandingTeam
  played: number
  won: number
  drawn: number
  lost: number
  goals_for: number
  goals_against: number
  goal_difference: number
  points: number
  team_stats: unknown | null
}
