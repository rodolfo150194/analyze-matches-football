import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { apiClient } from '../../api/client'
import { PlayerTrendsTab } from './PlayerTrendsTab'
import type { TeamMini } from '../home/types'
import type { MatchPlayerTrends, PlayerTrend } from './types'

vi.mock('../../api/client', async () => {
  const actual = await vi.importActual<typeof import('../../api/client')>('../../api/client')
  return { ...actual, apiClient: vi.fn() }
})

const mockedApiClient = vi.mocked(apiClient)

const homeTeam: TeamMini = { id: 1, name: 'Aston Villa', tla: 'AVL', crest_url: null }
const awayTeam: TeamMini = { id: 2, name: 'Everton', tla: 'EVE', crest_url: null }

function makePlayer(overrides: Partial<PlayerTrend> = {}): PlayerTrend {
  const market = { rate: 0.5, avg: 1, line: 1, appearances: 8 }
  return {
    player_id: 1,
    name: 'O. Watkins',
    position: 'FW',
    photo: null,
    appearances: 8,
    headline: 'goals',
    markets: {
      goals: market,
      assists: market,
      shots: market,
      shots_on_target: market,
      key_passes: market,
      tackles: market,
      yellow_card: market,
      xg: market,
      xa: market,
      rating: market,
    },
    ...overrides,
  }
}

function renderTab(response: MatchPlayerTrends | 'loading' | 'error') {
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
      <PlayerTrendsTab matchId={42} homeTeam={homeTeam} awayTeam={awayTeam} />
    </QueryClientProvider>,
  )
}

describe('PlayerTrendsTab', () => {
  it('shows a loading state while player trends are being fetched', () => {
    renderTab('loading')

    expect(screen.getByText(/cargando tendencias de jugadores/i)).toBeInTheDocument()
  })

  it('shows an error state when the request fails', async () => {
    renderTab('error')

    expect(await screen.findByText(/no se pudieron cargar las tendencias de jugadores/i)).toBeInTheDocument()
  })

  it('renders both team names and their ranked players', async () => {
    renderTab({ last: 10, home: [makePlayer()], away: [makePlayer({ player_id: 2, name: 'D. Calvert-Lewin' })] })

    expect(await screen.findByText('Aston Villa')).toBeInTheDocument()
    expect(screen.getByText('Everton')).toBeInTheDocument()
    expect(screen.getByText('O. Watkins')).toBeInTheDocument()
    expect(screen.getByText('D. Calvert-Lewin')).toBeInTheDocument()
  })

  it('shows a "datos insuficientes" message for a side with no eligible players', async () => {
    renderTab({ last: 10, home: [], away: [makePlayer()] })

    expect(await screen.findByText('Datos insuficientes para mostrar jugadores.')).toBeInTheDocument()
  })

  it('notes when a side has fewer than 5 eligible players', async () => {
    renderTab({ last: 10, home: [makePlayer()], away: [makePlayer({ player_id: 2 })] })

    expect(await screen.findAllByText(/de 5 jugadores elegibles/i)).toHaveLength(2)
  })
})
