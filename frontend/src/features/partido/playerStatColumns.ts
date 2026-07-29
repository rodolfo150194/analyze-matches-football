import type { PlayerMatchStats } from './types'

export type CategoryId = 'tiros' | 'pases' | 'defensivas' | 'duelos' | 'disciplina' | 'portero'

export interface StatColumn {
  key: keyof PlayerMatchStats
  label: string
  format?: (player: PlayerMatchStats) => string
}

function fmtDecimal(value: number | null): string {
  return value !== null ? value.toFixed(2) : '—'
}

function fmtNullableInt(value: number | null): string {
  return value !== null ? String(value) : '—'
}

function fmtCard(value: boolean): string {
  return value ? 'Sí' : '—'
}

export const CATEGORY_TABS: { id: CategoryId; label: string }[] = [
  { id: 'tiros', label: 'Tiros' },
  { id: 'pases', label: 'Pases' },
  { id: 'defensivas', label: 'Defensivas' },
  { id: 'duelos', label: 'Duelos' },
  { id: 'disciplina', label: 'Disciplina' },
  { id: 'portero', label: 'Portero' },
]

export const CATEGORY_COLUMNS: Record<CategoryId, StatColumn[]> = {
  tiros: [
    { key: 'goals', label: 'Goles' },
    { key: 'xg', label: 'xG', format: (p) => fmtDecimal(p.xg) },
    { key: 'shots', label: 'Tiros' },
    { key: 'shots_on_target', label: 'Tiros a puerta' },
  ],
  pases: [
    { key: 'assists', label: 'Asist.' },
    { key: 'xa', label: 'xA', format: (p) => fmtDecimal(p.xa) },
    { key: 'key_passes', label: 'Pases clave' },
    { key: 'passes_attempted', label: 'Pases intentados' },
  ],
  defensivas: [
    { key: 'tackles', label: 'Entradas' },
    { key: 'interceptions', label: 'Intercepciones' },
    { key: 'blocked_shots', label: 'Tiros bloqueados' },
  ],
  duelos: [
    { key: 'duels_won', label: 'Duelos ganados' },
    { key: 'duels_lost', label: 'Duelos perdidos' },
    { key: 'dribbles_successful', label: 'Regates exitosos' },
    { key: 'dribbles_attempted', label: 'Regates intentados' },
    { key: 'was_fouled', label: 'Faltas recibidas' },
  ],
  disciplina: [
    { key: 'fouls_committed', label: 'Faltas cometidas' },
    { key: 'yellow_card', label: 'Amarilla', format: (p) => fmtCard(p.yellow_card) },
    { key: 'red_card', label: 'Roja', format: (p) => fmtCard(p.red_card) },
    { key: 'offsides', label: 'Fueras de juego' },
  ],
  portero: [{ key: 'saves', label: 'Paradas', format: (p) => fmtNullableInt(p.saves ?? null) }],
}
