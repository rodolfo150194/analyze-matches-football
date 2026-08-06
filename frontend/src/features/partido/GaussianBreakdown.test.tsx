import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { apiClient } from '../../api/client'
import type { Paginated } from '../../api/types'
import { GaussianBreakdown } from './GaussianBreakdown'
import type { TeamMini } from '../home/types'
import type { GaussianPrediction } from './types'

vi.mock('../../api/client', async () => {
  const actual = await vi.importActual<typeof import('../../api/client')>('../../api/client')
  return { ...actual, apiClient: vi.fn() }
})

const mockedApiClient = vi.mocked(apiClient)

const homeTeam: TeamMini = { id: 1, name: 'Aston Villa', tla: 'AVL', crest_url: null }
const awayTeam: TeamMini = { id: 2, name: 'Everton', tla: 'EVE', crest_url: null }

function makePrediction(): GaussianPrediction {
  const meta = { mu: 0.3, sigma: 1.4, params_scope: 'competition' as const, mu_source: 'poisson' as const, sample_size: 38 }
  return {
    markets: {
      '1x2': { ...meta, probabilities: { home: 0.45, draw: 0.28, away: 0.27 } },
      handicap: { ...meta, lines: { '-0.5': { home: 0.58, away: 0.42 } } },
      over_under_goals: {
        ...meta,
        mu: 2.6,
        lines: { '2.5': { over: 0.52, under: 0.48 } },
      },
      over_under_corners: {
        ...meta,
        mu: 10.1,
        lines: { '9.5': { over: 0.51, under: 0.49 } },
      },
      over_under_shots: {
        ...meta,
        mu: 24.2,
        lines: { '22.5': { over: 0.6, under: 0.4 } },
      },
      btts: { probability: 0.55, params_scope: 'default' },
    },
  }
}

function renderBreakdown(response: Paginated<GaussianPrediction> | 'loading' | 'error') {
  if (response === 'loading') {
    mockedApiClient.mockReturnValue(new Promise(() => {}))
  } else if (response === 'error') {
    mockedApiClient.mockRejectedValue(new Error('boom'))
  } else {
    mockedApiClient.mockResolvedValue(response)
  }
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={queryClient}>
      <GaussianBreakdown matchId={42} homeTeam={homeTeam} awayTeam={awayTeam} />
    </QueryClientProvider>,
  )
}

describe('GaussianBreakdown', () => {
  it('shows a loading state while gaussian predictions are being fetched', () => {
    renderBreakdown('loading')

    expect(screen.getByText(/cargando predicciones gauss/i)).toBeInTheDocument()
  })

  it('shows an error state when the request fails', async () => {
    renderBreakdown('error')

    expect(await screen.findByText(/no se pudieron cargar las predicciones gauss/i)).toBeInTheDocument()
  })

  it('shows an error state when the endpoint returns no rows for this match', async () => {
    renderBreakdown({ count: 0, next: null, previous: null, results: [] })

    expect(await screen.findByText(/no se pudieron cargar las predicciones gauss/i)).toBeInTheDocument()
  })

  it('renders 1X2, handicap, over/under and BTTS probabilities', async () => {
    renderBreakdown({ count: 1, next: null, previous: null, results: [makePrediction()] })

    expect(await screen.findByText('45.0%')).toBeInTheDocument() // 1x2 home
    expect(screen.getByText('28.0%')).toBeInTheDocument() // 1x2 draw
    expect(screen.getByText('-0.5')).toBeInTheDocument() // handicap line
    expect(screen.getByText('2.5')).toBeInTheDocument() // goals line
    expect(screen.getByText('55.0%')).toBeInTheDocument() // btts
  })

  it('requests the endpoint filtered by match id', async () => {
    renderBreakdown({ count: 1, next: null, previous: null, results: [makePrediction()] })

    await screen.findByText('45.0%')

    expect(mockedApiClient).toHaveBeenCalledWith('/gaussian-predictions/', { match: 42 })
  })
})
