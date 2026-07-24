import { useQuery } from '@tanstack/react-query'
import { apiClient } from '../../api/client'
import type { TeamProfile } from './types'

export function useTeamProfileQuery(teamId: number | null) {
  return useQuery({
    queryKey: ['team', teamId],
    queryFn: () => apiClient<TeamProfile>(`/teams/${teamId}/`),
    enabled: teamId !== null,
  })
}
