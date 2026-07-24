import { describe, expect, it } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useParams } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { vi } from 'vitest'
import { apiClient } from '../../api/client'
import { TablaPage } from './TablaPage'
import type { Competition, Paginated, StandingRow } from '../../api/types'
import type { MatchListItem } from '../home/types'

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

function renderTablaPage(initialPath = '/tabla/1') {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[initialPath]}>
        <Routes>
          <Route path="/tabla/:leagueId" element={<TablaPage />} />
          <Route path="/equipo/:teamId" element={<RouteEcho />} />
          <Route path="/partido/:matchId" element={<RouteEcho />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

function makeLeague(overrides: Partial<Competition> = {}): Paginated<Competition> {
  return {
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
        ...overrides,
      },
    ],
  }
}

const leaguesResponse = makeLeague()

function makeRow(position: number, name: string, teamId: number): StandingRow {
  return {
    position,
    team_id: teamId,
    team: { name, short_name: name, tla: name.slice(0, 3).toUpperCase(), crest_url: null },
    played: 20,
    won: 10,
    drawn: 5,
    lost: 5,
    goals_for: 30,
    goals_against: 20,
    goal_difference: 10,
    points: 35,
    team_stats: null,
  }
}

const standingsResponse: StandingRow[] = [
  makeRow(1, 'Liverpool', 1),
  makeRow(2, 'Arsenal', 2),
  makeRow(3, 'Manchester City', 3),
  makeRow(4, 'Chelsea', 4),
  makeRow(5, 'Newcastle United', 5),
]

function makeMatch(id: number, matchday: number | null): MatchListItem {
  return {
    id,
    competition_id: 1,
    season: 2025,
    matchday,
    home_team: { id: 10, name: 'Everton', tla: 'EVE', crest_url: null },
    away_team: { id: 20, name: 'Fulham', tla: 'FUL', crest_url: null },
    utc_date: '2025-08-01T15:00:00Z',
    status: 'FINISHED',
    home_score: 2,
    away_score: 1,
    result: 'H',
  }
}

const matchesResponse: Paginated<MatchListItem> = {
  count: 2,
  next: null,
  previous: null,
  results: [makeMatch(1, 1), makeMatch(2, 2)],
}

function mockHappyPath() {
  mockedApiClient.mockImplementation((path: string) => {
    if (path === '/leagues/') return Promise.resolve(leaguesResponse)
    if (path.includes('/seasons/')) return Promise.resolve([2025])
    if (path.includes('/matchdays/')) return Promise.resolve([1, 2])
    if (path.includes('/standings/')) return Promise.resolve(standingsResponse)
    if (path === '/matches/') return Promise.resolve(matchesResponse)
    return Promise.reject(new Error(`unexpected apiClient call: ${path}`))
  })
}

describe('TablaPage', () => {
  it('shows a loading state while data is being fetched', () => {
    mockedApiClient.mockReturnValue(new Promise(() => {}))

    renderTablaPage()

    expect(screen.getByText(/cargando/i)).toBeInTheDocument()
  })

  it('shows an error state when a request fails', async () => {
    mockedApiClient.mockImplementation((path: string) => {
      if (path === '/leagues/') return Promise.resolve(leaguesResponse)
      return Promise.reject(new Error('network error'))
    })

    renderTablaPage()

    expect(await screen.findByText(/no se pudo cargar la tabla/i)).toBeInTheDocument()
  })

  it('shows an explicit message when the league has no season data at all', async () => {
    mockedApiClient.mockImplementation((path: string) => {
      if (path === '/leagues/') return Promise.resolve(makeLeague({ current_season: null }))
      if (path.includes('/seasons/')) return Promise.resolve([])
      return Promise.reject(new Error('should not fetch standings/matches without a season'))
    })

    renderTablaPage()

    expect(
      await screen.findByText(/no tiene una temporada configurada/i),
    ).toBeInTheDocument()
  })

  it('falls back to the newest available season when current_season is not configured', async () => {
    mockedApiClient.mockImplementation((path: string) => {
      if (path === '/leagues/') return Promise.resolve(makeLeague({ current_season: null }))
      if (path.includes('/seasons/')) return Promise.resolve([2023, 2022])
      if (path.includes('/matchdays/')) return Promise.resolve([1, 2])
      if (path.includes('/standings/')) return Promise.resolve(standingsResponse)
      if (path === '/matches/') return Promise.resolve(matchesResponse)
      return Promise.reject(new Error(`unexpected apiClient call: ${path}`))
    })

    renderTablaPage()

    expect(await screen.findByText('Liverpool')).toBeInTheDocument()
    expect(
      mockedApiClient.mock.calls.some(
        ([path, params]) => path.includes('/standings/') && (params as { season?: number })?.season === 2023,
      ),
    ).toBe(true)
  })

  it('renders the competition name, headers, and all standing rows on the happy path', async () => {
    mockHappyPath()

    renderTablaPage()

    expect(await screen.findByRole('heading', { name: 'Premier League' })).toBeInTheDocument()
    expect(screen.getByText('PJ')).toBeInTheDocument()
    expect(screen.getByText('Equipo')).toBeInTheDocument()
    expect(screen.getByText('Pts')).toBeInTheDocument()
    expect(screen.getByText('Forma')).toBeInTheDocument()
    expect(screen.getByText('Liverpool')).toBeInTheDocument()
    expect(screen.getByText('Newcastle United')).toBeInTheDocument()
    expect(screen.getByText('Zona de Champions League')).toBeInTheDocument()
  })

  it('applies the top-4 accent border to Champions League zone rows but not below', async () => {
    mockHappyPath()

    renderTablaPage()

    const firstRow = await screen.findByRole('button', { name: /ver equipo liverpool/i })
    const fourthRow = screen.getByRole('button', { name: /ver equipo chelsea/i })
    const fifthRow = screen.getByRole('button', { name: /ver equipo newcastle united/i })

    expect(firstRow.className).toMatch(/border-l-accent/)
    expect(fourthRow.className).toMatch(/border-l-accent/)
    expect(fifthRow.className).not.toMatch(/border-l-accent/)
  })

  it('navigates to the team page when a standings row is clicked', async () => {
    mockHappyPath()
    const user = userEvent.setup()

    renderTablaPage()

    await user.click(await screen.findByRole('button', { name: /ver equipo arsenal/i }))

    expect(await screen.findByText(/teamId=2/)).toBeInTheDocument()
  })

  it('renders the fixtures list with a jornada select and navigates to the match on click', async () => {
    mockHappyPath()
    const user = userEvent.setup()

    renderTablaPage()

    const rows = await screen.findAllByRole('button', { name: /ver partido everton vs fulham/i })
    expect(rows).toHaveLength(2)

    const jornadaSelect = screen.getByRole('combobox', { name: /jornada/i })
    expect(within(jornadaSelect).getByRole('option', { name: 'Todas' })).toBeInTheDocument()
    expect(within(jornadaSelect).getByRole('option', { name: 'J1' })).toBeInTheDocument()
    expect(within(jornadaSelect).getByRole('option', { name: 'J2' })).toBeInTheDocument()

    await user.click(rows[0])

    expect(await screen.findByText(/matchId=1/)).toBeInTheDocument()
  })

  it('filters fixtures to a single jornada when it is selected', async () => {
    mockedApiClient.mockImplementation((path: string, params?: Record<string, unknown>) => {
      if (path === '/leagues/') return Promise.resolve(leaguesResponse)
      if (path.includes('/seasons/')) return Promise.resolve([2025])
      if (path.includes('/matchdays/')) return Promise.resolve([1, 2])
      if (path.includes('/standings/')) return Promise.resolve(standingsResponse)
      if (path === '/matches/') {
        if (params?.matchday === 1) {
          return Promise.resolve({ ...matchesResponse, count: 1, results: [makeMatch(1, 1)] })
        }
        return Promise.resolve(matchesResponse)
      }
      return Promise.reject(new Error(`unexpected apiClient call: ${path}`))
    })
    const user = userEvent.setup()

    renderTablaPage()

    await screen.findAllByRole('button', { name: /ver partido everton vs fulham/i })
    await user.selectOptions(screen.getByRole('combobox', { name: /jornada/i }), 'J1')

    expect(await screen.findAllByRole('button', { name: /ver partido everton vs fulham/i })).toHaveLength(1)
  })
})
