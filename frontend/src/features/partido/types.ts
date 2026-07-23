import type { MatchDetail } from '../home/types'

export type IncidentType =
  | 'goal'
  | 'ownGoal'
  | 'penalty'
  | 'missedPenalty'
  | 'yellowCard'
  | 'redCard'
  | 'yellowRedCard'
  | 'substitution'
  | 'injuryTime'
  | 'var'

export interface MatchIncident {
  id: number
  incident_type: IncidentType
  time: number
  time_added: number | null
  is_home: boolean
  team_id: number | null
  player_name: string | null
  description: string | null
  score_home: number | null
  score_away: number | null
}

/** `MatchDetailSerializer.get_odds` returns only de-vigged fair
 * probabilities (`fair_probs_1x2`) — raw bookmaker decimal odds
 * (`pinnacle_home`, `b365_home`, etc. on `MatchOdds`/`MatchOddsApiFootball`)
 * are never serialized, confirmed by reading `predictions/api/serializers.py`
 * directly. There is no separate "raw odds" shape to type here. */
export interface MatchOddsProbs {
  home: number
  draw: number
  away: number
}

export interface MatchPrediction {
  prob_home: number
  prob_draw: number
  prob_away: number
  prob_over_25: number
  prob_btts: number
  model_version: string
  created_at: string
}

export interface MatchDetailFull extends MatchDetail {
  incidents: MatchIncident[]
  odds: MatchOddsProbs | null
  prediction: MatchPrediction | null
}
