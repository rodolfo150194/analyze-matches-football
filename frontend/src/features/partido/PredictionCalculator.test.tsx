import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { PredictionCalculator } from './PredictionCalculator'
import type { MatchOddsProbs, MatchPrediction } from './types'

const realOdds: MatchOddsProbs = { home: 0.5, draw: 0.25, away: 0.25 }

const prediction: MatchPrediction = {
  prob_home: 0.6,
  prob_draw: 0.2,
  prob_away: 0.2,
  prob_over_25: 0.5,
  prob_btts: 0.5,
  model_version: 'v1',
  created_at: '2026-01-01T00:00:00Z',
}

describe('PredictionCalculator', () => {
  it('pre-fills the 3 odds inputs from the match real odds', () => {
    render(
      <PredictionCalculator
        homeTeamName="Real Madrid"
        awayTeamName="Barcelona"
        odds={realOdds}
        prediction={prediction}
      />,
    )

    expect(screen.getByLabelText(/1.*Real Madrid/i)).toHaveValue(2)
    expect(screen.getByLabelText(/X.*Empate/i)).toHaveValue(4)
    expect(screen.getByLabelText(/2.*Barcelona/i)).toHaveValue(4)
  })

  it('shows the initial implied probability and edge vs the model', () => {
    render(
      <PredictionCalculator
        homeTeamName="Real Madrid"
        awayTeamName="Barcelona"
        odds={realOdds}
        prediction={prediction}
      />,
    )

    // implied = market fair probs unchanged: 50/25/25; model = 60/20/20
    expect(screen.getByText('50.0%')).toBeInTheDocument()
    expect(screen.getByText(/modelo 60\.0%/i)).toBeInTheDocument()
    // "+10.0 pts" appears twice: once in home's own implied/model card, once
    // in the "Mayor valor" callout below (same figure, both real).
    expect(screen.getAllByText(/\+10\.0 pts/)).toHaveLength(2)
  })

  it('recomputes all 3 implied probabilities live when one input changes', async () => {
    const user = userEvent.setup()
    render(
      <PredictionCalculator
        homeTeamName="Real Madrid"
        awayTeamName="Barcelona"
        odds={realOdds}
        prediction={prediction}
      />,
    )

    const homeInput = screen.getByLabelText(/1.*Real Madrid/i)
    await user.clear(homeInput)
    await user.type(homeInput, '1.5')

    // 1/1.5=0.6667, 1/4=0.25, 1/4=0.25 -> sum=1.1667
    // home=57.1%, draw=21.4%, away=21.4%
    expect(await screen.findByText('57.1%')).toBeInTheDocument()
    expect(screen.getAllByText('21.4%')).toHaveLength(2)
  })

  it('highlights the outcome with the largest positive edge as "Mayor valor"', () => {
    render(
      <PredictionCalculator
        homeTeamName="Real Madrid"
        awayTeamName="Barcelona"
        odds={realOdds}
        prediction={prediction}
      />,
    )

    // home edge = 60-50=+10, draw = 20-25=-5, away = 20-25=-5 -> home wins
    expect(screen.getByText(/Mayor valor: Real Madrid \(\+10\.0 pts\)/)).toBeInTheDocument()
  })

  it('breaks a tie between two equal edges by picking the first in home/draw/away order', () => {
    // model = market exactly for away/draw swapped so home and draw tie
    const tiedPrediction: MatchPrediction = {
      ...prediction,
      prob_home: 0.6,
      prob_draw: 0.35,
      prob_away: 0.05,
    }
    // edgeHome = 60-50=+10, edgeDraw = 35-25=+10, edgeAway = 5-25=-20

    render(
      <PredictionCalculator
        homeTeamName="Real Madrid"
        awayTeamName="Barcelona"
        odds={realOdds}
        prediction={tiedPrediction}
      />,
    )

    expect(screen.getByText(/Mayor valor: Real Madrid \(\+10\.0 pts\)/)).toBeInTheDocument()
  })

  it('shows N/D for model/edge and no "Mayor valor" line when there is no prediction', () => {
    render(
      <PredictionCalculator
        homeTeamName="Real Madrid"
        awayTeamName="Barcelona"
        odds={realOdds}
        prediction={null}
      />,
    )

    expect(screen.getAllByText(/modelo n\/d/i)).toHaveLength(3)
    expect(screen.queryByText(/mayor valor/i)).not.toBeInTheDocument()
    expect(screen.getByText(/no hay predicción del modelo/i)).toBeInTheDocument()
  })

  it('falls back to a neutral 3.00 default when there is neither market odds nor a prediction', () => {
    render(
      <PredictionCalculator
        homeTeamName="Real Madrid"
        awayTeamName="Barcelona"
        odds={null}
        prediction={null}
      />,
    )

    expect(screen.getByLabelText(/1.*Real Madrid/i)).toHaveValue(3)
    expect(screen.getByLabelText(/X.*Empate/i)).toHaveValue(3)
    expect(screen.getByLabelText(/2.*Barcelona/i)).toHaveValue(3)
  })
})
