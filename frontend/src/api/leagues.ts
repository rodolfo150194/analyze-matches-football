import { useQuery } from '@tanstack/react-query'
import { apiClient } from './client'
import type { Competition, Paginated } from './types'

export function useLeaguesQuery() {
  return useQuery({
    queryKey: ['leagues'],
    queryFn: () => apiClient<Paginated<Competition>>('/leagues/'),
  })
}

/** Distinct seasons with match data for a league, newest first. */
export function useSeasonsQuery(leagueId: number | null) {
  return useQuery({
    queryKey: ['seasons', leagueId],
    queryFn: () => apiClient<number[]>(`/leagues/${leagueId}/seasons/`),
    enabled: leagueId !== null,
  })
}

/**
 * All matchdays for a league's season, ascending — unpaginated, unlike
 * `/matches/`, so it doesn't miss early-season jornadas the way deriving
 * them from a page of matches does.
 */
export function useMatchdaysQuery(leagueId: number | null, season: number | null) {
  return useQuery({
    queryKey: ['matchdays', leagueId, season],
    queryFn: () => apiClient<number[]>(`/leagues/${leagueId}/matchdays/`, { season: season ?? undefined }),
    enabled: leagueId !== null && season !== null,
  })
}
