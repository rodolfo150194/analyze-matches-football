import type { Shot, ShotOutcome } from './types'

export interface ProjectedShot {
  px: number
  py: number
}

/** SofaScore `playerCoordinates` are shooter-relative (target goal always at
 *  raw x=0). Home attacks toward pitch x=100, so home flips (`100 - x`); away
 *  attacks toward pitch x=0, so away is identity. `y` is absolute lateral
 *  position for both teams and is never mirrored (verified against 2,123
 *  real shots, see design D2). Returns `null` for missing/non-finite coords
 *  so one malformed shot never breaks the rest of the map. */
export function projectShot(shot: Shot): ProjectedShot | null {
  const coords = shot.playerCoordinates
  if (!coords || !Number.isFinite(coords.x) || !Number.isFinite(coords.y)) return null

  return { px: shot.isHome ? 100 - coords.x : coords.x, py: coords.y }
}

export interface OutcomeStyle {
  shape: ShotOutcome | 'other'
  token: string
  label: string
}

const OUTCOME_STYLES: Record<ShotOutcome, OutcomeStyle> = {
  goal: { shape: 'goal', token: 'fill-accent', label: 'Gol' },
  save: { shape: 'save', token: 'fill-info', label: 'Parada' },
  miss: { shape: 'miss', token: 'stroke-text-secondary', label: 'Fuera' },
  block: { shape: 'block', token: 'fill-amber', label: 'Bloqueado' },
  post: { shape: 'post', token: 'fill-loss', label: 'Palo' },
}

/** Maps a raw `shotType` to its marker shape/token/label (design D4). Unknown
 *  values fall back to a neutral "other" marker carrying the raw label, so
 *  new/unseen SofaScore outcomes never crash the shot map. */
export function outcomeStyle(shotType: string): OutcomeStyle {
  return OUTCOME_STYLES[shotType as ShotOutcome] ?? { shape: 'other', token: 'stroke-text-muted', label: shotType }
}

/** Pitch SVG geometry (design D3): 105x68m pitch ≈ uniform scale in a
 *  100x64 viewBox, so circular markers stay circular. */
export const PITCH = {
  width: 100,
  height: 64,
  viewBox: '0 0 100 64',
  scaleY: 0.64,
} as const
