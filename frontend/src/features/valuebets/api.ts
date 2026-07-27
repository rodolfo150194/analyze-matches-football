import { useQuery } from '@tanstack/react-query'
import { apiClient } from '../../api/client'
import type { ValueBetsResponse } from './types'

export interface ValueBetsQueryOptions {
  /** Matches the API's own param name (see `MatchViewSet`/`PredictionViewSet`) — NOT `league`. */
  competition?: number
  minEdge?: number
  minGrade?: string
  market?: string
  dateFrom?: string
  dateTo?: string
  page?: number
}

/**
 * `GET /api/value-bets/` — ranked value-bet rows, computed at request time
 * server-side (no persistence). `staleTime` matches the odds refresh cadence
 * (`sync_scheduled` cycle), not a UI polling interval.
 */
export function useValueBetsQuery(options: ValueBetsQueryOptions = {}) {
  const { competition, minEdge, minGrade, market, dateFrom, dateTo, page } = options
  return useQuery({
    queryKey: ['value-bets', { competition, minEdge, minGrade, market, dateFrom, dateTo, page }],
    queryFn: () =>
      apiClient<ValueBetsResponse>('/value-bets/', {
        competition,
        min_edge: minEdge,
        min_grade: minGrade,
        market,
        date_from: dateFrom,
        date_to: dateTo,
        page,
      }),
    staleTime: 5 * 60_000,
  })
}
