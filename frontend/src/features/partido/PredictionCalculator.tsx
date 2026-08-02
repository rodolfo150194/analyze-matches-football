import { useState } from 'react'
import {
  computeEdges,
  defaultCalculatorOdds,
  impliedProbsFromOdds,
  type CalculatorOddsInputs,
} from './calculator'
import type { MatchOddsProbs, MatchPrediction } from './types'

interface PredictionCalculatorProps {
  homeTeamName: string
  awayTeamName: string
  odds: MatchOddsProbs | null
  prediction: MatchPrediction | null
}

function fmtPct(value: number): string {
  return `${(value * 100).toFixed(1)}%`
}

function fmtEdge(value: number): string {
  const sign = value >= 0 ? '+' : ''
  return `${sign}${value.toFixed(1)} pts`
}

interface OutcomeCardProps {
  ariaLabel: string
  label: string
  value: string
  onChange: (value: string) => void
  impliedPct: string
  modelText: string
}

function OutcomeInput({ ariaLabel, label, value, onChange }: Omit<OutcomeCardProps, 'impliedPct' | 'modelText'>) {
  return (
    <div>
      <div className="mb-1.5 text-[11px] text-text-muted">{label}</div>
      <input
        type="number"
        step="0.01"
        min="1"
        aria-label={ariaLabel}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="w-full rounded-pill border border-border-strong bg-panel-alt px-3 py-2.5 font-display text-sm text-text-primary outline-none"
      />
    </div>
  )
}

function OutcomeResult({ impliedPct, modelText }: { impliedPct: string; modelText: string }) {
  return (
    <div className="rounded-card border border-border-subtle p-4 text-center">
      <div className="mb-1.5 text-[11px] text-text-muted">Prob. implícita</div>
      <div className="font-display text-xl font-bold">{impliedPct}</div>
      <div className="mt-1 text-[11px] text-text-secondary">{modelText}</div>
    </div>
  )
}

/**
 * Reset-on-`matchId`-change is handled by the parent (`PartidoPage`)
 * mounting this component with `key={matchId}` — a fresh key fully
 * remounts it (fresh `useState` initializer), so there is no internal
 * `useEffect` needed here to watch for match changes.
 */
export function PredictionCalculator({
  homeTeamName,
  awayTeamName,
  odds,
  prediction,
}: PredictionCalculatorProps) {
  const [predOdds, setPredOdds] = useState<CalculatorOddsInputs>(() =>
    defaultCalculatorOdds(odds, prediction),
  )

  const oddsNum = {
    home: parseFloat(predOdds.home) || 0,
    draw: parseFloat(predOdds.draw) || 0,
    away: parseFloat(predOdds.away) || 0,
  }
  const implied = impliedProbsFromOdds(oddsNum)

  const model = prediction
    ? { home: prediction.prob_home, draw: prediction.prob_draw, away: prediction.prob_away }
    : null
  const edges = model ? computeEdges(implied, model) : null

  const bestLabel = { home: homeTeamName, draw: 'Empate', away: awayTeamName }

  return (
    <div className="mt-6 rounded-card border border-border-strong bg-panel px-6 py-5">
      <h2 className="mb-2 font-display text-sm font-semibold uppercase tracking-[0.08em] text-text-secondary">
        Calculadora de predicción
      </h2>
      <p className="mb-5 text-sm leading-relaxed text-text-secondary">
        Probá otras cuotas 1X2 y comparalas contra la probabilidad del modelo.
      </p>

      <div className="mb-6 grid grid-cols-3 gap-4">
        <OutcomeInput
          ariaLabel={`1 · ${homeTeamName}`}
          label={`1 · ${homeTeamName}`}
          value={predOdds.home}
          onChange={(value) => setPredOdds((s) => ({ ...s, home: value }))}
        />
        <OutcomeInput
          ariaLabel="X · Empate"
          label="X · Empate"
          value={predOdds.draw}
          onChange={(value) => setPredOdds((s) => ({ ...s, draw: value }))}
        />
        <OutcomeInput
          ariaLabel={`2 · ${awayTeamName}`}
          label={`2 · ${awayTeamName}`}
          value={predOdds.away}
          onChange={(value) => setPredOdds((s) => ({ ...s, away: value }))}
        />
      </div>

      <div className="grid grid-cols-3 gap-4">
        <OutcomeResult
          impliedPct={fmtPct(implied.home)}
          modelText={edges ? `Modelo ${fmtPct(model!.home)} · ${fmtEdge(edges.edgeHome)}` : 'Modelo N/D'}
        />
        <OutcomeResult
          impliedPct={fmtPct(implied.draw)}
          modelText={edges ? `Modelo ${fmtPct(model!.draw)} · ${fmtEdge(edges.edgeDraw)}` : 'Modelo N/D'}
        />
        <OutcomeResult
          impliedPct={fmtPct(implied.away)}
          modelText={edges ? `Modelo ${fmtPct(model!.away)} · ${fmtEdge(edges.edgeAway)}` : 'Modelo N/D'}
        />
      </div>

      {edges ? (
        <p className="mt-4 text-sm font-semibold text-accent">
          Mayor valor: {bestLabel[edges.bestKey]} ({fmtEdge(edges.bestEdge)})
        </p>
      ) : (
        <p className="mt-4 text-sm text-text-secondary">
          No hay predicción del modelo disponible para comparar.
        </p>
      )}
    </div>
  )
}
