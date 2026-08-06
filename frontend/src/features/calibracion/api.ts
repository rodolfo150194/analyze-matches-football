import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { apiClient, apiPost } from '../../api/client'
import type { CalibrationJob, LatestCalibrationResponse, StartCalibrationParams } from './types'

const ACTIVE_STATUSES = new Set(['pending', 'running'])

export const calibrationJobKey = (id: number) => ['trend-calibration', 'job', id]
export const latestCalibrationKey = ['trend-calibration', 'latest']

export function startCalibration(body: StartCalibrationParams) {
  return apiPost<CalibrationJob>('/trend-calibration/start/', body)
}

export function getCalibrationJob(id: number) {
  return apiClient<CalibrationJob>(`/trend-calibration/${id}/`)
}

export function cancelCalibration(id: number) {
  return apiPost<CalibrationJob>(`/trend-calibration/${id}/cancel/`)
}

export function getLatestCalibration() {
  return apiClient<LatestCalibrationResponse>('/trend-calibration/latest/')
}

export function useStartCalibrationMutation() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: startCalibration,
    onSuccess: (job) => queryClient.setQueryData(calibrationJobKey(job.id), job),
  })
}

/** Polls the job every 2s while it is pending/running; stops on terminal state. */
export function useCalibrationJobQuery(id: number | null) {
  return useQuery({
    queryKey: calibrationJobKey(id as number),
    queryFn: () => getCalibrationJob(id as number),
    enabled: id !== null,
    refetchInterval: (query) => {
      const status = query.state.data?.status
      return status !== undefined && ACTIVE_STATUSES.has(status) ? 2000 : false
    },
  })
}

export function useCancelCalibrationMutation(id: number | null) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: () => cancelCalibration(id as number),
    onSuccess: (job) => queryClient.setQueryData(calibrationJobKey(job.id), job),
  })
}

/** Most recent calibration job — used to re-attach a running job across reloads. */
export function useLatestCalibrationQuery(enabled: boolean) {
  return useQuery({
    queryKey: latestCalibrationKey,
    queryFn: getLatestCalibration,
    enabled,
  })
}
