import { useQuery } from '@tanstack/react-query'
import { apiClient } from '../../api/client'
import type { Paginated } from '../../api/types'
import type { MatchDetail, MatchListItem, MatchStatus } from './types'

/**
 * `status` filter is required for Home's use case: `/matches/` only orders
 * by `-utc_date` (no ascending option), so an unfiltered call surfaces the
 * furthest-future SCHEDULED fixtures, not anything "current". Home calls
 * this twice — `status: 'IN_PLAY'` and `status: 'FINISHED'` — see
 * `selectFeaturedMatch`'s doc comment for the full rationale.
 *
 * `date` (`YYYY-MM-DD`) is an optional second filter, added for Calendario
 * (Batch C5), which needs matches for a single day across every status
 * (`status` left `undefined` there) rather than Home's status-only slices —
 * extending this hook keeps the one `/matches/` fetch path shared instead of
 * duplicating it per screen.
 */
export function useMatchesQuery(status?: MatchStatus, date?: string) {
  return useQuery({
    queryKey: ['matches', { status, date }],
    queryFn: () => apiClient<Paginated<MatchListItem>>('/matches/', { status, date }),
  })
}

export function useMatchDetailQuery(matchId: number | null) {
  return useQuery({
    queryKey: ['match', matchId],
    queryFn: () => apiClient<MatchDetail>(`/matches/${matchId}/`),
    enabled: matchId !== null,
  })
}
