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
  player_in_name: string | null
  player_out_name: string | null
  assist_player_name: string | null
}

export interface MatchStatPair {
  home: number | null
  away: number | null
}

export interface MatchStats {
  possession: MatchStatPair
  shots: MatchStatPair
  shots_on_target: MatchStatPair
  shots_off_target: MatchStatPair
  shots_blocked: MatchStatPair
  corners: MatchStatPair
  fouls: MatchStatPair
  offsides: MatchStatPair
  yellow_cards: MatchStatPair
  red_cards: MatchStatPair
  hit_woodwork: MatchStatPair
  free_kicks_conceded: MatchStatPair
  booking_points: MatchStatPair
  xg: MatchStatPair
}

export interface BookmakerOdds {
  source: 'football_data' | 'api_football'
  pinnacle_home: number | null
  pinnacle_draw: number | null
  pinnacle_away: number | null
  b365_home: number | null
  b365_draw: number | null
  b365_away: number | null
  avg_home: number | null
  avg_draw: number | null
  avg_away: number | null
  max_home: number | null
  max_draw: number | null
  max_away: number | null
  [key: string]: number | string | null
}

export interface BestPlayerEntry {
  player: { name: string; position: string }
  value?: number | string
}

export interface BestPlayers {
  bestHomeTeamPlayer?: BestPlayerEntry
  bestAwayTeamPlayer?: BestPlayerEntry
}

export interface MomentumPoint {
  minute: number
  value: number
}

export interface MomentumGraph {
  graphPoints: MomentumPoint[]
}

export type ShotOutcome = 'goal' | 'save' | 'miss' | 'block' | 'post'

export interface ShotCoordinates {
  x: number
  y: number
  z?: number
}

export interface ShotPlayer {
  name: string
  shortName?: string
  position?: string
  jerseyNumber?: string
}

/** Raw SofaScore `/event/{id}/shotmap` entry, passed through untouched by
 *  `MatchDetailSerializer.get_advanced_data`. `shotType`/`situation`/`bodyPart`
 *  are lowercase raw strings with no verified closed enum, so they stay open
 *  unions — unknown values must still render (proposal edge case). Coordinates
 *  are shooter-relative (target goal always at x=0) per verified DB sample —
 *  `projectShot` in shotmap.ts converts to absolute pitch position. */
export interface Shot {
  id: number
  player: ShotPlayer
  isHome: boolean
  shotType: ShotOutcome | (string & {})
  situation?: string
  bodyPart?: string
  playerCoordinates: ShotCoordinates
  goalMouthCoordinates?: ShotCoordinates
  time: number
  addedTime?: number
}

export interface ShotmapData {
  shotmap: Shot[]
}

export interface LineupPlayer {
  player_api_id: number | null
  player_name: string | null
  shirt_number: number | null
  position: string | null
  started: boolean
}

export interface LineupsBySide {
  home: LineupPlayer[]
  away: LineupPlayer[]
}

export interface AdvancedData {
  momentum_graph: MomentumGraph | null
  best_players: BestPlayers | null
  shotmap_data: ShotmapData | null
  lineups: LineupsBySide | null
  [key: string]: unknown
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

export interface HalfTimeSplit {
  home_score_ht: number
  away_score_ht: number
  second_half: { home: number; away: number } | null
}

export interface HeadToHeadMeeting {
  key: string
  date: string | null
  home_team_id: number
  away_team_id: number
  home_score: number | null
  away_score: number | null
}

export interface HeadToHead {
  source: 'official' | 'computed'
  home_wins: number
  draws: number
  away_wins: number
  total: number
  home_goals: number | null
  away_goals: number | null
  recent: HeadToHeadMeeting[]
}

export interface PlayerMatchStats {
  player_id: number
  name: string
  position: string
  started: boolean
  substitute: boolean
  minutes_played: number
  rating: number | null
  goals: number
  assists: number
  xg: number | null
  xa: number | null
  shots: number
  key_passes: number
  tackles: number
  shirt_number: number | null
  yellow_card: boolean
  red_card: boolean
  shots_on_target: number
  passes_attempted: number
  interceptions: number
  blocked_shots: number
  duels_won: number
  duels_lost: number
  dribbles_successful: number
  dribbles_attempted: number
  was_fouled: number
  fouls_committed: number
  offsides: number
  /** Present only for goalkeeper rows (`position === 'G'`); omitted entirely otherwise. */
  saves?: number
}

export interface PlayerStatsBySide {
  home: PlayerMatchStats[]
  away: PlayerMatchStats[]
}

export interface MatchDetailFull extends MatchDetail {
  incidents: MatchIncident[]
  odds: MatchOddsProbs | null
  prediction: MatchPrediction | null
  stats: MatchStats
  venue: string | null
  referee: string | null
  attendance: number | null
  bookmaker_odds: BookmakerOdds | null
  advanced_data: AdvancedData
  half_time: HalfTimeSplit | null
  head_to_head: HeadToHead
  player_stats: PlayerStatsBySide
  fixture_context: FixtureContext | null
  injuries: MatchInjuries | null
}

export type TendenciasVenue = 'all' | 'home' | 'away'
export type TendenciasWindow = 3 | 5 | 10 | 20

export interface TendenciasGoalStat {
  total: number
  avg: number | null
}

export type TendenciasCoverageStat = { total: number; avg: number; matches: number } | null

export interface TendenciasGoalDistribution {
  at_least_1: number
  over_15: number
  under_15: number
  over_25: number
  under_25: number
  over_35: number
  under_35: number
}

export interface TendenciasMatchTotals {
  over_15: number
  under_15: number
  over_25: number
  under_25: number
  over_35: number
  under_35: number
  btts: number
}

/** One first-half goal distribution block (scored or conceded): `null` below `TREND_MIN_SAMPLE`. */
export interface TendenciasFirstHalfDistribution {
  matches: number
  over_05: number
  under_05: number
  over_15: number
  under_15: number
}

/** First-half match-total goals distribution (combined both teams), plus BTTS: `null` below `TREND_MIN_SAMPLE`. */
export interface TendenciasFirstHalfMatchTotals {
  matches: number
  over_05: number
  under_05: number
  over_15: number
  under_15: number
  over_25: number
  under_25: number
  btts: number
}

/** `first_half` block on `TendenciasTeamBlock`: each sub-block independently `null` below `TREND_MIN_SAMPLE`. */
export interface TendenciasFirstHalf {
  goals_scored_distribution: TendenciasFirstHalfDistribution | null
  goals_conceded_distribution: TendenciasFirstHalfDistribution | null
  match_totals: TendenciasFirstHalfMatchTotals | null
}

/** `handicap` block on `TendenciasTeamBlock`: `-0.5` line has no push (`cover_05`/`lose_05`),
 * `-1` line can push (`push_1` = draw-margin refund). `null` below `TREND_MIN_SAMPLE`. */
export interface TendenciasHandicap {
  matches: number
  cover_05: number
  lose_05: number
  cover_1: number
  push_1: number
  lose_1: number
}

export type StatMarketKey = 'corners' | 'shots' | 'shots_on_target' | 'cards'

/** `_line_distribution` result: `{matches, over_XX, under_XX, ...}` per line
 * in `STAT_MARKETS[stat]['total_lines'/'team_lines']`, or `null` when the
 * covered-match count is below `TREND_MIN_SAMPLE` (5). `matches` here is
 * this block's own denominator, distinct from the pool's overall `matches`. */
export type TendenciasStatDistribution = ({ matches: number } & Record<string, number>) | null

/** `_stat_markets(pool, team_id)` result: additive block on `TendenciasTeamBlock`. */
export interface TendenciasStatMarkets {
  match_totals: Record<StatMarketKey, TendenciasStatDistribution>
  team: Record<StatMarketKey, TendenciasStatDistribution>
}

export interface TendenciasStandingSplit {
  played: number
  win: number
  draw: number
  lose: number
  goals_for: number
  goals_against: number
}

/** `_standing_context` result for one team: official `Standing` row when one
 * exists for the team/competition/season (`source: 'official'`), otherwise a
 * `calculate_standings()`-derived rank with every other field `null`
 * (`source: 'computed'`). `null` entirely when neither is available. */
export interface TendenciasStanding {
  rank: number
  points: number | null
  goals_diff: number | null
  description: string | null
  played: number | null
  home: TendenciasStandingSplit | null
  away: TendenciasStandingSplit | null
  form: string | null
  source: 'official' | 'computed'
}

export interface TendenciasTeamBlock {
  team_id: number
  rank: number | null
  matches: number
  wins: number
  draws: number
  losses: number
  goals_for: TendenciasGoalStat
  goals_against: TendenciasGoalStat
  clean_sheets: number
  failed_to_score: number
  yellow_cards: TendenciasCoverageStat
  corners: TendenciasCoverageStat
  shots: TendenciasCoverageStat
  shots_on_target: TendenciasCoverageStat
  fouls: TendenciasCoverageStat
  offsides: TendenciasCoverageStat
  possession: TendenciasCoverageStat
  xg: TendenciasCoverageStat
  standing: TendenciasStanding | null
  form: ('W' | 'D' | 'L')[]
  goals_scored_distribution: TendenciasGoalDistribution
  goals_conceded_distribution: TendenciasGoalDistribution
  match_totals: TendenciasMatchTotals
  stat_markets: TendenciasStatMarkets
  first_half: TendenciasFirstHalf
  handicap: TendenciasHandicap | null
}

/** `config` block on `/matches/:id/tendencias/` -- exposes the backend's
 * `TREND_THRESHOLD`/`TREND_MIN_SAMPLE`/`TREND_WINDOW` constants plus the
 * confidence level (and derived `z`) resolved for the match's competition,
 * so the frontend never hardcodes them (design C/G). `confidence_scope`
 * names which of the 3-tier fallback resolved: a competition+season row, a
 * competition-only row, or the `'default'` (0.80 / z=1.2816). */
export interface TendenciasConfig {
  trend_threshold: number
  trend_min_sample: number
  trend_window: number
  confidence: number
  z: number
  confidence_scope: 'competition_season' | 'competition' | 'default'
}

export interface MatchTendencias {
  last: TendenciasWindow
  venue: TendenciasVenue
  config: TendenciasConfig
  home: TendenciasTeamBlock
  away: TendenciasTeamBlock
}

/** Matches `PLAYER_TREND_MARKETS`' keys in `backend/predictions/api/services.py` exactly. */
export type PlayerTrendMarketKey =
  | 'goals'
  | 'assists'
  | 'shots'
  | 'shots_on_target'
  | 'key_passes'
  | 'tackles'
  | 'yellow_card'
  | 'xg'
  | 'xa'
  | 'rating'

/** One market's rolling stats for a player, over their covered appearances
 * in the pool. `appearances` here is per-market (see `_player_market_stats`)
 * — can be lower than the player's own total `appearances` for the nullable
 * fields (`xg`/`xa`/`rating`), and can drop straight to `0` for the 4
 * non-nullable sync-gap-prone fields (`shots`/`shots_on_target`/
 * `key_passes`/`tackles`) when nothing in the team's whole recent-match
 * window ever reports a nonzero value for that field (pool-wide coverage
 * check, not per-row — see `NON_NULLABLE_SYNC_GAP_FIELDS`). `rate`/`avg`
 * are `null`, never a fabricated `0`, when the market has no coverage. */
export interface PlayerTrendMarket {
  rate: number | null
  avg: number | null
  line: number | boolean
  appearances: number
}

export interface PlayerTrend {
  player_id: number
  name: string
  position: string
  photo: string | null
  appearances: number
  headline: PlayerTrendMarketKey
  markets: Record<PlayerTrendMarketKey, PlayerTrendMarket>
}

export interface MatchPlayerTrends {
  last: TendenciasWindow
  home: PlayerTrend[]
  away: PlayerTrend[]
}

export interface FixtureOpponentStanding {
  rank: number
  description: string | null
}

/** One adjacent (previous or next) fixture for a team, as returned by
 * `_adjacent_match_entry` (`backend/predictions/api/services.py`). Field
 * names match the verified backend response shape (see Phase 5 verify
 * report, obs #335), not design.md's illustrative sketch. */
export interface AdjacentMatch {
  match_id: number
  utc_date: string
  opponent: { id: number; name: string }
  competition: { id: number; name: string; code: string; league_type: string | null }
  different_competition: boolean
  different_league_type: boolean
  opponent_standing: FixtureOpponentStanding | null
  opponent_stakes: 'title' | 'relegation' | null
}

export interface FixtureContextSide {
  rest_days_since_prev: number | null
  days_until_next: number | null
  previous: AdjacentMatch | null
  next: AdjacentMatch | null
}

/** `MatchDetailSerializer.get_fixture_context` — `null` unless the match is
 * SCHEDULED (design D2). */
export interface FixtureContext {
  home: FixtureContextSide
  away: FixtureContextSide
}

export interface MatchInjuryEntry {
  player_id: number | null
  player_name: string
  injury_type: string
  reason: string | null
}

/** `MatchDetailSerializer.get_injuries` — `null` unless SCHEDULED (design D5).
 *  `synced_at === null` means never fetched; empty lists with a non-null
 *  `synced_at` mean "nobody reported out". */
export interface MatchInjuries {
  synced_at: string | null
  home: MatchInjuryEntry[]
  away: MatchInjuryEntry[]
}

/** `_category_strategy`'s 3 named scopes on `GET /matches/:id/insights/`. */
export type InsightScopeName = 'h2h' | 'home' | 'away'

export type InsightCategoryKey = 'result' | 'goals' | 'corners' | 'shots' | 'shots_on_target' | 'cards'

/** `_category_scope_block` result for one scope of one category. Field
 * names vary by category (`wins`/`draws`/`losses` for `result`, over/under +
 * `btts` for `goals`, over/under per `STAT_MARKETS` total line otherwise)
 * but every shape carries its own `matches` count — mirrors
 * `TendenciasStatDistribution`. `null` for corners/shots/shots_on_target/
 * cards when the covered-match count is below `TREND_MIN_SAMPLE` (5); never
 * `null` for `result`/`goals`, which aren't sample-gated on the backend. */
export type InsightScope = ({ matches: number } & Record<string, number>) | null

export type InsightMarket = 'over' | 'under' | '1' | 'X' | '2' | '1X' | 'X2'

/** One agreeing scope's `{rate, sample}` entry inside `InsightStrategy.scopes`. */
export interface InsightCandidate {
  rate: number
  sample: number
}

/** `_category_strategy` result: the best-agreeing market+line combo across
 * the 3 scopes, or `null` (on `InsightCategory.strategy`) when none clears
 * `TREND_MIN_SAMPLE`/`TREND_THRESHOLD` in any scope. `scopes` only carries
 * the entries in `agreeing_scopes`. */
export interface InsightStrategy {
  market: InsightMarket
  line: number | null
  confidence: 'high' | 'medium' | 'low'
  agreeing_scopes: InsightScopeName[]
  scopes: Partial<Record<InsightScopeName, InsightCandidate>>
}

export interface InsightCategory {
  key: InsightCategoryKey
  scopes: Record<InsightScopeName, InsightScope>
  strategy: InsightStrategy | null
}

/** `GET /matches/:id/insights/` — see `services.match_insights`. */
export interface MatchInsights {
  last: TendenciasWindow
  h2h_matches: number
  categories: InsightCategory[]
}

export type GaussianParamsScope = 'competition_season' | 'competition' | 'default'
export type GaussianMuSource = 'poisson' | 'baseline' | 'features'

export interface GaussianMarketMeta {
  mu: number
  sigma: number
  params_scope: GaussianParamsScope
  mu_source: GaussianMuSource
  sample_size: number | null
}

export interface GaussianThreeWayMarket extends GaussianMarketMeta {
  probabilities: { home: number; draw: number; away: number }
}

export interface GaussianHandicapMarket extends GaussianMarketMeta {
  lines: Record<string, { home: number; away: number }>
}

export interface GaussianOverUnderMarket extends GaussianMarketMeta {
  lines: Record<string, { over: number; under: number }>
}

export interface GaussianBttsMarket {
  probability: number
  params_scope: GaussianParamsScope
}

/** One row of `GET /gaussian-predictions/?match=:id`. */
export interface GaussianPrediction {
  markets: {
    '1x2': GaussianThreeWayMarket
    handicap: GaussianHandicapMarket
    over_under_goals: GaussianOverUnderMarket
    over_under_corners: GaussianOverUnderMarket
    over_under_shots: GaussianOverUnderMarket
    btts: GaussianBttsMarket
  }
}
