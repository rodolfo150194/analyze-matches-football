import { useQuery } from '@tanstack/react-query'
import { ApiError, apiClient, apiPost } from '../../api/client'
import { isSyncTerminal, type SyncJob } from './types'

/**
 * `POST /api/sync/start/` — creates an ImportJob and spawns the full-flow worker.
 *
 * A `409 Conflict` means a pending/running job already exists (another tab, or
 * a persisted job re-attached on reload); the response body IS that existing
 * job (see SyncViewSet.start), so instead of surfacing an error we adopt it —
 * the dock re-attaches to the already-running sync rather than reporting
 * "No se pudo iniciar".
 */
export async function startSyncJob(): Promise<SyncJob> {
  try {
    return await apiPost<SyncJob>('/sync/start/')
  } catch (error) {
    if (error instanceof ApiError && error.status === 409 && isSyncJob(error.body)) {
      return error.body
    }
    throw error
  }
}

function isSyncJob(value: unknown): value is SyncJob {
  return (
    typeof value === 'object' &&
    value !== null &&
    typeof (value as SyncJob).id === 'number' &&
    typeof (value as SyncJob).status === 'string'
  )
}

/** `GET /api/sync/{id}/` — current status, progress, and accumulated logs. */
export function getSyncJob(jobId: number): Promise<SyncJob> {
  return apiClient<SyncJob>(`/sync/${jobId}/`)
}

/** `POST /api/sync/{id}/cancel/` — requests a stop between phases. */
export function cancelSyncJob(jobId: number): Promise<SyncJob> {
  return apiPost<SyncJob>(`/sync/${jobId}/cancel/`)
}

/**
 * Polls a sync job every 2s while it's pending/running; polling stops on
 * terminal status. Disabled (no request) when `jobId` is null.
 */
export function useSyncJobQuery(jobId: number | null) {
  return useQuery({
    queryKey: ['sync-job', jobId],
    queryFn: () => getSyncJob(jobId as number),
    enabled: jobId !== null,
    refetchInterval: (query) => {
      const status = query.state.data?.status
      return status !== undefined && !isSyncTerminal(status) ? 2000 : false
    },
  })
}
