import { useQuery } from '@tanstack/react-query'
import { apiClient } from '../../api/client'
import type { MatchDetailFull } from './types'

/**
 * Same query key shape as Home's `useMatchDetailQuery` (`features/home/api.ts`)
 * — same endpoint, same cache slot — so navigating from Home's featured
 * match hero into Partido for the same match id reuses the cached data
 * instead of refetching. Typed against the richer `MatchDetailFull` here
 * since this screen needs `incidents`/`odds`/`prediction`, which Home's
 * lighter `MatchDetail` type doesn't declare (both are subsets of the same
 * real `MatchDetailSerializer` response).
 */
export function useMatchDetailFullQuery(matchId: number | null) {
  return useQuery({
    queryKey: ['match', matchId],
    queryFn: () => apiClient<MatchDetailFull>(`/matches/${matchId}/`),
    enabled: matchId !== null,
  })
}
