import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useParams } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { SelectedLeagueProvider } from '../../app/selected-league-context'
import { apiClient } from '../../api/client'
import { HomePage } from './HomePage'
import type { Competition, Paginated } from '../../api/types'
import type { MatchDetail, MatchListItem, StandingRow } from './types'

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
      <SelectedLeagueProvider>
        <MemoryRouter initialEntries={['/']}>
          <Routes>
            <Route path="/" element={<HomePage />} />
            <Route path="/partido/:matchId" element={<RouteEcho />} />
            <Route path="/equipo/:teamId" element={<RouteEcho />} />
            <Route path="/tabla/:leagueId" element={<RouteEcho />} />
          </Routes>
        </MemoryRouter>
      </SelectedLeagueProvider>
    </QueryClientProvider>,
  )
}

const leaguesResponse: Paginated<Competition> = {
  count: 1,
  next: null,
  previous: null,
  results: [
    {
      id: 1,
      name: 'Premier League',
      code: 'PL',
      country: 'England',
      country_code: 'GB',
      country_flag: null,
      logo_url: null,
      current_season: 2025,
    },
  ],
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

const finishedMatch: MatchListItem = {
  id: 11,
  competition_id: 1,
  season: 2025,
  matchday: 20,
  home_team: { id: 3, name: 'Arsenal', tla: 'ARS', crest_url: null },
  away_team: { id: 4, name: 'Chelsea', tla: 'CHE', crest_url: null },
  utc_date: '2026-07-22T15:00:00Z',
  status: 'FINISHED',
  home_score: 1,
  away_score: 1,
  result: 'D',
}

const inPlayResponse: Paginated<MatchListItem> = {
  count: 1,
  next: null,
  previous: null,
  results: [inPlayMatch],
}

const finishedResponse: Paginated<MatchListItem> = {
  count: 1,
  next: null,
  previous: null,
  results: [finishedMatch],
}

const matchDetailResponse: MatchDetail = {
  ...inPlayMatch,
  total_goals: 3,
  both_teams_scored: true,
  xg_total: 3.7,
  xg_difference: 0.9,
}

const standingsResponse: StandingRow[] = [
  {
    position: 1,
    team_id: 1,
    team: { name: 'Real Madrid', short_name: 'Real Madrid', tla: 'RMA', crest_url: null },
    played: 20,
    won: 15,
    drawn: 3,
    lost: 2,
    goals_for: 40,
    goals_against: 15,
    goal_difference: 25,
    points: 48,
    team_stats: null,
  },
  {
    position: 2,
    team_id: 3,
    team: { name: 'Arsenal', short_name: 'Arsenal', tla: 'ARS', crest_url: null },
    played: 20,
    won: 14,
    drawn: 4,
    lost: 2,
    goals_for: 38,
    goals_against: 18,
    goal_difference: 20,
    points: 46,
    team_stats: null,
  },
]

function mockHappyPath() {
  mockedApiClient.mockImplementation((path: string, params?: Record<string, unknown>) => {
    if (path === '/leagues/') return Promise.resolve(leaguesResponse)
    if (path.includes('/standings/')) return Promise.resolve(standingsResponse)
    if (path === '/matches/' && params?.status === 'IN_PLAY') return Promise.resolve(inPlayResponse)
    if (path === '/matches/' && params?.status === 'FINISHED') return Promise.resolve(finishedResponse)
    if (path.startsWith('/matches/')) return Promise.resolve(matchDetailResponse)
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

  it('renders the featured match, live matches strip, and top standings on the happy path', async () => {
    mockHappyPath()

    renderHomePage()

    expect(await screen.findByText('Partido destacado')).toBeInTheDocument()
    expect(screen.getByText('EN VIVO')).toBeInTheDocument()
    expect(screen.getByText('Real Madrid')).toBeInTheDocument()
    expect(screen.getByText('Barcelona')).toBeInTheDocument()
    expect(screen.getByText('2 – 1')).toBeInTheDocument()

    expect(screen.getByText('Arsenal')).toBeInTheDocument()
    expect(screen.getByText('Chelsea')).toBeInTheDocument()

    expect(screen.getByRole('heading', { name: 'Premier League' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /ver todo/i })).toHaveAttribute('href', '/tabla/1')

    // xg_total: 3.7, xg_difference: 0.9 -> home=(3.7+0.9)/2=2.3, away=(3.7-0.9)/2=1.4
    expect(await screen.findByText('2.3 – 1.4')).toBeInTheDocument()
  })

  it('shows a loading message for standings while the query is in flight', async () => {
    mockedApiClient.mockImplementation((path: string, params?: Record<string, unknown>) => {
      if (path === '/leagues/') return Promise.resolve(leaguesResponse)
      if (path.includes('/standings/')) return new Promise(() => {})
      if (path === '/matches/' && params?.status === 'IN_PLAY') return Promise.resolve(inPlayResponse)
      if (path === '/matches/' && params?.status === 'FINISHED') return Promise.resolve(finishedResponse)
      if (path.startsWith('/matches/')) return Promise.resolve(matchDetailResponse)
      return Promise.reject(new Error(`unexpected apiClient call: ${path}`))
    })

    renderHomePage()

    expect(await screen.findByText(/cargando tabla/i)).toBeInTheDocument()
  })

  it('shows an error message when the standings request fails', async () => {
    mockedApiClient.mockImplementation((path: string, params?: Record<string, unknown>) => {
      if (path === '/leagues/') return Promise.resolve(leaguesResponse)
      if (path.includes('/standings/')) return Promise.reject(new Error('standings error'))
      if (path === '/matches/' && params?.status === 'IN_PLAY') return Promise.resolve(inPlayResponse)
      if (path === '/matches/' && params?.status === 'FINISHED') return Promise.resolve(finishedResponse)
      if (path.startsWith('/matches/')) return Promise.resolve(matchDetailResponse)
      return Promise.reject(new Error(`unexpected apiClient call: ${path}`))
    })

    renderHomePage()

    expect(await screen.findByText(/no se pudo cargar la tabla/i)).toBeInTheDocument()
  })

  it('shows an explicit message instead of a blank panel when standings has no rows yet', async () => {
    mockedApiClient.mockImplementation((path: string, params?: Record<string, unknown>) => {
      if (path === '/leagues/') return Promise.resolve(leaguesResponse)
      if (path.includes('/standings/')) return Promise.resolve([])
      if (path === '/matches/' && params?.status === 'IN_PLAY') return Promise.resolve(inPlayResponse)
      if (path === '/matches/' && params?.status === 'FINISHED') return Promise.resolve(finishedResponse)
      if (path.startsWith('/matches/')) return Promise.resolve(matchDetailResponse)
      return Promise.reject(new Error(`unexpected apiClient call: ${path}`))
    })

    renderHomePage()

    expect(await screen.findByText(/todavía no hay tabla de posiciones/i)).toBeInTheDocument()
  })

  it('navigates to the match detail when the featured match hero is clicked', async () => {
    mockHappyPath()
    const user = userEvent.setup()

    renderHomePage()

    await screen.findByText('Partido destacado')
    await user.click(screen.getByRole('button', { name: /ver partido real madrid vs barcelona/i }))

    expect(await screen.findByText(/matchId=10/)).toBeInTheDocument()
  })

  it('navigates to the match detail when a live match row is clicked', async () => {
    mockHappyPath()
    const user = userEvent.setup()

    renderHomePage()

    await screen.findByText('Arsenal')
    await user.click(screen.getByRole('button', { name: /ver partido arsenal vs chelsea/i }))

    expect(await screen.findByText(/matchId=11/)).toBeInTheDocument()
  })

  it('navigates to the team page when a standings row is clicked', async () => {
    mockHappyPath()
    const user = userEvent.setup()

    renderHomePage()

    await user.click(await screen.findByRole('button', { name: /ver equipo arsenal/i }))

    expect(await screen.findByText(/teamId=3/)).toBeInTheDocument()
  })

  it('shows an explicit message instead of a silent blank when the league has no configured season', async () => {
    // Discovered against the real dev DB: every Competition currently has
    // current_season = null, which disables the standings query entirely
    // (no loading/error/data) — this must never render as nothing at all.
    mockedApiClient.mockImplementation((path: string, params?: Record<string, unknown>) => {
      if (path === '/leagues/') {
        return Promise.resolve({
          ...leaguesResponse,
          results: [{ ...leaguesResponse.results[0], current_season: null }],
        })
      }
      if (path === '/matches/' && params?.status === 'IN_PLAY') return Promise.resolve(inPlayResponse)
      if (path === '/matches/' && params?.status === 'FINISHED') return Promise.resolve(finishedResponse)
      if (path.startsWith('/matches/')) return Promise.resolve(matchDetailResponse)
      return Promise.reject(new Error(`unexpected apiClient call: ${path}`))
    })

    renderHomePage()

    expect(
      await screen.findByText(/no tiene una temporada configurada/i),
    ).toBeInTheDocument()
  })
})
