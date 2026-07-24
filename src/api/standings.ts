import { useQuery } from '@tanstack/react-query'
import { apiClient } from './client'
import type { StandingRow } from './types'

// Moved here from `features/home/api.ts` (Batch C1) because Tabla (Batch C2)
// needs the same query — mirrors the earlier move of `useLeaguesQuery`.
export function useStandingsQuery(leagueId: number | null, season: number | null) {
  return useQuery({
    queryKey: ['standings', leagueId, season],
    queryFn: () => apiClient<StandingRow[]>(`/leagues/${leagueId}/standings/`, { season: season as number }),
    enabled: leagueId !== null && season !== null,
  })
}
