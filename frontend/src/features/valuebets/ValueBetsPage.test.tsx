import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { apiClient } from '../../api/client'
import { ValueBetsPage } from './ValueBetsPage'
import type { Competition, Paginated } from '../../api/types'
import type { ValueBet, ValueBetsResponse } from './types'

vi.mock('../../api/client', () => ({
  apiClient: vi.fn(),
}))

const mockedApiClient = vi.mocked(apiClient)

function renderValueBetsPage() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={['/value-bets']}>
        <ValueBetsPage />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

function makeCompetition(overrides: Partial<Competition> = {}): Competition {
  return {
    id: 1,
    name: 'Premier League',
    code: 'PL',
    country: 'England',
    country_code: 'GB',
    country_flag: null,
    logo_url: null,
    current_season: 2025,
    ...overrides,
  }
}

function makeValueBet(overrides: Partial<ValueBet> = {}): ValueBet {
  return {
    match: {
      id: 1,
      utc_date: '2026-08-01T18:00:00Z',
      home_team: { id: 1, name: 'Arsenal', tla: 'ARS', crest_url: null },
      away_team: { id: 2, name: 'Chelsea', tla: 'CHE', crest_url: null },
      competition: { id: 1, name: 'Premier League', code: 'PL' },
    },
    market: '1x2',
    selection: 'home',
    selection_label: 'Arsenal',
    model_prob: 0.552,
    fair_prob: 0.468,
    edge: 0.084,
    odds: 2.15,
    bookmaker: 'pinnacle',
    grade: 'A',
    kelly_fraction: 0.4,
    stake_pct: 2.1,
    ev_per_unit: 0.187,
    overround_pct: 4.8,
    odds_fetched_at: '2026-08-01T10:00:00Z',
    risk_flags: ['unvalidated_model'],
    line: null,
    model_line: null,
    ...overrides,
  }
}

function leaguesResponse(...competitions: Competition[]): Paginated<Competition> {
  return { count: competitions.length, next: null, previous: null, results: competitions }
}

function valueBetsResponse(...results: ValueBet[]): ValueBetsResponse {
  return {
    count: results.length,
    next: null,
    previous: null,
    results,
    disclaimer: 'unvalidated — no historical backtest yet',
  }
}

const premierLeague = makeCompetition()

function mockHappyPath(response: ValueBetsResponse) {
  mockedApiClient.mockImplementation((path: string) => {
    if (path === '/leagues/') return Promise.resolve(leaguesResponse(premierLeague))
    if (path === '/value-bets/') return Promise.resolve(response)
    return Promise.reject(new Error(`unexpected apiClient call: ${path}`))
  })
}

describe('ValueBetsPage', () => {
  beforeEach(() => {
    window.localStorage.clear()
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('shows a loading state while value bets are being fetched', () => {
    mockedApiClient.mockReturnValue(new Promise(() => {}))

    renderValueBetsPage()

    expect(screen.getByText(/cargando/i)).toBeInTheDocument()
  })

  it('shows an error state when the request fails', async () => {
    mockedApiClient.mockRejectedValue(new Error('network error'))

    renderValueBetsPage()

    expect(await screen.findByText(/no se pudieron cargar/i)).toBeInTheDocument()
  })

  it('shows an odds-coverage empty state, not a generic "no bets found" message', async () => {
    mockHappyPath(valueBetsResponse())

    renderValueBetsPage()

    expect(await screen.findByText(/cobertura de cuotas/i)).toBeInTheDocument()
  })

  it('always surfaces the unvalidated disclaimer prominently', async () => {
    mockHappyPath(valueBetsResponse(makeValueBet()))

    renderValueBetsPage()

    expect(await screen.findByRole('status')).toHaveTextContent(/unvalidated/i)
  })

  it('renders a card per value-bet row', async () => {
    mockHappyPath(valueBetsResponse(makeValueBet(), makeValueBet({ selection: 'away', selection_label: 'Chelsea' })))

    renderValueBetsPage()

    expect(await screen.findAllByText(/Chelsea/)).not.toHaveLength(0)
  })

  it('refetches with the new min_edge when the filter changes', async () => {
    const user = userEvent.setup()
    mockHappyPath(valueBetsResponse(makeValueBet()))

    renderValueBetsPage()

    await screen.findAllByText(/Arsenal/)

    const input = screen.getByRole('spinbutton', { name: /edge mínimo/i })
    await user.clear(input)
    await user.type(input, '5')

    await waitFor(() => {
      const call = mockedApiClient.mock.calls.find(
        ([path, params]) => path === '/value-bets/' && params?.min_edge === 0.05,
      )
      expect(call).toBeTruthy()
    })
  })
})
