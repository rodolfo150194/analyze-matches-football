import type { ValueBetGrade, ValueBetRiskFlag } from './types'

/** `edge` is a fraction (0.084) — formatted as a percentage with 1 decimal ("8.4%"). */
export function formatEdge(edge: number): string {
  return `${(edge * 100).toFixed(1)}%`
}

const GRADE_TONES: Record<ValueBetGrade, string> = {
  'A+': 'text-accent',
  A: 'text-accent',
  B: 'text-info',
  C: 'text-info',
  D: 'text-text-secondary',
  F: 'text-loss',
  'N/A': 'text-text-muted',
}

/** Tailwind text-color class for a grade pill, from strongest (A+) to weakest (F/N/A). */
export function gradeTone(grade: ValueBetGrade): string {
  return GRADE_TONES[grade] ?? 'text-text-muted'
}

/**
 * Bankroll is client-side only (no backend model) — `null`/non-positive
 * bankroll means "not set", so the € amount is hidden and only `stake_pct`
 * is shown.
 */
export function stakeAmount(stakePct: number, bankroll: number | null): number | null {
  if (bankroll === null || bankroll <= 0) return null
  return (stakePct / 100) * bankroll
}

const RISK_FLAG_LABELS: Record<ValueBetRiskFlag, string> = {
  stale_odds: 'Cuota desactualizada',
  single_bookmaker: 'Una sola casa de apuestas',
  high_overround: 'Margen de la casa alto',
  long_shot: 'Cuota muy alta',
  unvalidated_model: 'Modelo sin validar históricamente',
  line_approximated: 'Línea aproximada',
}

export function riskFlagLabel(flag: ValueBetRiskFlag): string {
  return RISK_FLAG_LABELS[flag]
}
