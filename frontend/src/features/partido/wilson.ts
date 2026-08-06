/**
 * Wilson score interval `[lower, upper]` for `hits`/`n` at z-score `z`.
 * Pure port of `predictions.ml.stats.wilson_interval` (Python) -- see that
 * module's docstring for the formula. `[null, null]` when `n === 0`; bounds
 * clamped to `[0, 1]` against floating-point overshoot at the extremes.
 */
export function wilsonInterval(hits: number, n: number, z: number): [number | null, number | null] {
  if (n === 0) return [null, null]

  const p = hits / n
  const z2 = z ** 2
  const denominator = 1 + z2 / n
  const center = p + z2 / (2 * n)
  const margin = z * Math.sqrt((p * (1 - p)) / n + z2 / (4 * n ** 2))

  const lower = (center - margin) / denominator
  const upper = (center + margin) / denominator
  return [Math.max(0, lower), Math.min(1, upper)]
}
