import { describe, expect, it } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useParams } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { vi } from 'vitest'
import { ApiError } from '../../api/client'
import { apiClient } from '../../api/client'
import { EquipoPage } from './EquipoPage'
import type { SeasonPlayerStats, SquadPlayer, TeamFixtureRow, TeamProfile, TeamStats } from './types'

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

function makePlayer(overrides: Partial<SquadPlayer> = {}): SquadPlayer {
  return {
    id: 10,
    name: 'Mohamed Salah',
    short_name: 'Salah',
    position: 'FW',
    photo: null,
    ...overrides,
  }
}

/** Full `TeamStats` row as the API serializes it — every field has a value
 * (the model defaults everything to 0, never null). */
function makeTeamStats(overrides: Partial<TeamStats> = {}): TeamStats {
  return {
    season: 2025,
    matches_played: 30,
    wins: 18,
    draws: 7,
    losses: 5,
    goals_for: 55,
    goals_against: 28,
    home_matches: 15,
    home_wins: 10,
    home_draws: 3,
    home_losses: 2,
    home_goals_for: 32,
    home_goals_against: 12,
    away_matches: 15,
    away_wins: 8,
    away_draws: 4,
    away_losses: 3,
    away_goals_for: 23,
    away_goals_against: 16,
    form_points: 2.1,
    form_goals_for: 8,
    form_goals_against: 3.5,
    avg_goals_for: 1.83,
    avg_goals_against: 0.93,
    clean_sheets: 10,
    failed_to_score: 3,
    btts_count: 15,
    over_25_count: 16,
    avg_xg_for: 1.85,
    avg_xg_against: 0.92,
    xg_overperformance: 0.12,
    total_xg_for: 55.5,
    total_xg_against: 27.6,
    points: 61,
    goal_difference: 27,
    ...overrides,
  }
}

function makeTeam(overrides: Partial<TeamProfile> = {}): TeamProfile {
  return {
    id: 7,
    name: 'Liverpool',
    short_name: 'Liverpool',
    tla: 'LIV',
    crest_url: null,
    team_stats: makeTeamStats(),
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
    recent_fixtures: [],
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
    player: makePlayer(),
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
    // xG values appear on the stat card and again in the season panel
    expect(screen.getAllByText('1.85').length).toBeGreaterThan(0)
    expect(screen.getAllByText('0.92').length).toBeGreaterThan(0)
    // 2 stat cards (Goles + Asistencias, no player-stats rows) + 4 venue fields (venue: null)
    expect(screen.getAllByText('N/D')).toHaveLength(6)
  })

  it('shows N/D for all 4 stat cards when team_stats is null (no current_season configured)', async () => {
    mockHappyPath(makeTeam({ team_stats: null }))

    renderEquipoPage()

    await screen.findByRole('heading', { name: 'Liverpool' })
    // 4 stat cards + 4 venue fields (venue: null)
    expect(screen.getAllByText('N/D')).toHaveLength(8)
  })

  it('shows real season goals/assists on the stat cards when player-stats resolve', async () => {
    mockHappyPath(makeTeam(), [makeStatsRow(), makeStatsRow({ id: 2, player: makePlayer({ id: 11, name: 'Darwin Núñez', short_name: 'Núñez', position: 'FW' }), goals: 12, assists: 5 })])

    renderEquipoPage()

    await screen.findByRole('heading', { name: 'Liverpool' })
    const goalsCard = screen.getByText('Goles en temporada').closest('.rounded-card')
    const assistsCard = screen.getByText('Asistencias').closest('.rounded-card')
    expect(goalsCard).not.toBeNull()
    expect(assistsCard).not.toBeNull()
    expect(within(goalsCard as HTMLElement).getByText('30')).toBeInTheDocument() // 18 + 12 goals
    expect(within(assistsCard as HTMLElement).getByText('14')).toBeInTheDocument() // 9 + 5 assists
    // no N/D on the stat strip now — only the 4 venue fields
    expect(screen.getAllByText('N/D')).toHaveLength(4)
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

  it('renders 5 form squares mapped from the form string with a record line', async () => {
    mockHappyPath(makeTeam({ form: 'WWDLW' }))

    renderEquipoPage()

    expect(await screen.findAllByText('V')).toHaveLength(3)
    expect(screen.getAllByText('D')).toHaveLength(1)
    expect(screen.getAllByText('E')).toHaveLength(1)
    expect(screen.getByText('3V · 1E · 1D')).toBeInTheDocument()
  })

  it('renders one xG trend bar per entry, oldest to newest, with a legend', async () => {
    mockHappyPath(makeTeam())

    renderEquipoPage()

    await screen.findByRole('heading', { name: 'Liverpool' })
    // Scope to the chart card: the season panel and the unified fixtures panel
    // also render DD/MM-like values (e.g. "15/30" BTTS, "26/07" upcoming date),
    // so a column-wide query would pick those up too.
    const chartCard = screen.getByText('A favor').closest('.rounded-card')
    expect(chartCard).not.toBeNull()
    // oldest match (01/01) renders before the newest (15/01)
    const labels = within(chartCard as HTMLElement).getAllByText(/^\d{2}\/\d{2}$/)
    expect(labels.map((el) => el.textContent)).toEqual(['01/01', '08/01', '15/01'])
    expect(screen.getByText('A favor')).toBeInTheDocument()
    expect(screen.getByText('En contra')).toBeInTheDocument()
  })

  it('renders fewer than 6 xG trend bars without padding', async () => {
    mockHappyPath(
      makeTeam({
        xg_trend: [{ match_id: 1, utc_date: '2026-01-01T00:00:00Z', xg_for: 1.0, xg_against: 0.5 }],
      }),
    )

    renderEquipoPage()

    const chartCard = (await screen.findByText('A favor')).closest('.rounded-card')
    expect(chartCard).not.toBeNull()
    expect(within(chartCard as HTMLElement).getAllByText(/^\d{2}\/\d{2}$/)).toHaveLength(1)
  })

  it('renders upcoming fixtures and navigates to the match page on click', async () => {
    mockHappyPath(makeTeam())
    const user = userEvent.setup()

    renderEquipoPage()

    const fixtureLink = await screen.findByRole('link', { name: /chelsea/i })
    await user.click(fixtureLink)

    expect(await screen.findByText(/matchId=101/)).toBeInTheDocument()
  })

  it('shows a single empty state when the team has no matches at all', async () => {
    mockHappyPath(makeTeam({ recent_fixtures: [], upcoming_fixtures: [] }))

    renderEquipoPage()

    expect(await screen.findByText(/no hay partidos registrados todavía/i)).toBeInTheDocument()
  })

  it('renders last and next match cards and navigates to the match on click', async () => {
    mockHappyPath(
      makeTeam({
        recent_fixtures: [
          {
            id: 201,
            competition_id: 1,
            season: 2025,
            matchday: 20,
            home_team: { id: 7, name: 'Liverpool', tla: 'LIV', crest_url: null },
            away_team: { id: 8, name: 'Arsenal', tla: 'ARS', crest_url: null },
            utc_date: '2026-07-19T18:30:00Z',
            status: 'FINISHED',
            home_score: 2,
            away_score: 1,
            result: 'H',
            team_result: 'W',
            is_home: true,
          },
          {
            id: 202,
            competition_id: 1,
            season: 2025,
            matchday: 19,
            home_team: { id: 9, name: 'Everton', tla: 'EVE', crest_url: null },
            away_team: { id: 7, name: 'Liverpool', tla: 'LIV', crest_url: null },
            utc_date: '2026-07-12T15:00:00Z',
            status: 'FINISHED',
            home_score: 0,
            away_score: 2,
            result: 'A',
            team_result: 'L',
            is_home: false,
          },
        ],
      }),
    )
    const user = userEvent.setup()

    renderEquipoPage()

    // Section caption counts both lists separately
    expect(await screen.findByRole('heading', { name: 'Partidos' })).toBeInTheDocument()
    expect(screen.getByText('2 finalizados · 1 próximos')).toBeInTheDocument()
    // Último partido card: the most recent finished match (Arsenal, home win 2-1)
    expect(screen.getByRole('heading', { name: /último partido/i })).toBeInTheDocument()
    expect(screen.getByText('Arsenal')).toBeInTheDocument()
    expect(screen.getByText('2-1')).toBeInTheDocument()
    expect(screen.getByText('finalizado')).toBeInTheDocument()
    expect(screen.getAllByTitle('Victoria').length).toBeGreaterThan(0)
    expect(screen.getAllByTitle('Derrota').length).toBeGreaterThan(0)
    // Próximo partido card: the upcoming Chelsea match, no score yet
    expect(screen.getByRole('heading', { name: /próximo partido/i })).toBeInTheDocument()
    expect(screen.getByTitle('Próximo')).toBeInTheDocument()
    expect(screen.getByText('Chelsea')).toBeInTheDocument()
    expect(screen.getByText('programado')).toBeInTheDocument()

    await user.click(screen.getByRole('link', { name: 'Ver partido vs Arsenal' }))
    expect(await screen.findByText(/matchId=201/)).toBeInTheDocument()
  })

  it('opens a modal with all finished matches from "Ver más" and closes on Escape', async () => {
    // Annotated so TS keeps team_result as the 'W' literal (not widened to string)
    const recent: TeamFixtureRow[] = Array.from({ length: 10 }, (_, index) => ({
      id: 300 + index,
      competition_id: 1,
      season: 2025,
      matchday: index + 1,
      home_team: { id: 7, name: 'Liverpool', tla: 'LIV', crest_url: null },
      away_team: { id: 50 + index, name: `Rival ${index}`, tla: `R${index}`, crest_url: null },
      utc_date: `2026-01-${String(30 - index).padStart(2, '0')}T15:00:00Z`,
      status: 'FINISHED',
      home_score: 2,
      away_score: 1,
      result: 'H',
      team_result: 'W',
      is_home: true,
    }))
    mockHappyPath(makeTeam({ upcoming_fixtures: [], recent_fixtures: recent }))
    const user = userEvent.setup()

    renderEquipoPage()

    await screen.findByRole('heading', { name: /último partido/i })
    await user.click(screen.getByRole('button', { name: /ver más/i }))

    const dialog = await screen.findByRole('dialog', { name: 'Partidos finalizados' })
    expect(within(dialog).getAllByRole('link', { name: /^ver partido vs rival \d+$/i })).toHaveLength(10)

    await user.keyboard('{Escape}')
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('opens a modal with upcoming matches from "Ver más" and closes via the X button', async () => {
    mockHappyPath(
      makeTeam({
        recent_fixtures: [],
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
          {
            id: 102,
            competition_id: 1,
            season: 2025,
            matchday: 22,
            home_team: { id: 8, name: 'Arsenal', tla: 'ARS', crest_url: null },
            away_team: { id: 7, name: 'Liverpool', tla: 'LIV', crest_url: null },
            utc_date: '2026-08-02T15:00:00Z',
            status: 'SCHEDULED',
            home_score: null,
            away_score: null,
            result: null,
          },
        ],
      }),
    )
    const user = userEvent.setup()

    renderEquipoPage()

    await screen.findByRole('heading', { name: /próximo partido/i })
    await user.click(screen.getByRole('button', { name: /ver más/i }))

    const dialog = await screen.findByRole('dialog', { name: 'Próximos partidos' })
    expect(within(dialog).getAllByRole('link', { name: /^ver partido vs /i })).toHaveLength(2)

    await user.click(within(dialog).getByRole('button', { name: 'Cerrar' }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('renders the neutral unknown chip for a finished match without a result (never "P")', async () => {
    mockHappyPath(
      makeTeam({
        upcoming_fixtures: [],
        recent_fixtures: [
          {
            id: 205,
            competition_id: 1,
            season: 2025,
            matchday: 18,
            home_team: { id: 7, name: 'Liverpool', tla: 'LIV', crest_url: null },
            away_team: { id: 12, name: 'Wolves', tla: 'WOL', crest_url: null },
            utc_date: '2026-07-05T15:00:00Z',
            status: 'FINISHED',
            home_score: null,
            away_score: null,
            result: null,
            team_result: null,
            is_home: true,
          },
        ],
      }),
    )

    renderEquipoPage()

    // a FINISHED match without a result shows the neutral "?" chip, not "P"
    expect(await screen.findByTitle('Resultado desconocido')).toBeInTheDocument()
    expect(screen.queryByTitle('Próximo')).not.toBeInTheDocument()
  })

  it('renders the season performance panel with the full stat breakdown', async () => {
    mockHappyPath(makeTeam())

    renderEquipoPage()

    expect(await screen.findByRole('heading', { name: 'Temporada 2025' })).toBeInTheDocument()
    expect(screen.getByText('18V / 7E / 5D')).toBeInTheDocument()
    expect(screen.getByText('61')).toBeInTheDocument() // puntos
    expect(screen.getByText('27')).toBeInTheDocument() // diferencia de gol
    expect(screen.getByText('15/30')).toBeInTheDocument() // ambos marcan
    expect(screen.getByText('Local: 10V-3E-2D')).toBeInTheDocument()
    expect(screen.getByText('Visitante: 8V-4E-3D')).toBeInTheDocument()
    expect(screen.getByText('stats de equipo')).toBeInTheDocument()
  })

  it('hides the season performance panel when team_stats is null', async () => {
    mockHappyPath(makeTeam({ team_stats: null }))

    renderEquipoPage()

    await screen.findByRole('heading', { name: 'Liverpool' })
    expect(screen.queryByText('stats de equipo')).not.toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: /Temporada/ })).not.toBeInTheDocument()
  })

  it('groups the squad by position and filters it via the pills', async () => {
    mockHappyPath(
      makeTeam({
        squad: [
          makePlayer({ id: 1, name: 'Alisson Becker', short_name: 'Alisson', position: 'GK' }),
          makePlayer({ id: 2, name: 'Virgil van Dijk', short_name: 'Van Dijk', position: 'DF' }),
          makePlayer({ id: 3, name: 'Andrew Robertson', short_name: 'Robertson', position: 'DF' }),
          makePlayer({ id: 10 }),
        ],
      }),
    )
    const user = userEvent.setup()

    renderEquipoPage()

    expect(await screen.findByRole('heading', { name: /Arqueros/ })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: /Defensores/ })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: /Delanteros/ })).toBeInTheDocument()
    // no Mediocampistas in the sample squad
    expect(screen.queryByRole('heading', { name: /Mediocampistas/ })).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /delanteros · 1/i }))

    expect(screen.queryByRole('heading', { name: /Arqueros/ })).not.toBeInTheDocument()
    expect(screen.getByRole('heading', { name: /Delanteros/ })).toBeInTheDocument()
    expect(screen.getByText('Salah')).toBeInTheDocument()
  })

  it('shows each player season goals on the squad card when player-stats resolve', async () => {
    mockHappyPath(
      makeTeam({ squad: [makePlayer()] }),
      [makeStatsRow({ player: makePlayer(), goals: 18, assists: 9 })],
    )

    renderEquipoPage()

    // squad card renders the player's season goals with an accessible label
    expect(await screen.findByLabelText('18 goles en temporada')).toBeInTheDocument()
  })

  it('renders SeasonStatsTable under Plantilla with a season label when rows are present', async () => {
    mockHappyPath(makeTeam(), [makeStatsRow()])

    renderEquipoPage()

    await screen.findByRole('heading', { name: 'Liverpool' })
    // "Temporada 2025" appears twice: season panel + stats table
    expect((await screen.findAllByText('Temporada 2025')).length).toBeGreaterThan(0)
    expect(screen.getByText('1 jugadores')).toBeInTheDocument()
    expect(screen.getByText('Salah')).toBeInTheDocument()
  })

  it('renders unchanged, no error, when player-stats returns an empty array', async () => {
    mockHappyPath(makeTeam(), [])

    renderEquipoPage()

    await screen.findByRole('heading', { name: 'Liverpool' })
    // SeasonStatsTable is silently absent — no <table> renders (the plantilla
    // empty-state text contains "jugadores", so /jugadores/ is not a reliable marker)
    expect(screen.queryByRole('table')).not.toBeInTheDocument()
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
    // SeasonStatsTable is silently absent — no <table> renders (the plantilla
    // empty-state text contains "jugadores", so /jugadores/ is not a reliable marker)
    expect(screen.queryByRole('table')).not.toBeInTheDocument()
    expect(errorSpy).not.toHaveBeenCalled()
    errorSpy.mockRestore()
  })

  it('renders the coach block when coach data is present', async () => {
    mockHappyPath(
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
    mockHappyPath(makeTeam({ coach: null }))

    renderEquipoPage()

    await screen.findByRole('heading', { name: 'Liverpool' })
    expect(screen.getByText('Entrenador')).toBeInTheDocument()
    expect(screen.getByText('Sin datos de entrenador')).toBeInTheDocument()
  })
})
