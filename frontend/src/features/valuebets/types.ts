import type { Paginated } from '../../api/types'
import type { TeamMini } from '../home/types'

export type ValueBetMarket = '1x2' | 'over_under_25' | 'corners'
export type ValueBetSelection = 'home' | 'draw' | 'away' | 'over' | 'under'
export type ValueBetGrade = 'A+' | 'A' | 'B' | 'C' | 'D' | 'F' | 'N/A'
export type ValueBetBookmaker = 'pinnacle' | 'b365'
export type ValueBetRiskFlag =
  | 'stale_odds'
  | 'single_bookmaker'
  | 'high_overround'
  | 'long_shot'
  | 'unvalidated_model'
  | 'line_approximated'

export interface ValueBetCompetitionMini {
  id: number
  name: string
  code: string
}

export interface ValueBetMatch {
  id: number
  utc_date: string
  home_team: TeamMini
  away_team: TeamMini
  competition: ValueBetCompetitionMini
}

/** A single row from `GET /api/value-bets/` — one (match, market, selection) with an edge above `min_edge`. */
export interface ValueBet {
  match: ValueBetMatch
  market: ValueBetMarket
  selection: ValueBetSelection
  selection_label: string
  model_prob: number
  fair_prob: number
  edge: number
  odds: number
  bookmaker: ValueBetBookmaker | null
  grade: ValueBetGrade
  kelly_fraction: number
  stake_pct: number
  ev_per_unit: number
  overround_pct: number
  odds_fetched_at: string
  risk_flags: ValueBetRiskFlag[]
  /** Bookmaker's actual line and the model line used to grade it — null for 1x2/over_under_25, populated for corners. */
  line: number | null
  model_line: number | null
}

/** `disclaimer` is always present per spec's "unvalidated — no historical backtest yet" requirement. */
export interface ValueBetsResponse extends Paginated<ValueBet> {
  disclaimer: string
}
