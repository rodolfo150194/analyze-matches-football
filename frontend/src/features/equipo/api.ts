import { useQuery } from '@tanstack/react-query'
import { apiClient } from '../../api/client'
import type { SeasonPlayerStats, TeamProfile, TeamStats } from './types'

export function useTeamProfileQuery(teamId: number | null) {
  return useQuery({
    queryKey: ['team', teamId],
    queryFn: () => apiClient<TeamProfile>(`/teams/${teamId}/`),
    enabled: teamId !== null,
  })
}

export function useTeamPlayerStatsQuery(teamId: number | null) {
  return useQuery({
    queryKey: ['team', teamId, 'player-stats'],
    queryFn: () => apiClient<SeasonPlayerStats[]>(`/teams/${teamId}/player-stats/`),
    enabled: teamId !== null,
  })
}

/** All `TeamStats` rows for a team across seasons (newest first), backing the
 * season filter on the season-stats card: `GET /api/teams/:id/season-stats/`.
 * One row per season+competition; callers pick the row with the most matches
 * per season (domestic league over cup). */
export function useTeamSeasonStatsQuery(teamId: number | null) {
  return useQuery({
    queryKey: ['team', teamId, 'season-stats'],
    queryFn: () => apiClient<TeamStats[]>(`/teams/${teamId}/season-stats/`),
    enabled: teamId !== null,
  })
}
