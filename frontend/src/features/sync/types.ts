export type SyncJobStatus = 'pending' | 'running' | 'completed' | 'cancelled' | 'failed'

export interface SyncJob {
  id: number
  status: SyncJobStatus
  created_at: string | null
  started_at: string | null
  completed_at: string | null
  competitions: string
  seasons: string
  progress_percentage: number
  current_step: string
  cancel_requested: boolean
  error_message: string | null
  logs: string
}

export const SYNC_TERMINAL_STATUSES: readonly SyncJobStatus[] = ['completed', 'cancelled', 'failed']

export function isSyncTerminal(status: SyncJobStatus | undefined): boolean {
  return status !== undefined && SYNC_TERMINAL_STATUSES.includes(status)
}
