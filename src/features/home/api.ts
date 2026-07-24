import { useQuery } from '@tanstack/react-query'
import { apiClient } from '../../api/client'
import type { Paginated } from '../../api/types'
import type { MatchDetail, MatchListItem, MatchStatus } from './types'

export interface MatchesQueryOptions {
  status?: MatchStatus
  date?: string
  competition?: number
  season?: number
  matchday?: number
  pageSize?: number
  enabled?: boolean
}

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
 *
 * `competition`/`season`/`matchday`/`pageSize` were added for Tabla's
 * fixtures list (jornada/season browsing) — same rationale, one shared
 * `/matches/` fetch path instead of a per-screen duplicate.
 */
export function useMatchesQuery(options: MatchesQueryOptions = {}) {
  const { status, date, competition, season, matchday, pageSize, enabled = true } = options
  return useQuery({
    queryKey: ['matches', { status, date, competition, season, matchday, pageSize }],
    queryFn: () =>
      apiClient<Paginated<MatchListItem>>('/matches/', {
        status,
        date,
        competition,
        season,
        matchday,
        page_size: pageSize,
      }),
    enabled,
  })
}

export function useMatchDetailQuery(matchId: number | null) {
  return useQuery({
    queryKey: ['match', matchId],
    queryFn: () => apiClient<MatchDetail>(`/matches/${matchId}/`),
    enabled: matchId !== null,
  })
}
