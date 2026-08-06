import { useQuery } from '@tanstack/react-query'
import { apiClient } from '../../api/client'
import type { Paginated } from '../../api/types'
import type {
  GaussianPrediction,
  MatchDetailFull,
  MatchInsights,
  MatchPlayerTrends,
  MatchTendencias,
  TendenciasVenue,
  TendenciasWindow,
} from './types'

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

/**
 * `GET /matches/:id/tendencias/` — per-team trend stats over the last
 * `last` matches, filtered by `venue`. `TendenciasTab` calls this once per
 * side (home/away can have independent venue filters); react-query dedupes
 * the request automatically when both sides happen to share the same
 * `(last, venue)` key.
 */
export function useMatchTendenciasQuery(
  matchId: number | null,
  last: TendenciasWindow,
  venue: TendenciasVenue,
) {
  return useQuery({
    queryKey: ['match', matchId, 'tendencias', last, venue],
    queryFn: () => apiClient<MatchTendencias>(`/matches/${matchId}/tendencias/`, { last, venue }),
    enabled: matchId !== null,
  })
}

/**
 * `GET /matches/:id/player-trends/` — top-5-per-side player trend ranking.
 * Separate/lazy from `tendencias` (design D1): no `venue` param, and only
 * fetched once `PlayerTrendsTab` mounts (tab-gated), not on every render.
 * Uses the backend's own default window (`last=10`) — no window toggle in
 * this tab, unlike `TendenciasTab`.
 */
export function useMatchPlayerTrendsQuery(matchId: number | null) {
  return useQuery({
    queryKey: ['match', matchId, 'player-trends'],
    queryFn: () => apiClient<MatchPlayerTrends>(`/matches/${matchId}/player-trends/`),
    enabled: matchId !== null,
  })
}

/**
 * `GET /matches/:id/insights/` — cross-scope "best combined market" per
 * category (result/goals/corners/shots/shots_on_target/cards), each backed
 * by up to 3 independently-agreeing scopes (h2h/home/away). Same window
 * toggle shape as `useMatchTendenciasQuery`, no venue filter.
 */
export function useMatchInsightsQuery(matchId: number | null, last: TendenciasWindow) {
  return useQuery({
    queryKey: ['match', matchId, 'insights', last],
    queryFn: () => apiClient<MatchInsights>(`/matches/${matchId}/insights/`, { last }),
    enabled: matchId !== null,
  })
}

/** `GET /gaussian-predictions/?match=:id` — paginated list filtered to one match; returns its single row. */
export function useMatchGaussianQuery(matchId: number | null) {
  return useQuery({
    queryKey: ['match', matchId, 'gaussian-predictions'],
    queryFn: async () => {
      const page = await apiClient<Paginated<GaussianPrediction>>('/gaussian-predictions/', {
        match: matchId ?? undefined,
      })
      return page.results[0] ?? null
    },
    enabled: matchId !== null,
  })
}
