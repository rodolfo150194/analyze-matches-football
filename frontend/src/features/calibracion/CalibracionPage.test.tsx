import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { apiClient, apiPost } from '../../api/client'
import { CalibracionPage } from './CalibracionPage'
import type { CalibrationJob } from './types'

vi.mock('../../api/client', () => ({
  apiClient: vi.fn(),
  apiPost: vi.fn(),
}))

const mockedApiClient = vi.mocked(apiClient)
const mockedApiPost = vi.mocked(apiPost)

const runningJob: CalibrationJob = {
  id: 7,
  status: 'running',
  created_at: '2026-01-01T00:00:00Z',
  started_at: '2026-01-01T00:00:01Z',
  completed_at: null,
  competitions: '',
  seasons: '',
  params: {
    kind: 'trend_calibration',
    start_date: '2024-01-01',
    end_date: '2024-12-31',
    persist: true,
  },
  progress_percentage: 50,
  current_step: 'Ejecutando backtest_trends…',
  cancel_requested: false,
  error_message: null,
  logs: '=== backtest_trends ===\nlinea de log\n',
  result_counts: null,
}

const failedJob: CalibrationJob = {
  ...runningJob,
  status: 'failed',
  error_message: 'Faltan parámetros requeridos',
}

const completedJob: CalibrationJob = {
  ...runningJob,
  status: 'completed',
  progress_percentage: 100,
  result_counts: JSON.stringify({
    over_25: { 5: { events: 12, fired_events: 8, baseline: 0.5, precision: 0.667, lift: 0.167 } },
    confidence_calibration: {
      5: { confidence_level: 0.85, z: 1.44, precision: 0.7, baseline_precision: 0.5, lift: 0.2, events: 20, matches_evaluated: 40 },
    },
  }),
}

function renderPage() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter>
        <CalibracionPage />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

/**
 * The page makes two different apiClient shapes: `/latest/` returns the
 * `{ job }` envelope, the per-job query returns a raw `CalibrationJob`.
 * Chain `mockResolvedValueOnce({ job })` for latest, then resolve raw jobs.
 */
function mockLatestAndJob(latest: CalibrationJob | null, job = latest) {
  mockedApiClient
    .mockResolvedValueOnce({ job: latest })
    .mockResolvedValue(job)
}

describe('CalibracionPage', () => {
  beforeEach(() => {
    vi.resetAllMocks()
  })

  it('starts a calibration job and renders its live progress and logs', async () => {
    const user = userEvent.setup()
    mockLatestAndJob(null, runningJob)
    mockedApiPost.mockResolvedValue(runningJob)

    renderPage()

    await user.type(screen.getByLabelText(/fecha inicio/i), '2024-01-01')
    await user.type(screen.getByLabelText(/fecha fin/i), '2024-12-31')
    await user.click(screen.getByRole('button', { name: /ejecutar backtest/i }))

    expect(mockedApiPost).toHaveBeenCalledWith('/trend-calibration/start/', {
      start_date: '2024-01-01',
      end_date: '2024-12-31',
      persist: true,
    })

    expect(await screen.findByText(/en ejecución/i)).toBeInTheDocument()
    expect(screen.getByText('50%')).toBeInTheDocument()
    expect(screen.getByText(/linea de log/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /cancelar/i })).toBeInTheDocument()
  })

  it('submits optional competitions and markets and can disable persist', async () => {
    const user = userEvent.setup()
    mockLatestAndJob(null)
    mockedApiPost.mockResolvedValue({ ...runningJob, status: 'pending' })

    renderPage()

    await user.type(screen.getByLabelText(/fecha inicio/i), '2024-01-01')
    await user.type(screen.getByLabelText(/fecha fin/i), '2024-12-31')
    await user.type(screen.getByLabelText(/competiciones/i), 'PL,PD')
    await user.type(screen.getByLabelText(/mercados/i), 'over_25,btts')
    await user.click(screen.getByRole('checkbox', { name: /persistir/i }))
    await user.click(screen.getByRole('button', { name: /ejecutar backtest/i }))

    expect(mockedApiPost).toHaveBeenCalledWith('/trend-calibration/start/', {
      start_date: '2024-01-01',
      end_date: '2024-12-31',
      competitions: 'PL,PD',
      markets: 'over_25,btts',
      persist: false,
    })
  })

  it('re-attaches to a running job from latest on mount', async () => {
    mockLatestAndJob(runningJob)

    renderPage()

    expect(await screen.findByText(/en ejecución/i)).toBeInTheDocument()
    expect(screen.getByText('50%')).toBeInTheDocument()
  })

  it('cancels an active job', async () => {
    const user = userEvent.setup()
    mockLatestAndJob(runningJob)
    mockedApiPost.mockResolvedValue({ ...runningJob, status: 'cancelled', cancel_requested: true })

    renderPage()

    await user.click(await screen.findByRole('button', { name: /cancelar/i }))

    expect(mockedApiPost).toHaveBeenCalledWith('/trend-calibration/7/cancel/')
  })

  it('surfaces a terminal failed job with its error message', async () => {
    mockLatestAndJob(failedJob)

    renderPage()

    expect(await screen.findByText(/fallido/i)).toBeInTheDocument()
    expect(screen.getByText(/faltan parámetros requeridos/i)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /cancelar/i })).not.toBeInTheDocument()
  })

  it('renders the structured backtest report table when result_counts is present', async () => {
    mockLatestAndJob(completedJob)

    renderPage()

    expect(await screen.findByText('over_25')).toBeInTheDocument()
    expect(screen.getAllByText('#5')).toHaveLength(2)
    expect(screen.getByText('66.7%')).toBeInTheDocument()
    expect(screen.getByText('Barrido de confianza')).toBeInTheDocument()
  })

  it('runs a calibration for a jornada picked via competición/temporada/jornada', async () => {
    const user = userEvent.setup()
    const league = {
      id: 5,
      name: 'Premier League',
      code: 'PL',
      country: 'England',
      country_code: 'EN',
      country_flag: null,
      logo_url: null,
      current_season: 2024,
    }
    const match = {
      id: 42,
      competition_id: 5,
      season: 2024,
      matchday: 10,
      home_team: { id: 1, name: 'Home FC', tla: 'HOM', crest_url: null },
      away_team: { id: 2, name: 'Away FC', tla: 'AWY', crest_url: null },
      utc_date: '2024-05-10T18:00:00Z',
      status: 'FINISHED',
      home_score: 1,
      away_score: 0,
      result: 'H',
    }

    mockedApiClient.mockImplementation(async (path: string) => {
      if (path === '/trend-calibration/latest/') return { job: null }
      if (path === '/leagues/') return { count: 1, next: null, previous: null, results: [league] }
      if (path === '/leagues/5/seasons/') return [2024]
      if (path === '/leagues/5/matchdays/') return [10]
      if (path === '/matches/') return { count: 1, next: null, previous: null, results: [match] }
      throw new Error(`unexpected path ${path}`)
    })
    mockedApiPost.mockResolvedValue({ ...runningJob, status: 'pending' })

    renderPage()

    await user.click(screen.getByRole('radio', { name: /jornada/i }))
    await user.selectOptions(await screen.findByLabelText(/competición/i), '5')
    await user.selectOptions(await screen.findByLabelText(/^jornada$/i), '10')

    await user.click(await screen.findByRole('button', { name: /ejecutar backtest/i }))

    expect(mockedApiPost).toHaveBeenCalledWith('/trend-calibration/start/', {
      start_date: '2024-05-09',
      end_date: '2024-05-11',
      persist: true,
      competitions: 'PL',
    })
  })

  it('shows an error when the start request fails', async () => {
    const user = userEvent.setup()
    mockLatestAndJob(null)
    mockedApiPost.mockRejectedValue(new Error('boom'))

    renderPage()

    await user.type(screen.getByLabelText(/fecha inicio/i), '2024-01-01')
    await user.type(screen.getByLabelText(/fecha fin/i), '2024-12-31')
    await user.click(screen.getByRole('button', { name: /ejecutar backtest/i }))

    expect(await screen.findByText(/no se pudo iniciar la calibración/i)).toBeInTheDocument()
  })
})
