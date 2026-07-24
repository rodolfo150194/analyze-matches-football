import { useQuery } from '@tanstack/react-query'
import { apiClient } from './client'
import type { Paginated, TeamSearchResult } from './types'

/** Global team search for the header search box, `GET /api/teams/?search=`. */
export function useTeamSearchQuery(term: string) {
  const query = term.trim()

  return useQuery({
    queryKey: ['team-search', query],
    queryFn: () => apiClient<Paginated<TeamSearchResult>>('/teams/', { search: query }),
    enabled: query.length >= 2,
  })
}
