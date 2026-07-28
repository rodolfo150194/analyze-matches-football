import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { apiClient } from '../../api/client'
import { InsightsTab } from './InsightsTab'
import type { TeamMini } from '../home/types'
import type { InsightCategory, MatchInsights } from './types'

vi.mock('../../api/client', async () => {
  const actual = await vi.importActual<typeof import('../../api/client')>('../../api/client')
  return { ...actual, apiClient: vi.fn() }
})

const mockedApiClient = vi.mocked(apiClient)

const homeTeam: TeamMini = { id: 1, name: 'Real Madrid', tla: 'RMA', crest_url: null }
const awayTeam: TeamMini = { id: 2, name: 'Barcelona', tla: 'FCB', crest_url: null }

function makeCategory(overrides: Partial<InsightCategory> = {}): InsightCategory {
  return {
    key: 'corners',
    scopes: {
      h2h: { matches: 8, over_85: 7, under_85: 1, over_95: 6, under_95: 2, over_105: 5, under_105: 3 },
      home: { matches: 10, over_85: 8, under_85: 2, over_95: 7, under_95: 3, over_105: 6, under_105: 4 },
      away: { matches: 10, over_85: 6, under_85: 4, over_95: 5, under_95: 5, over_105: 4, under_105: 6 },
    },
    strategy: {
      market: 'over',
      line: 8.5,
      confidence: 'high',
      agreeing_scopes: ['h2h', 'home', 'away'],
      scopes: {
        h2h: { rate: 0.875, sample: 8 },
        home: { rate: 0.8, sample: 10 },
        away: { rate: 0.6, sample: 10 },
      },
    },
    ...overrides,
  }
}

function renderTab(response: MatchInsights | 'loading' | 'error') {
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
      <InsightsTab matchId={42} homeTeam={homeTeam} awayTeam={awayTeam} />
    </QueryClientProvider>,
  )
}

describe('InsightsTab', () => {
  it('shows a loading state while insights are being fetched', () => {
    renderTab('loading')

    expect(screen.getByText(/cargando insights/i)).toBeInTheDocument()
  })

  it('shows an error state when the request fails', async () => {
    renderTab('error')

    expect(await screen.findByText(/no se pudieron cargar los insights/i)).toBeInTheDocument()
  })

  it('renders a card per category with its strategy sentence when populated', async () => {
    renderTab({ last: 10, h2h_matches: 8, categories: [makeCategory()] })

    expect(await screen.findByText('Córners')).toBeInTheDocument()
    expect(screen.getByText(/Over 8\.5 córners en 7 de 8 enfrentamientos · 88%/)).toBeInTheDocument()
  })

  it('shows "Sin señal clara" when a category has no strategy', async () => {
    renderTab({
      last: 10,
      h2h_matches: 8,
      categories: [makeCategory({ strategy: null })],
    })

    expect(await screen.findByText('Sin señal clara.')).toBeInTheDocument()
  })
})
