import type { SeasonPlayerStats, SquadPlayer, XgTrendItem } from './types'

/** Singular position labels for player cards (Spanish). */
export const POSITION_LABEL: Record<string, string> = {
  GK: 'Arquero',
  DF: 'Defensor',
  MF: 'Mediocampista',
  FW: 'Delantero',
}

/** Plural group headings for the squad's position sections. */
const POSITION_GROUP_LABEL: Record<string, string> = {
  GK: 'Arqueros',
  DF: 'Defensores',
  MF: 'Mediocampistas',
  FW: 'Delanteros',
}

const POSITION_ORDER = ['GK', 'DF', 'MF', 'FW']

/**
 * "Forma" letters, translated from the API's English W/D/L (see
 * `predictions/api/services.py::team_form`) to the design's Spanish
 * V/E/D + color mapping — same win=lime/draw=gray/loss=red convention
 * already used for Tabla's "N/D" placeholder column precedent.
 */
const FORM_LETTER_MAP: Record<string, { letter: string; barClass: string; textClass: string; title: string }> = {
  W: { letter: 'V', barClass: 'bg-accent', textClass: 'text-bg', title: 'Victoria' },
  D: { letter: 'E', barClass: 'bg-draw', textClass: 'text-text-primary', title: 'Empate' },
  L: { letter: 'D', barClass: 'bg-loss', textClass: 'text-bg', title: 'Derrota' },
}

export interface FormSquare {
  key: string
  letter: string
  barClass: string
  textClass: string
  title: string
}

export function formSquares(form: string): FormSquare[] {
  return form
    .split('')
    .map((letter, index) => ({
      key: `${index}-${letter}`,
      ...(FORM_LETTER_MAP[letter] ?? {
        letter: '?',
        barClass: 'bg-draw',
        textClass: 'text-text-primary',
        title: 'Desconocido',
      }),
    }))
}

export interface XgTrendBar {
  matchId: number
  label: string
  forValue: number
  againstValue: number
  forHeightPct: number
  againstHeightPct: number
}

const MIN_BAR_HEIGHT_PCT = 8

/**
 * Builds bar-chart data from `xg_trend`. The API returns it most-recent-first
 * (see `team_xg_trend` in services.py) — reversed here so bars render
 * oldest -> most-recent, left to right, matching the design's sparkline.
 * Heights scale against the max of *both* series so "a favor" and "en contra"
 * bars are comparable; a 0-xG match is still visible (8% floor).
 */
export function xgTrendBars(trend: XgTrendItem[]): XgTrendBar[] {
  const chronological = [...trend].reverse()
  // Coalesce null xG (FINISHED match without xG data) to 0 — callers do
  // `.toFixed()` on the values, and `null.toFixed()` would crash the render.
  const withValues = chronological.map((item) => ({
    ...item,
    xg_for: item.xg_for ?? 0,
    xg_against: item.xg_against ?? 0,
  }))
  const maxXg = Math.max(0, ...withValues.flatMap((item) => [item.xg_for, item.xg_against]))

  return withValues.map((item) => ({
    matchId: item.match_id,
    label: formatFixtureDate(item.utc_date),
    forValue: item.xg_for,
    againstValue: item.xg_against,
    forHeightPct: maxXg > 0 ? Math.round((item.xg_for / maxXg) * 100) : MIN_BAR_HEIGHT_PCT,
    againstHeightPct: maxXg > 0 ? Math.round((item.xg_against / maxXg) * 100) : MIN_BAR_HEIGHT_PCT,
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

export interface PositionGroup {
  position: string
  label: string
  players: SquadPlayer[]
}

/** Groups the squad by position (GK -> DF -> MF -> FW), dropping empty groups. */
export function groupSquadByPosition(squad: SquadPlayer[]): PositionGroup[] {
  return POSITION_ORDER.map((position) => ({
    position,
    label: POSITION_GROUP_LABEL[position] ?? position,
    players: squad.filter((player) => player.position === position),
  })).filter((group) => group.players.length > 0)
}

/** Season-wide team totals summed from the player-stats rows (real data). */
export function seasonTotals(rows: SeasonPlayerStats[]): { goals: number; assists: number } {
  return rows.reduce(
    (totals, row) => ({
      goals: totals.goals + row.goals,
      assists: totals.assists + row.assists,
    }),
    { goals: 0, assists: 0 },
  )
}
