import type { XgTrendItem } from './types'

/**
 * "Forma" letters, translated from the API's English W/D/L (see
 * `predictions/api/services.py::team_form`) to the design's Spanish
 * V/E/D + color mapping — same win=lime/draw=gray/loss=red convention
 * already used for Tabla's "N/D" placeholder column precedent.
 */
const FORM_LETTER_MAP: Record<string, { letter: string; barClass: string; textClass: string }> = {
  W: { letter: 'V', barClass: 'bg-accent', textClass: 'text-bg' },
  D: { letter: 'E', barClass: 'bg-draw', textClass: 'text-text-primary' },
  L: { letter: 'D', barClass: 'bg-loss', textClass: 'text-bg' },
}

export interface FormSquare {
  key: string
  letter: string
  barClass: string
  textClass: string
}

export function formSquares(form: string): FormSquare[] {
  return form
    .split('')
    .map((letter, index) => ({
      key: `${index}-${letter}`,
      ...(FORM_LETTER_MAP[letter] ?? { letter: '?', barClass: 'bg-draw', textClass: 'text-text-primary' }),
    }))
}

export interface XgTrendBar {
  matchId: number
  label: string
  heightPct: number
}

const MIN_BAR_HEIGHT_PCT = 8

/**
 * Builds bar-chart data from `xg_trend`. The API returns it most-recent-first
 * (see `team_xg_trend` in services.py) — reversed here so bars render
 * oldest -> most-recent, left to right, matching the design's sparkline.
 * Height is proportional to the max `xg_for` in the (already real, not
 * mock/pseudo-random) trend, floored so a 0-xG match is still visible.
 */
export function xgTrendBars(trend: XgTrendItem[]): XgTrendBar[] {
  const chronological = [...trend].reverse()
  const maxXg = Math.max(0, ...chronological.map((item) => item.xg_for))

  return chronological.map((item) => ({
    matchId: item.match_id,
    label: formatFixtureDate(item.utc_date),
    heightPct: maxXg > 0 ? Math.round((item.xg_for / maxXg) * 100) : MIN_BAR_HEIGHT_PCT,
  }))
}

/** DD/MM using UTC getters (not `toLocaleDateString`) so the result is
 * stable regardless of the machine/CI's local timezone. */
export function formatFixtureDate(utcDate: string): string {
  const date = new Date(utcDate)
  const day = String(date.getUTCDate()).padStart(2, '0')
  const month = String(date.getUTCMonth() + 1).padStart(2, '0')
  return `${day}/${month}`
}
