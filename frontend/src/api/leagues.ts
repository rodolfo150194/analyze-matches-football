import { useQuery } from '@tanstack/react-query'
import { apiClient } from './client'
import type { Competition, Paginated } from './types'

export function useLeaguesQuery() {
  return useQuery({
    queryKey: ['leagues'],
    queryFn: () => apiClient<Paginated<Competition>>('/leagues/'),
  })
}
