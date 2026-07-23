import { describe, expect, it } from 'vitest'
import { computeEdges, defaultCalculatorOdds, impliedProbsFromOdds } from './calculator'

describe('impliedProbsFromOdds', () => {
  it('computes a hand-checkable de-vig for round numbers', () => {
    // 1/2=0.5, 1/4=0.25, 1/4=0.25 -> sum=1.0 exactly -> no normalization needed
    expect(impliedProbsFromOdds({ home: 2, draw: 4, away: 4 })).toEqual({
      home: 0.5,
      draw: 0.25,
      away: 0.25,
    })
  })

  it('normalizes overround odds to sum to 1.0', () => {
    // 1/2.10=0.47619, 1/3.40=0.29412, 1/3.30=0.30303 -> sum=1.07334
    const probs = impliedProbsFromOdds({ home: 2.1, draw: 3.4, away: 3.3 })

    expect(probs.home + probs.draw + probs.away).toBeCloseTo(1.0, 5)
    expect(probs.home).toBeCloseTo(0.4437, 3)
    expect(probs.draw).toBeCloseTo(0.2741, 3)
    expect(probs.away).toBeCloseTo(0.2823, 3)
  })

  it('treats non-positive odds as zero probability instead of throwing', () => {
    const probs = impliedProbsFromOdds({ home: 0, draw: 2, away: 2 })

    expect(probs.home).toBe(0)
    expect(probs.draw).toBeCloseTo(0.5)
  })
})

describe('computeEdges', () => {
  it('computes percentage-point edges and picks the best positive outcome', () => {
    const market = { home: 0.4762, draw: 0.24, away: 0.2838 }
    const model = { home: 0.52, draw: 0.24, away: 0.24 }

    const result = computeEdges(market, model)

    expect(result.edgeHome).toBeCloseTo(4.38, 1)
    expect(result.edgeDraw).toBeCloseTo(0, 1)
    expect(result.edgeAway).toBeCloseTo(-4.38, 1)
    expect(result.bestKey).toBe('home')
  })

  it('breaks ties by picking the first outcome in home/draw/away order', () => {
    const market = { home: 0.3, draw: 0.3, away: 0.4 }
    const model = { home: 0.4, draw: 0.4, away: 0.2 }
    // edgeHome = 10, edgeDraw = 10, edgeAway = -20 -> tie between home/draw

    const result = computeEdges(market, model)

    expect(result.bestKey).toBe('home')
    expect(result.bestEdge).toBeCloseTo(10, 5)
  })
})

describe('defaultCalculatorOdds', () => {
  it('derives odds from real market fair probabilities when available', () => {
    const inputs = defaultCalculatorOdds({ home: 0.5, draw: 0.25, away: 0.25 }, null)

    expect(inputs).toEqual({ home: '2.00', draw: '4.00', away: '4.00' })
  })

  it('falls back to the model prediction when there is no market odds row', () => {
    const inputs = defaultCalculatorOdds(null, {
      prob_home: 0.5,
      prob_draw: 0.25,
      prob_away: 0.25,
      prob_over_25: 0.5,
      prob_btts: 0.5,
      model_version: 'v1',
      created_at: '2026-01-01T00:00:00Z',
    })

    expect(inputs).toEqual({ home: '2.00', draw: '4.00', away: '4.00' })
  })

  it('falls back to a neutral 3-way default when neither market nor model data exists', () => {
    expect(defaultCalculatorOdds(null, null)).toEqual({ home: '3.00', draw: '3.00', away: '3.00' })
  })
})
