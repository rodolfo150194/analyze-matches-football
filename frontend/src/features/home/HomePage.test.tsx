import { describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useParams } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { apiClient } from '../../api/client'
import { HomePage } from './HomePage'
import type { Competition, Paginated } from '../../api/types'
import type { MatchListItem, MatchTrendsByMatch } from './types'

vi.mock('../../api/client', () => ({
  apiClient: vi.fn(),
}))

const mockedApiClient = vi.mocked(apiClient)

function RouteEcho() {
  const params = useParams()
  return (
    <div>
      Route params: {Object.entries(params).map(([key, value]) => `${key}=${value}`).join(',')}
    </div>
  )
}

function renderHomePage() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={['/']}>
        <Routes>
          <Route path="/" element={<HomePage />} />
          <Route path="/partido/:matchId" element={<RouteEcho />} />
          <Route path="/tabla/:leagueId" element={<RouteEcho />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

const premierLeague: Competition = {
  id: 1,
  name: 'Premier League',
  code: 'PL',
  country: 'England',
  country_code: 'GB',
  country_flag: null,
  logo_url: null,
  current_season: 2025,
}

const laLiga: Competition = {
  id: 2,
  name: 'LaLiga',
  code: 'PD',
  country: 'Spain',
  country_code: 'ES',
  country_flag: null,
  logo_url: null,
  current_season: 2025,
}

const leaguesResponse: Paginated<Competition> = {
  count: 2,
  next: null,
  previous: null,
  results: [premierLeague, laLiga],
}

const inPlayMatch: MatchListItem = {
  id: 10,
  competition_id: 1,
  season: 2025,
  matchday: 20,
  home_team: { id: 1, name: 'Real Madrid', tla: 'RMA', crest_url: null },
  away_team: { id: 2, name: 'Barcelona', tla: 'FCB', crest_url: null },
  utc_date: '2026-07-23T18:00:00Z',
  status: 'IN_PLAY',
  home_score: 2,
  away_score: 1,
  result: 'H',
}

const scheduledMatch: MatchListItem = {
  id: 11,
  competition_id: 2,
  season: 2025,
  matchday: 20,
  home_team: { id: 3, name: 'Arsenal', tla: 'ARS', crest_url: null },
  away_team: { id: 4, name: 'Chelsea', tla: 'CHE', crest_url: null },
  utc_date: '2026-07-23T20:00:00Z',
  status: 'SCHEDULED',
  home_score: null,
  away_score: null,
  result: null,
}

const matchesResponse: Paginated<MatchListItem> = {
  count: 2,
  next: null,
  previous: null,
  results: [inPlayMatch, scheduledMatch],
}

function mockHappyPath() {
  mockedApiClient.mockImplementation((path: string) => {
    if (path === '/leagues/') return Promise.resolve(leaguesResponse)
    if (path === '/matches/') return Promise.resolve(matchesResponse)
    return Promise.reject(new Error(`unexpected apiClient call: ${path}`))
  })
}

describe('HomePage', () => {
  it('shows a loading state while leagues/matches are being fetched', () => {
    mockedApiClient.mockReturnValue(new Promise(() => {}))

    renderHomePage()

    expect(screen.getByText(/cargando partidos/i)).toBeInTheDocument()
  })

  it('shows an error state when a request fails', async () => {
    mockedApiClient.mockImplementation((path: string) => {
      if (path === '/leagues/') return Promise.resolve(leaguesResponse)
      return Promise.reject(new Error('network error'))
    })

    renderHomePage()

    expect(await screen.findByText(/no se pudieron cargar/i)).toBeInTheDocument()
  })

  it('shows an explicit empty state when there are no matches today', async () => {
    mockedApiClient.mockImplementation((path: string) => {
      if (path === '/leagues/') return Promise.resolve(leaguesResponse)
      if (path === '/matches/') {
        return Promise.resolve({ count: 0, next: null, previous: null, results: [] })
      }
      return Promise.reject(new Error(`unexpected apiClient call: ${path}`))
    })

    renderHomePage()

    expect(await screen.findByText(/no hay partidos programados para hoy/i)).toBeInTheDocument()
  })

  it('groups matches by country and league on the happy path', async () => {
    mockHappyPath()

    renderHomePage()

    expect(await screen.findByText('Partidos de hoy')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'England' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Spain' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Premier League' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'LaLiga' })).toBeInTheDocument()

    expect(screen.getByText('Real Madrid')).toBeInTheDocument()
    expect(screen.getByText('Barcelona')).toBeInTheDocument()
    expect(screen.getByText('EN VIVO')).toBeInTheDocument()

    expect(screen.getByText('Arsenal')).toBeInTheDocument()
    expect(screen.getByText('Chelsea')).toBeInTheDocument()
  })

  it('links each league group to its own /tabla/:leagueId', async () => {
    mockHappyPath()

    renderHomePage()

    await screen.findByRole('heading', { name: 'Premier League' })
    const hrefs = screen.getAllByRole('link', { name: /ver tabla/i }).map((link) => link.getAttribute('href'))
    expect(hrefs).toEqual(expect.arrayContaining(['/tabla/1', '/tabla/2']))
  })

  it('navigates to the match detail when a match row is clicked', async () => {
    mockHappyPath()
    const user = userEvent.setup()

    renderHomePage()

    await screen.findByText('Real Madrid')
    await user.click(screen.getByRole('button', { name: /ver partido real madrid vs barcelona/i }))

    expect(await screen.findByText(/matchId=10/)).toBeInTheDocument()
  })

  it('skips matches whose competition is missing from the leagues list', async () => {
    mockedApiClient.mockImplementation((path: string) => {
      if (path === '/leagues/') return Promise.resolve({ ...leaguesResponse, results: [premierLeague] })
      if (path === '/matches/') return Promise.resolve(matchesResponse)
      return Promise.reject(new Error(`unexpected apiClient call: ${path}`))
    })

    renderHomePage()

    await screen.findByText('Real Madrid')
    expect(screen.queryByText('Arsenal')).not.toBeInTheDocument()
  })
})

const inactiveTrend = { home: 0, away: 0, home_active: false, away_active: false, both: false }

const trendsResponse: MatchTrendsByMatch = {
  [inPlayMatch.id]: {
    over_15: inactiveTrend,
    over_25: { home: 0.9, away: 0.8, home_active: true, away_active: true, both: true },
    btts: inactiveTrend,
    corners: inactiveTrend,
    cards: inactiveTrend,
    shots_on_target: inactiveTrend,
    win_streak: inactiveTrend,
    lose_streak: inactiveTrend,
  },
  [scheduledMatch.id]: {
    over_15: inactiveTrend,
    over_25: inactiveTrend,
    btts: inactiveTrend,
    corners: inactiveTrend,
    cards: inactiveTrend,
    shots_on_target: inactiveTrend,
    win_streak: inactiveTrend,
    lose_streak: inactiveTrend,
  },
}

function mockHappyPathWithTrends() {
  mockedApiClient.mockImplementation((path: string) => {
    if (path === '/leagues/') return Promise.resolve(leaguesResponse)
    if (path === '/matches/') return Promise.resolve(matchesResponse)
    if (path === '/matches/trends/') return Promise.resolve(trendsResponse)
    return Promise.reject(new Error(`unexpected apiClient call: ${path}`))
  })
}

describe('HomePage trend filter', () => {
  it('fetches trends even without a trend chip selected, for the strong-trend badge', async () => {
    mockHappyPathWithTrends()

    renderHomePage()

    await screen.findByText('Real Madrid')
    expect(mockedApiClient.mock.calls.some(([path]) => path === '/matches/trends/')).toBe(true)
  })

  it('selecting a trend chip fetches trends and filters out matches without it', async () => {
    mockHappyPathWithTrends()
    const user = userEvent.setup()

    renderHomePage()
    await screen.findByText('Real Madrid')

    await user.click(screen.getByRole('button', { name: '+2.5 Goles' }))

    await waitFor(() => {
      expect(screen.getByRole('button', { name: '+2.5 Goles' })).toHaveAttribute('aria-pressed', 'true')
    })
    await waitFor(() => expect(screen.queryByText('Arsenal')).not.toBeInTheDocument())
    expect(screen.getByText('Real Madrid')).toBeInTheDocument()
  })

  it('shows the amber "both teams" dot for a match where both teams clear the threshold', async () => {
    mockHappyPathWithTrends()
    const user = userEvent.setup()

    renderHomePage()
    await screen.findByText('Real Madrid')

    await user.click(screen.getByRole('button', { name: '+2.5 Goles' }))

    expect(await screen.findByTitle('Ambos equipos con tendencia')).toBeInTheDocument()
  })

  it('clicking the active chip again clears the filter', async () => {
    mockHappyPathWithTrends()
    const user = userEvent.setup()

    renderHomePage()
    await screen.findByText('Real Madrid')

    const chip = screen.getByRole('button', { name: '+2.5 Goles' })
    await user.click(chip)
    await waitFor(() => expect(screen.queryByText('Arsenal')).not.toBeInTheDocument())

    await user.click(chip)

    expect(chip).toHaveAttribute('aria-pressed', 'false')
    await waitFor(() => expect(screen.getByText('Arsenal')).toBeInTheDocument())
  })
})
