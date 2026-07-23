import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useParams } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { vi } from 'vitest'
import { apiClient } from '../../api/client'
import { TablaPage } from './TablaPage'
import type { Competition, Paginated, StandingRow } from '../../api/types'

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
        </Routes>
      </MemoryRouter>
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

function mockHappyPath() {
  mockedApiClient.mockImplementation((path: string) => {
    if (path === '/leagues/') return Promise.resolve(leaguesResponse)
    if (path.includes('/standings/')) return Promise.resolve(standingsResponse)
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

  it('shows an explicit message when the league has no configured season', async () => {
    mockedApiClient.mockImplementation((path: string) => {
      if (path === '/leagues/') {
        return Promise.resolve({
          ...leaguesResponse,
          results: [{ ...leaguesResponse.results[0], current_season: null }],
        })
      }
      return Promise.reject(new Error('should not fetch standings without a season'))
    })

    renderTablaPage()

    expect(
      await screen.findByText(/no tiene una temporada configurada/i),
    ).toBeInTheDocument()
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

  it('filters rows live by team name, case-insensitive, as the user types', async () => {
    mockHappyPath()
    const user = userEvent.setup()

    renderTablaPage()

    await screen.findByText('Liverpool')
    await user.type(screen.getByPlaceholderText(/buscar equipo/i), 'ARSE')

    expect(screen.getByText('Arsenal')).toBeInTheDocument()
    expect(screen.queryByText('Liverpool')).not.toBeInTheDocument()
    expect(screen.queryByText('Chelsea')).not.toBeInTheDocument()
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

  it('navigates to the team page when a row is clicked', async () => {
    mockHappyPath()
    const user = userEvent.setup()

    renderTablaPage()

    await user.click(await screen.findByRole('button', { name: /ver equipo arsenal/i }))

    expect(await screen.findByText(/teamId=2/)).toBeInTheDocument()
  })
})
