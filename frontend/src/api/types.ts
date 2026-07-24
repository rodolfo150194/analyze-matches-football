export interface Paginated<T> {
  count: number
  next: string | null
  previous: string | null
  results: T[]
}

export interface Competition {
  id: number
  name: string
  code: string
  country: string
  country_code: string
  country_flag: string | null
  logo_url: string | null
  current_season: number | null
}

export interface StandingTeam {
  name: string
  short_name: string
  tla: string
  crest_url: string | null
}

export interface TeamSearchResult {
  id: number
  name: string
  short_name: string
  tla: string
  crest_url: string | null
  competition_id: number | null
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
