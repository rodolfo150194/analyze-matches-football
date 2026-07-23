import { useQuery } from '@tanstack/react-query'
import { apiClient } from '../../api/client'
import type { Paginated } from '../../api/types'
import type { MatchDetail, MatchListItem, MatchStatus, StandingRow } from './types'

/**
 * `status` filter is required for Home's use case: `/matches/` only orders
 * by `-utc_date` (no ascending option), so an unfiltered call surfaces the
 * furthest-future SCHEDULED fixtures, not anything "current". Home calls
 * this twice — `status: 'IN_PLAY'` and `status: 'FINISHED'` — see
 * `selectFeaturedMatch`'s doc comment for the full rationale.
 */
export function useMatchesQuery(status: MatchStatus) {
  return useQuery({
    queryKey: ['matches', { status }],
    queryFn: () => apiClient<Paginated<MatchListItem>>('/matches/', { status }),
  })
}

export function useMatchDetailQuery(matchId: number | null) {
  return useQuery({
    queryKey: ['match', matchId],
    queryFn: () => apiClient<MatchDetail>(`/matches/${matchId}/`),
    enabled: matchId !== null,
  })
}

export function useStandingsQuery(leagueId: number | null, season: number | null) {
  return useQuery({
    queryKey: ['standings', leagueId, season],
    queryFn: () => apiClient<StandingRow[]>(`/leagues/${leagueId}/standings/`, { season: season as number }),
    enabled: leagueId !== null && season !== null,
  })
}
