import { useQuery } from '@tanstack/react-query'
import { apiClient } from '../../api/client'
import type { Paginated } from '../../api/types'
import type { MatchDetail, MatchListItem, MatchTrendsByMatch } from './types'

export interface MatchesQueryOptions {
  date?: string
  tz?: string
  competition?: number
  season?: number
  matchday?: number
  pageSize?: number
  enabled?: boolean
}

/**
 * `date` (`YYYY-MM-DD`) is an optional filter, added for Calendario
 * (Batch C5), which needs matches for a single day across every status —
 * extending this hook keeps the one `/matches/` fetch path shared instead of
 * duplicating it per screen. Home reuses it for "today's matches", paired
 * with `tz` (IANA name, e.g. `America/Argentina/Buenos_Aires`) so the
 * backend interprets `date` as a calendar day in the visitor's timezone
 * instead of UTC.
 *
 * `competition`/`season`/`matchday`/`pageSize` were added for Tabla's
 * fixtures list (jornada/season browsing) — same rationale, one shared
 * `/matches/` fetch path instead of a per-screen duplicate.
 */
export function useMatchesQuery(options: MatchesQueryOptions = {}) {
  const { date, tz, competition, season, matchday, pageSize, enabled = true } = options
  return useQuery({
    queryKey: ['matches', { date, tz, competition, season, matchday, pageSize }],
    queryFn: () =>
      apiClient<Paginated<MatchListItem>>('/matches/', {
        date,
        tz,
        competition,
        season,
        matchday,
        page_size: pageSize,
      }),
    enabled,
  })
}

export interface MatchTrendsQueryOptions {
  date: string
  tz?: string
  enabled?: boolean
}

/**
 * Trend hit-rates for every match on `date` (`GET /matches/trends/`), used
 * by the Home trend filter chips. `date` is required — the backend rejects
 * the request without it (computing trends for every match ever imported
 * would be both meaningless and very slow).
 */
export function useMatchTrendsQuery(options: MatchTrendsQueryOptions) {
  const { date, tz, enabled = true } = options
  return useQuery({
    queryKey: ['match-trends', { date, tz }],
    queryFn: () => apiClient<MatchTrendsByMatch>('/matches/trends/', { date, tz }),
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
