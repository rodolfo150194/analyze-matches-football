import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useParams } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { vi } from 'vitest'
import { ApiError } from '../../api/client'
import { apiClient } from '../../api/client'
import { EquipoPage } from './EquipoPage'
import type { SeasonPlayerStats, TeamProfile } from './types'

vi.mock('../../api/client', async () => {
  const actual = await vi.importActual<typeof import('../../api/client')>('../../api/client')
  return { ...actual, apiClient: vi.fn() }
})

const mockedApiClient = vi.mocked(apiClient)

function RouteEcho() {
  const params = useParams()
  return (
    <div>
      Route params: {Object.entries(params).map(([key, value]) => `${key}=${value}`).join(',')}
    </div>
  )
}

function renderEquipoPage(initialPath = '/equipo/7') {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[initialPath]}>
        <Routes>
          <Route path="/equipo/:teamId" element={<EquipoPage />} />
          <Route path="/partido/:matchId" element={<RouteEcho />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

function makeTeam(overrides: Partial<TeamProfile> = {}): TeamProfile {
  return {
    id: 7,
    name: 'Liverpool',
    short_name: 'Liverpool',
    tla: 'LIV',
    crest_url: null,
    team_stats: { avg_xg_for: 1.85, avg_xg_against: 0.92 },
    form: 'WWDLW',
    xg_trend: [
      { match_id: 3, utc_date: '2026-01-15T00:00:00Z', xg_for: 2.1, xg_against: 0.8 },
      { match_id: 2, utc_date: '2026-01-08T00:00:00Z', xg_for: 1.4, xg_against: 1.1 },
      { match_id: 1, utc_date: '2026-01-01T00:00:00Z', xg_for: 0.9, xg_against: 0.6 },
    ],
    upcoming_fixtures: [
      {
        id: 101,
        competition_id: 1,
        season: 2025,
        matchday: 21,
        home_team: { id: 7, name: 'Liverpool', tla: 'LIV', crest_url: null },
        away_team: { id: 9, name: 'Chelsea', tla: 'CHE', crest_url: null },
        utc_date: '2026-07-26T18:30:00Z',
        status: 'SCHEDULED',
        home_score: null,
        away_score: null,
        result: null,
      },
    ],
    squad: [],
    venue: null,
    coach: null,
    ...overrides,
  }
}

function makeStatsRow(overrides: Partial<SeasonPlayerStats> = {}): SeasonPlayerStats {
  return {
    id: 1,
    season: 2025,
    player: { id: 10, name: 'Mohamed Salah', short_name: 'Salah', position: 'FW', photo: null },
    matches_played: 28,
    minutes_played: 2400,
    starts: 27,
    goals: 18,
    assists: 9,
    penalties_scored: 3,
    penalties_attempted: 3,
    shots_total: 90,
    shots_on_target: 45,
    shot_accuracy_pct: 50.0,
    passes_attempted: 800,
    key_passes: 40,
    pass_completion_pct: 82.5,
    tackles: 12,
    interceptions: 8,
    blocks: 3,
    dribbles_attempted: 60,
    dribbles_completed: 30,
    dribble_success_pct: 50.0,
    fouls_committed: 10,
    fouls_drawn: 20,
    yellow_cards: 2,
    red_cards: 0,
    saves: null,
    goals_conceded: null,
    pens_saved: null,
    ...overrides,
  }
}

// Path-keyed mock (precedent: PartidoPage.test.tsx:338) — required now that
// EquipoPage issues 2 calls (team profile + player-stats); a single
// `mockResolvedValue` would silently misroute the second call.
function mockHappyPath(team: TeamProfile, statsRows: SeasonPlayerStats[] = []) {
  mockedApiClient.mockImplementation((path: string) => {
    if (path === `/teams/${team.id}/`) return Promise.resolve(team)
    if (path === `/teams/${team.id}/player-stats/`) return Promise.resolve(statsRows)
    return Promise.reject(new Error(`Unexpected path: ${path}`))
  })
}

describe('EquipoPage', () => {
  it('shows a loading state while the team profile is being fetched', () => {
    mockedApiClient.mockReturnValue(new Promise(() => {}))

    renderEquipoPage()

    expect(screen.getByText(/cargando/i)).toBeInTheDocument()
  })

  it('shows a not-found state for a 404 response', async () => {
    mockedApiClient.mockRejectedValue(new ApiError(404, 'Not Found'))

    renderEquipoPage()

    expect(await screen.findByText(/equipo no encontrado/i)).toBeInTheDocument()
  })

  it('shows a generic error state for a non-404 failure', async () => {
    mockedApiClient.mockRejectedValue(new ApiError(500, 'Server Error'))

    renderEquipoPage()

    expect(await screen.findByText(/no se pudo cargar el equipo/i)).toBeInTheDocument()
  })

  it('renders the team name and the 4 stat cards with real values', async () => {
    mockHappyPath(makeTeam())

    renderEquipoPage()

    expect(await screen.findByRole('heading', { name: 'Liverpool' })).toBeInTheDocument()
    expect(screen.getByText('1.85')).toBeInTheDocument()
    expect(screen.getByText('0.92')).toBeInTheDocument()
    // 2 stat cards (Posesión + Ataque, no backing field) + 4 venue fields (venue: null)
    expect(screen.getAllByText('N/D')).toHaveLength(6)
  })

  it('shows N/D for all 4 stat cards when team_stats is null (no current_season configured)', async () => {
    mockHappyPath(makeTeam({ team_stats: null }))

    renderEquipoPage()

    await screen.findByRole('heading', { name: 'Liverpool' })
    // 4 stat cards + 4 venue fields (venue: null)
    expect(screen.getAllByText('N/D')).toHaveLength(8)
  })

  it('renders venue details when venue data is present', async () => {
    mockHappyPath(
      makeTeam({
        venue: {
          name: 'Anfield',
          city: 'Liverpool',
          capacity: 61276,
          surface: 'Grass',
          image: 'https://example.com/anfield.jpg',
        },
      }),
    )

    renderEquipoPage()

    await screen.findByRole('heading', { name: 'Liverpool' })
    expect(screen.getByText('Anfield')).toBeInTheDocument()
    expect(screen.getByText('61.276')).toBeInTheDocument()
    expect(screen.getByText('Grass')).toBeInTheDocument()
  })

  it('shows N/D for venue fields when venue is null', async () => {
    mockHappyPath(makeTeam({ venue: null }))

    renderEquipoPage()

    await screen.findByRole('heading', { name: 'Liverpool' })
    expect(screen.getByText('Sin imagen')).toBeInTheDocument()
    expect(screen.getAllByText('N/D')).toHaveLength(6)
  })

  it('renders 5 form squares mapped from the form string', async () => {
    mockHappyPath(makeTeam({ form: 'WWDLW' }))

    renderEquipoPage()

    expect(await screen.findAllByText('V')).toHaveLength(3)
    expect(screen.getAllByText('D')).toHaveLength(1)
    expect(screen.getAllByText('E')).toHaveLength(1)
  })

  it('renders one xG trend bar per entry, oldest to newest', async () => {
    mockHappyPath(makeTeam())

    renderEquipoPage()

    await screen.findByRole('heading', { name: 'Liverpool' })
    // oldest match (01/01) renders before the newest (15/01)
    const labels = screen.getAllByText(/^\d{2}\/\d{2}$/)
    expect(labels.map((el) => el.textContent)).toEqual(['01/01', '08/01', '15/01'])
  })

  it('renders fewer than 6 xG trend bars without padding', async () => {
    mockHappyPath(
      makeTeam({
        xg_trend: [{ match_id: 1, utc_date: '2026-01-01T00:00:00Z', xg_for: 1.0, xg_against: 0.5 }],
      }),
    )

    renderEquipoPage()

    expect(await screen.findAllByText(/^\d{2}\/\d{2}$/)).toHaveLength(1)
  })

  it('renders upcoming fixtures and navigates to the match page on click', async () => {
    mockHappyPath(makeTeam())
    const user = userEvent.setup()

    renderEquipoPage()

    const fixtureLink = await screen.findByRole('link', { name: /chelsea/i })
    await user.click(fixtureLink)

    expect(await screen.findByText(/matchId=101/)).toBeInTheDocument()
  })

  it('shows an empty state when there are no upcoming fixtures', async () => {
    mockHappyPath(makeTeam({ upcoming_fixtures: [] }))

    renderEquipoPage()

    expect(await screen.findByText(/no hay partidos programados/i)).toBeInTheDocument()
  })

  it('renders SeasonStatsTable under Plantilla with a season label when rows are present', async () => {
    mockHappyPath(makeTeam(), [makeStatsRow()])

    renderEquipoPage()

    await screen.findByRole('heading', { name: 'Liverpool' })
    expect(await screen.findByText('Temporada 2025')).toBeInTheDocument()
    expect(screen.getByText('Salah')).toBeInTheDocument()
  })

  it('renders unchanged, no error, when player-stats returns an empty array', async () => {
    mockHappyPath(makeTeam(), [])

    renderEquipoPage()

    await screen.findByRole('heading', { name: 'Liverpool' })
    expect(screen.queryByText(/temporada/i)).not.toBeInTheDocument()
  })

  it('renders unchanged, no console error, when the player-stats request fails', async () => {
    const errorSpy = vi.spyOn(console, 'error').mockImplementation(() => {})
    mockedApiClient.mockImplementation((path: string) => {
      if (path === '/teams/7/') return Promise.resolve(makeTeam())
      if (path === '/teams/7/player-stats/') return Promise.reject(new ApiError(500, 'Server Error'))
      return Promise.reject(new Error(`Unexpected path: ${path}`))
    })

    renderEquipoPage()

    await screen.findByRole('heading', { name: 'Liverpool' })
    expect(screen.queryByText(/temporada/i)).not.toBeInTheDocument()
    expect(errorSpy).not.toHaveBeenCalled()
    errorSpy.mockRestore()
  })

  it('renders the coach block when coach data is present', async () => {
    mockedApiClient.mockResolvedValue(
      makeTeam({
        coach: {
          name: 'Pep Guardiola',
          photo: 'https://example.com/pep.jpg',
          nationality: 'Spain',
          tenure_start_date: '2016-07-01',
        },
      }),
    )

    renderEquipoPage()

    expect(await screen.findByText('Entrenador')).toBeInTheDocument()
    expect(screen.getByText('Pep Guardiola')).toBeInTheDocument()
    expect(screen.getByText(/Spain/)).toBeInTheDocument()
  })

  it('shows a graceful empty state when coach is null', async () => {
    mockedApiClient.mockResolvedValue(makeTeam({ coach: null }))

    renderEquipoPage()

    await screen.findByRole('heading', { name: 'Liverpool' })
    expect(screen.getByText('Entrenador')).toBeInTheDocument()
    expect(screen.getByText('Sin datos de entrenador')).toBeInTheDocument()
  })
})
