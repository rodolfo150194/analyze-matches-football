import type { MatchOddsProbs, MatchPrediction } from './types'

export interface EdgeResult {
  edgeHome: number
  edgeDraw: number
  edgeAway: number
  bestKey: 'home' | 'draw' | 'away'
  bestEdge: number
}

/**
 * Percentage-point edge (model probability minus market/fair probability)
 * per outcome, plus the single best-value outcome. Shared by both the
 * static "Cuotas & valor del modelo" panel (market = the API's own
 * already de-vigged `odds.fair_probs_1x2`) and the live calculator (market
 * = de-vigged probabilities from the user's own odds inputs, via
 * `impliedProbsFromOdds`) — identical math, different market source.
 * Ties resolve to the first outcome in home/draw/away order (matches the
 * design prototype's own stable-sort tie-break).
 */
export function computeEdges(
  market: MatchOddsProbs,
  model: { home: number; draw: number; away: number },
): EdgeResult {
  const edgeHome = (model.home - market.home) * 100
  const edgeDraw = (model.draw - market.draw) * 100
  const edgeAway = (model.away - market.away) * 100

  const outcomes: Array<{ key: 'home' | 'draw' | 'away'; edge: number }> = [
    { key: 'home', edge: edgeHome },
    { key: 'draw', edge: edgeDraw },
    { key: 'away', edge: edgeAway },
  ]
  const best = outcomes.reduce((a, b) => (b.edge > a.edge ? b : a))

  return { edgeHome, edgeDraw, edgeAway, bestKey: best.key, bestEdge: best.edge }
}

/**
 * De-vig raw `1/odds` implied probabilities via simple proportional
 * normalization (sum to 1) — the SPA's own lightweight client-side
 * calculator math, not the backend's `devig_proportional`/Shin methods
 * (those live in `predictions/ml/odds_utils.py` and are only ever run
 * server-side to build `fair_probs_1x2`). Per spec: "implied probability
 * from odds (1/odds, normalized across the 3 outcomes to remove
 * overround)".
 */
export function impliedProbsFromOdds(odds: {
  home: number
  draw: number
  away: number
}): MatchOddsProbs {
  const rawHome = odds.home > 0 ? 1 / odds.home : 0
  const rawDraw = odds.draw > 0 ? 1 / odds.draw : 0
  const rawAway = odds.away > 0 ? 1 / odds.away : 0
  const sum = rawHome + rawDraw + rawAway || 1

  return { home: rawHome / sum, draw: rawDraw / sum, away: rawAway / sum }
}

export interface CalculatorOddsInputs {
  home: string
  draw: string
  away: string
}

/**
 * Pre-fill for the calculator's 3 odds inputs, in priority order:
 *   1. The match's own real odds (`odds.fair_probs_1x2`), converted back to
 *      a decimal-odds-shaped number (`1/prob`) since raw bookmaker odds are
 *      never exposed by this endpoint (see `MatchOddsProbs` doc comment) —
 *      a documented, non-fabricated substitute for "the match's own odds".
 *   2. If there is no market data at all but a model `prediction` exists,
 *      derive a starting point from the model's own probabilities instead
 *      (so the calculator opens at zero edge, still real data).
 *   3. If neither exists, a neutral 3-way default (~33.3% each) rather
 *      than inventing a number from nothing.
 */
export function defaultCalculatorOdds(
  odds: MatchOddsProbs | null,
  prediction: MatchPrediction | null,
): CalculatorOddsInputs {
  const probsToOddsStrings = (probs: { home: number; draw: number; away: number }) => ({
    home: (1 / Math.max(probs.home, 0.001)).toFixed(2),
    draw: (1 / Math.max(probs.draw, 0.001)).toFixed(2),
    away: (1 / Math.max(probs.away, 0.001)).toFixed(2),
  })

  if (odds) return probsToOddsStrings(odds)
  if (prediction) {
    return probsToOddsStrings({
      home: prediction.prob_home,
      draw: prediction.prob_draw,
      away: prediction.prob_away,
    })
  }
  return { home: '3.00', draw: '3.00', away: '3.00' }
}
