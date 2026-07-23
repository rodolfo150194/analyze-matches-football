import type { StandingRow } from '../../api/types'

/** Live, case-insensitive substring match on team name. */
export function filterStandingsBySearch(rows: StandingRow[], search: string): StandingRow[] {
  const query = search.trim().toLowerCase()
  if (!query) return rows
  return rows.filter((row) => row.team.name.toLowerCase().includes(query))
}

/** Champions League qualification zone: top-4 positions get an accent highlight. */
export function isTopZone(position: number): boolean {
  return position <= 4
}
