import { describe, expect, it, vi, beforeEach } from 'vitest'
import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { ApiError, apiClient, apiPost } from '../../api/client'
import { SyncDock } from './SyncDock'
import { SyncJobProvider } from './SyncJobContext'
import type { SyncJob } from './types'

// Spread the real module (keeps the genuine ApiError class for instanceof) and
// override only the network fns — avoids the circular-mock TDZ landmine of
// referencing the mocked module's own export inside the factory.
vi.mock('../../api/client', async () => {
  const actual = await vi.importActual<typeof import('../../api/client')>('../../api/client')
  return { ...actual, apiClient: vi.fn(), apiPost: vi.fn() }
})

const mockedApiClient = vi.mocked(apiClient)

const ACTIVE_JOB_KEY = 'onside-stats:sync:active-job'

function makeJob(overrides: Partial<SyncJob> = {}): SyncJob {
  return {
    id: 7,
    status: 'running',
    created_at: '2026-08-01T10:00:00Z',
    started_at: '2026-08-01T10:00:01Z',
    completed_at: null,
    competitions: '',
    seasons: '2026',
    progress_percentage: 42,
    current_step: 'sync_scheduled --season 2026',
    cancel_requested: false,
    error_message: null,
    logs: '=== sync_scheduled --season 2026 ===\nfixtures ok\n[ERROR GLOBAL] boom',
    ...overrides,
  }
}

function renderDock(client?: QueryClient) {
  const queryClient = client ?? new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  const utils = render(
    <QueryClientProvider client={queryClient}>
      <SyncJobProvider>
        <SyncDock />
      </SyncJobProvider>
    </QueryClientProvider>,
  )
  return { ...utils, queryClient }
}

describe('SyncDock', () => {
  beforeEach(() => {
    window.localStorage.clear()
  })

  it('renders nothing when no job is tracked', () => {
    renderDock()

    expect(screen.queryByLabelText(/consola de sincronización/i)).not.toBeInTheDocument()
  })

  it('shows status, step, and percentage for a running job', async () => {
    window.localStorage.setItem(ACTIVE_JOB_KEY, '7')
    mockedApiClient.mockResolvedValue(makeJob())

    renderDock()

    const dock = await screen.findByLabelText(/consola de sincronización/i)
    expect(dock).toBeInTheDocument()
    expect(screen.getByText('Sincronizando')).toBeInTheDocument()
    expect(screen.getByText('42%')).toBeInTheDocument()
    expect(screen.getByText('sync_scheduled --season 2026')).toBeInTheDocument()
  })

  it('expands to show logs and auto-reveals on job start', async () => {
    window.localStorage.setItem(ACTIVE_JOB_KEY, '7')
    mockedApiClient.mockResolvedValue(makeJob())

    renderDock()

    await screen.findByLabelText(/consola de sincronización/i)
    // Auto-expanded on mount when a job exists.
    expect(screen.getByText('fixtures ok')).toBeInTheDocument()
    // Logs are colored by prefix — check content is present, not classes.
    expect(screen.getByText('[ERROR GLOBAL] boom')).toBeInTheDocument()
  })

  it('collapses logs with the chevron toggle', async () => {
    const user = userEvent.setup()
    window.localStorage.setItem(ACTIVE_JOB_KEY, '7')
    mockedApiClient.mockResolvedValue(makeJob())

    renderDock()

    await screen.findByLabelText(/consola de sincronización/i)
    await user.click(screen.getByRole('button', { name: 'Ocultar logs' }))

    expect(screen.queryByText('fixtures ok')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Ver logs' })).toBeInTheDocument()
  })

  it('shows a terminal state and a Cerrar button when completed', async () => {
    window.localStorage.setItem(ACTIVE_JOB_KEY, '7')
    mockedApiClient.mockResolvedValue(
      makeJob({ status: 'completed', progress_percentage: 100, current_step: 'Flujo completo' }),
    )

    renderDock()

    await screen.findByLabelText(/consola de sincronización/i)
    // 'Completado' renders in the status label; the step caption shows the
    // backend's current_step ('Flujo completo') instead.
    expect(screen.getAllByText('Completado').length).toBeGreaterThan(0)
    expect(screen.getByText('Flujo completo')).toBeInTheDocument()
    // No Cancelar while completed; Cerrar dismisses the terminal dock.
    expect(screen.queryByRole('button', { name: 'Cancelar' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: /cerrar/i })).toBeInTheDocument()
  })

  it('shows the error_message for a failed job', async () => {
    window.localStorage.setItem(ACTIVE_JOB_KEY, '7')
    mockedApiClient.mockResolvedValue(
      makeJob({
        status: 'failed',
        current_step: 'sync_scheduled --season 2026',
        error_message: 'No seasons resolvable from job.seasons',
      }),
    )

    renderDock()

    await screen.findByLabelText(/consola de sincronización/i)
    expect(screen.getByText('Error')).toBeInTheDocument()
    expect(screen.getByText('No seasons resolvable from job.seasons')).toBeInTheDocument()
  })

  it('closes when the persisted job no longer exists (404 cleanup)', async () => {
    window.localStorage.setItem(ACTIVE_JOB_KEY, '7')
    mockedApiClient.mockRejectedValue(new ApiError(404, 'Not Found'))

    renderDock()

    // A real 404 (job genuinely gone) drops the stale id so a fresh sync can
    // start. waitFor lets the query rejection settle before asserting.
    await waitFor(() => expect(window.localStorage.getItem(ACTIVE_JOB_KEY)).toBeNull())
    expect(screen.queryByLabelText(/consola de sincronización/i)).not.toBeInTheDocument()
  })

  it('keeps the persisted job on a transient network error (no 404)', async () => {
    window.localStorage.setItem(ACTIVE_JOB_KEY, '7')
    mockedApiClient.mockRejectedValue(new Error('network down'))

    const { queryClient } = renderDock()

    // Wait for the poll to actually fail, then prove the id survives an error
    // that is not a 404 — a reload can still re-attach to the running job.
    await waitFor(() => expect(queryClient.getQueryState(['sync-job', 7])?.status).toBe('error'))
    expect(window.localStorage.getItem(ACTIVE_JOB_KEY)).toBe('7')
    expect(screen.queryByLabelText(/consola de sincronización/i)).not.toBeInTheDocument()
  })

  it('keeps showing the last known job when a poll fails after success', async () => {
    window.localStorage.setItem(ACTIVE_JOB_KEY, '7')
    // Simulate a previously successful poll: seed the cache BEFORE mount so a
    // failed fetch preserves last-known data instead of dropping the dock
    // while the job is still running server-side.
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    })
    queryClient.setQueryData(['sync-job', 7], makeJob())
    mockedApiClient.mockRejectedValue(new Error('network down'))

    renderDock(queryClient)

    const dock = await screen.findByLabelText(/consola de sincronización/i)
    expect(dock).toBeInTheDocument()
    expect(screen.getByText('Sincronizando')).toBeInTheDocument()
    expect(window.localStorage.getItem(ACTIVE_JOB_KEY)).toBe('7')
  })

  it('calls cancelSyncJob when Cancelar is clicked', async () => {
    const user = userEvent.setup()
    window.localStorage.setItem(ACTIVE_JOB_KEY, '7')
    mockedApiClient.mockResolvedValue(makeJob())
    vi.mocked(apiPost).mockResolvedValue(makeJob({ cancel_requested: true }))

    renderDock()

    await screen.findByLabelText(/consola de sincronización/i)
    await user.click(screen.getByRole('button', { name: 'Cancelar' }))

    expect(apiPost).toHaveBeenCalledWith('/sync/7/cancel/')
  })

  it('shows Cancelando… and disables the button while the cancel request is in flight', async () => {
    const user = userEvent.setup()
    window.localStorage.setItem(ACTIVE_JOB_KEY, '7')
    mockedApiClient.mockResolvedValue(makeJob())
    let resolveCancel!: (job: SyncJob) => void
    vi.mocked(apiPost).mockReturnValue(
      new Promise((resolve) => {
        resolveCancel = resolve
      }),
    )

    renderDock()

    await screen.findByLabelText(/consola de sincronización/i)
    await user.click(screen.getByRole('button', { name: 'Cancelar' }))

    const cancellingBtn = await screen.findByRole('button', { name: 'Cancelando…' })
    expect(cancellingBtn).toBeDisabled()

    // Let the in-flight request settle so the mutation isn't left pending.
    await act(async () => {
      resolveCancel(makeJob({ cancel_requested: true }))
    })
  })
})
