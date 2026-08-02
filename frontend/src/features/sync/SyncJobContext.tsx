import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { ApiError } from '../../api/client'
import { cancelSyncJob, startSyncJob, useSyncJobQuery } from './api'
import { isSyncTerminal, type SyncJob } from './types'

const ACTIVE_JOB_KEY = 'onside-stats:sync:active-job'

function readActiveJobId(): number | null {
  try {
    const raw = window.localStorage.getItem(ACTIVE_JOB_KEY)
    if (raw === null) return null
    const parsed = Number(raw)
    return Number.isInteger(parsed) && parsed > 0 ? parsed : null
  } catch {
    return null
  }
}

function writeActiveJobId(jobId: number | null): void {
  try {
    if (jobId === null) {
      window.localStorage.removeItem(ACTIVE_JOB_KEY)
    } else {
      window.localStorage.setItem(ACTIVE_JOB_KEY, String(jobId))
    }
  } catch {
    // persistence is best-effort
  }
}

interface SyncJobContextValue {
  /** The job being tracked, or null when no job is active. */
  job: SyncJob | null
  /** True while the job is pending/running (button disabled, dock active). */
  isRunning: boolean
  /** Starts a full sync and tracks it. Throws on API failure. */
  startSync: () => Promise<void>
  /** Requests cancellation of the running job. */
  cancelSync: () => Promise<void>
  /** Clears the tracked job (dock closes; terminal jobs only). */
  dismissSync: () => void
}

const SyncJobContext = createContext<SyncJobContextValue | null>(null)

export function SyncJobProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient()
  const [activeJobId, setActiveJobId] = useState<number | null>(() => readActiveJobId())

  // Re-attach on reload: if the persisted job id no longer exists server-side
  // (e.g. dev DB was reset), the query errors → treat as no active job.
  // Prefer the last successful snapshot: a transient network error during
  // polling keeps the last known job visible (and polling continues via the
  // refetchInterval, which reads query.state.data) instead of dropping the
  // dock for a job that is still running server-side. A genuine 404 leaves
  // no data at all, which is handled by the cleanup effect below.
  const jobQuery = useSyncJobQuery(activeJobId)
  const job = jobQuery.data ?? null
  const isRunning = job !== null && !isSyncTerminal(job.status)

  // The mutation's onSuccess handles both state and persistence; startSync
  // just awaits it (startSyncJob adopts a 409's running job, so onSuccess
  // still fires with the re-attached job).
  const startMutation = useMutation({
    mutationFn: startSyncJob,
    onSuccess: (created) => {
      setActiveJobId(created.id)
      writeActiveJobId(created.id)
    },
  })

  const cancelMutation = useMutation({
    mutationFn: (jobId: number) => cancelSyncJob(jobId),
    onSuccess: (updated) => {
      queryClient.setQueryData(['sync-job', updated.id], updated)
    },
  })

  const startSync = useCallback(async () => {
    await startMutation.mutateAsync()
  }, [startMutation])

  const cancelSync = useCallback(async () => {
    if (activeJobId === null) return
    await cancelMutation.mutateAsync(activeJobId)
  }, [activeJobId, cancelMutation])

  const dismissSync = useCallback(() => {
    setActiveJobId(null)
    writeActiveJobId(null)
    queryClient.removeQueries({ queryKey: ['sync-job'] })
  }, [queryClient])

  // Only a real 404 (job genuinely gone — e.g. dev DB reset) drops the
  // persisted id so the dock closes and a fresh sync can start. Network
  // errors and other failures keep the stored id: the job may still be
  // running server-side, so a reload can re-attach to it.
  useEffect(() => {
    if (
      activeJobId !== null &&
      jobQuery.isError &&
      jobQuery.error instanceof ApiError &&
      jobQuery.error.status === 404
    ) {
      setActiveJobId(null)
      writeActiveJobId(null)
    }
  }, [activeJobId, jobQuery.isError, jobQuery.error])

  const value = useMemo<SyncJobContextValue>(
    () => ({ job, isRunning, startSync, cancelSync, dismissSync }),
    [job, isRunning, startSync, cancelSync, dismissSync],
  )

  return <SyncJobContext.Provider value={value}>{children}</SyncJobContext.Provider>
}

export function useSyncJob(): SyncJobContextValue {
  const ctx = useContext(SyncJobContext)
  if (ctx === null) {
    throw new Error('useSyncJob must be used within a SyncJobProvider')
  }
  return ctx
}
