import { useQuery } from '@tanstack/react-query'
import { apiClient } from '../../api/client'
import type { SeasonPlayerStats, TeamProfile } from './types'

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
