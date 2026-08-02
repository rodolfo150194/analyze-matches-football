import { describe, expect, it } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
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

function makeMatch(id: number, matchday: number | null, overrides: Partial<MatchListItem> = {}): MatchListItem {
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
    ...overrides,
  }
}

// A couple of days around "now", so the page can derive the current jornada
// from kickoff dates exactly as it does with live data.
const daysFromNow = (days: number) =>
  new Date(Date.now() + days * 24 * 60 * 60 * 1000).toISOString()

const matchesResponse: Paginated<MatchListItem> = {
  count: 2,
  next: null,
  previous: null,
  results: [
    // Jornada 1: already played two days ago.
    makeMatch(1, 1, {
      utc_date: daysFromNow(-2),
      status: 'FINISHED',
      home_score: 2,
      away_score: 1,
      result: 'H',
    }),
    // Jornada 2: still to be played in two days.
    makeMatch(2, 2, {
      utc_date: daysFromNow(2),
      status: 'SCHEDULED',
      home_score: null,
      away_score: null,
      result: null,
      home_team: { id: 30, name: 'Tottenham', tla: 'TOT', crest_url: null },
      away_team: { id: 40, name: 'West Ham', tla: 'WHU', crest_url: null },
    }),
  ],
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

    // The leader chip in the header also shows the leader's name.
    expect((await screen.findAllByText('Liverpool')).length).toBeGreaterThan(0)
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
    // The leader chip in the header also shows the leader's name.
    expect(screen.getAllByText('Liverpool').length).toBeGreaterThan(0)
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

    const select = await screen.findByRole('combobox', { name: 'Jornada' })
    expect(screen.getByRole('option', { name: 'Todas las jornadas' })).toBeInTheDocument()
    expect(screen.getByRole('option', { name: 'Jornada 1' })).toBeInTheDocument()
    expect(screen.getByRole('option', { name: 'Jornada 2' })).toBeInTheDocument()

    // Preselects the jornada that corresponds to today: the next match to be
    // played belongs to jornada 2, so only that match is listed.
    await waitFor(() => expect(select).toHaveValue('2'))
    const upcoming = await screen.findByRole('button', {
      name: /ver partido tottenham vs west ham/i,
    })
    expect(
      screen.queryByRole('button', { name: /ver partido everton vs fulham/i }),
    ).not.toBeInTheDocument()

    await user.click(upcoming)

    expect(await screen.findByText(/matchId=2/)).toBeInTheDocument()
  })

  it('filters fixtures to a single jornada via the select', async () => {
    mockHappyPath()
    const user = userEvent.setup()

    renderTablaPage()

    const select = await screen.findByRole('combobox', { name: 'Jornada' })
    await waitFor(() => expect(select).toHaveValue('2'))

    await user.selectOptions(select, '1')

    expect(
      await screen.findByRole('button', { name: /ver partido everton vs fulham/i }),
    ).toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: /ver partido tottenham vs west ham/i }),
    ).not.toBeInTheDocument()

    // "Todas las jornadas" groups the fixtures under their jornada headers.
    await user.selectOptions(select, '')
    expect(await screen.findByRole('heading', { name: 'Jornada 1' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Jornada 2' })).toBeInTheDocument()
    expect(screen.getAllByRole('button', { name: /ver partido/i })).toHaveLength(2)
  })

  it('groups competitions by country in the filter and navigates on change', async () => {
    const user = userEvent.setup()
    mockedApiClient.mockImplementation((path: string) => {
      if (path === '/leagues/') {
        return Promise.resolve({
          count: 2,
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
            {
              id: 2,
              name: 'LaLiga',
              code: 'PD',
              country: 'Spain',
              country_code: 'ES',
              country_flag: null,
              logo_url: null,
              current_season: 2025,
            },
          ],
        })
      }
      if (path.includes('/seasons/')) return Promise.resolve([2025])
      if (path.includes('/matchdays/')) return Promise.resolve([1, 2])
      if (path.includes('/standings/')) return Promise.resolve(standingsResponse)
      if (path === '/matches/') return Promise.resolve(matchesResponse)
      return Promise.reject(new Error(`unexpected apiClient call: ${path}`))
    })

    renderTablaPage()

    const select = await screen.findByRole('combobox', { name: 'Competición' })
    // Grouped by country via <optgroup>
    expect(screen.getByRole('group', { name: 'England' })).toBeInTheDocument()
    expect(screen.getByRole('group', { name: 'Spain' })).toBeInTheDocument()
    expect(screen.getByRole('option', { name: 'Premier League' })).toBeInTheDocument()
    expect(screen.getByRole('option', { name: 'LaLiga' })).toBeInTheDocument()
    expect(select).toHaveValue('1')

    await user.selectOptions(select, '2')

    // The select navigates to the selected competition's table.
    expect(await screen.findByRole('heading', { name: 'LaLiga' })).toBeInTheDocument()
    expect(screen.getByRole('combobox', { name: 'Competición' })).toHaveValue('2')
  })

  it('falls back to the last finished jornada when nothing is upcoming', async () => {
    mockedApiClient.mockImplementation((path: string) => {
      if (path === '/leagues/') return Promise.resolve(leaguesResponse)
      if (path.includes('/seasons/')) return Promise.resolve([2025])
      if (path.includes('/matchdays/')) return Promise.resolve([1, 2])
      if (path.includes('/standings/')) return Promise.resolve(standingsResponse)
      if (path === '/matches/') {
        return Promise.resolve({
          ...matchesResponse,
          results: [
            makeMatch(1, 1, {
              utc_date: daysFromNow(-3),
              status: 'FINISHED',
              home_score: 1,
              away_score: 1,
              result: 'D',
            }),
            makeMatch(2, 2, {
              utc_date: daysFromNow(-1),
              status: 'FINISHED',
              home_score: 0,
              away_score: 1,
              result: 'A',
            }),
          ],
        })
      }
      return Promise.reject(new Error(`unexpected apiClient call: ${path}`))
    })

    renderTablaPage()

    const select = await screen.findByRole('combobox', { name: 'Jornada' })
    await waitFor(() => expect(select).toHaveValue('2'))
  })
})
