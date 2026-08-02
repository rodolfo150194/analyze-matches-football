import type { SeasonPlayerStats } from './types'

/** Singular position labels for player cards (Spanish). */
export const POSITION_LABEL: Record<string, string> = {
  GK: 'Arquero',
  DF: 'Defensor',
  MF: 'Mediocampista',
  FW: 'Delantero',
}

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
