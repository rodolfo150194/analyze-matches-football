import { describe, expect, it, vi, beforeEach } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { ApiError, apiClient, apiPost } from '../../api/client'
import { SyncButton } from './SyncButton'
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
const mockedApiPost = vi.mocked(apiPost)

function makeJob(overrides: Partial<SyncJob> = {}): SyncJob {
  return {
    id: 9,
    status: 'running',
    created_at: '2026-08-01T10:00:00Z',
    started_at: null,
    completed_at: null,
    competitions: '',
    seasons: '2026',
    progress_percentage: 0,
    current_step: '',
    cancel_requested: false,
    error_message: null,
    logs: '',
    ...overrides,
  }
}

function renderButton() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <SyncJobProvider>
        <SyncButton />
      </SyncJobProvider>
    </QueryClientProvider>,
  )
}

describe('SyncButton', () => {
  beforeEach(() => {
    window.localStorage.clear()
  })

  it('starts a sync job on click', async () => {
    const user = userEvent.setup()
    mockedApiPost.mockResolvedValue(makeJob({ status: 'pending' }))
    // The provider polls the created job via apiClient — resolve it so the
    // dock/button see a tracked (non-terminal) job and flip to disabled.
    mockedApiClient.mockResolvedValue(makeJob({ status: 'pending' }))

    renderButton()

    const button = screen.getByRole('button', { name: /sincronizar/i })
    expect(button).toBeEnabled()

    await user.click(button)

    expect(mockedApiPost).toHaveBeenCalledWith('/sync/start/')
    expect(await screen.findByRole('button', { name: /sincronizando/i })).toBeDisabled()
  })

  it('does not allow starting twice while a job runs', async () => {
    const user = userEvent.setup()
    mockedApiPost.mockResolvedValue(makeJob({ status: 'pending' }))
    mockedApiClient.mockResolvedValue(makeJob({ status: 'pending' }))

    renderButton()

    const button = screen.getByRole('button', { name: /sincronizar/i })
    await user.click(button)

    const running = await screen.findByRole('button', { name: /sincronizando/i })
    expect(running).toBeDisabled()
  })

  it('stays enabled when the start request fails', async () => {
    const user = userEvent.setup()
    mockedApiPost.mockRejectedValue(new Error('network down'))

    renderButton()

    const button = screen.getByRole('button', { name: /sincronizar/i })
    await user.click(button)

    expect(await screen.findByRole('button', { name: /sincronizar/i })).toBeEnabled()
  })

  it('shows the error title when start fails', async () => {
    const user = userEvent.setup()
    mockedApiPost.mockRejectedValue(new Error('network down'))

    renderButton()

    await user.click(screen.getByRole('button', { name: /sincronizar/i }))

    expect(await screen.findByTitle(/no se pudo iniciar/i)).toBeInTheDocument()
  })

  it('adopts an already-running job when start returns 409', async () => {
    const user = userEvent.setup()
    // 409 Conflict body IS the running job (see SyncViewSet.start); the
    // button should re-attach to it instead of showing an error.
    mockedApiPost.mockRejectedValue(new ApiError(409, 'Conflict', makeJob({ id: 42 })))
    mockedApiClient.mockResolvedValue(makeJob({ id: 42 }))

    renderButton()

    await user.click(screen.getByRole('button', { name: /sincronizar/i }))

    expect(await screen.findByRole('button', { name: /sincronizando/i })).toBeDisabled()
    expect(screen.queryByTitle(/no se pudo iniciar/i)).not.toBeInTheDocument()
    // The adopted id (42, not the fixture default 9) drives the polling.
    expect(mockedApiClient).toHaveBeenCalledWith('/sync/42/')
  })

  it('is disabled while a persisted running job is tracked', async () => {
    window.localStorage.setItem('onside-stats:sync:active-job', '9')
    mockedApiClient.mockResolvedValue(makeJob())

    renderButton()

    expect(await screen.findByRole('button', { name: /sincronizando/i })).toBeDisabled()
  })
})
