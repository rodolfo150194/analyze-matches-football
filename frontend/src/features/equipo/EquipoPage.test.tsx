import { describe, expect, it } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useParams } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { vi } from 'vitest'
import { ApiError } from '../../api/client'
import { apiClient } from '../../api/client'
import { EquipoPage } from './EquipoPage'
import type { StandingRow } from '../../api/types'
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
    total_corners_for: 195,
    total_corners_against: 110,
    avg_corners_for: 6.5,
    avg_corners_against: 3.7,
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
    competition: null,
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
    if (path === `/teams/${team.id}/season-stats/`)
      return Promise.resolve(team.team_stats ? [team.team_stats] : [])
    if (team.competition && path === `/leagues/${team.competition.id}/standings/`)
      return Promise.resolve([])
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

  it('shows N/D for all stat cards when team_stats is null (no current_season configured)', async () => {
    mockHappyPath(makeTeam({ team_stats: null }))

    renderEquipoPage()

    await screen.findByRole('heading', { name: 'Liverpool' })
    // 8 team-stats cards + 2 plantel cards + 4 venue fields (venue: null)
    expect(screen.getAllByText('N/D')).toHaveLength(14)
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

  it('renders corner averages on the stat cards and in the season panel', async () => {
    mockHappyPath(makeTeam())

    renderEquipoPage()

    await screen.findByRole('heading', { name: 'Liverpool' })
    // stat card label + season panel Promedios row
    expect(screen.getAllByText('Córners a favor').length).toBeGreaterThan(0)
    expect(screen.getAllByText('Córners en contra').length).toBeGreaterThan(0)
    // avg value appears on the card and in the panel
    expect(screen.getAllByText('6.5').length).toBeGreaterThan(0)
    expect(screen.getAllByText('3.7').length).toBeGreaterThan(0)
    // total row only lives in the Mercados panel
    expect(screen.getByText('195-110')).toBeInTheDocument()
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
    expect(screen.getAllByText('61').length).toBeGreaterThan(0) // puntos (card + panel)
    expect(screen.getAllByText('27').length).toBeGreaterThan(0) // diferencia de gol
    expect(screen.getByText('15/30')).toBeInTheDocument() // ambos marcan
    expect(screen.getByText('Local: 10V-3E-2D')).toBeInTheDocument()
    expect(screen.getByText('Visitante: 8V-4E-3D')).toBeInTheDocument()
    expect(screen.getByText('stats de equipo')).toBeInTheDocument()
  })

  it('switches the season stats card when a different season is selected', async () => {
    const stats2024 = makeTeamStats({
      season: 2024,
      wins: 10,
      draws: 5,
      losses: 5,
      goals_for: 30,
      goals_against: 25,
      avg_xg_for: 1.2,
      avg_xg_against: 1.1,
      total_corners_for: 150,
      total_corners_against: 90,
      avg_corners_for: 5.0,
      avg_corners_against: 3.0,
    })
    // Profile exposes the newest season (2025); season-stats lists both.
    mockedApiClient.mockImplementation((path: string) => {
      if (path === '/teams/7/') return Promise.resolve(makeTeam())
      if (path === '/teams/7/player-stats/') return Promise.resolve([])
      if (path === '/teams/7/season-stats/') return Promise.resolve([makeTeamStats(), stats2024])
      return Promise.reject(new Error(`Unexpected path: ${path}`))
    })
    const user = userEvent.setup()

    renderEquipoPage()

    // default = the profile's team_stats season (2025)
    expect(await screen.findByRole('heading', { name: 'Temporada 2025' })).toBeInTheDocument()
    expect(screen.getByText('18V / 7E / 5D')).toBeInTheDocument()

    await user.selectOptions(screen.getByRole('combobox', { name: /filtrar por temporada/i }), '2024')

    expect(await screen.findByRole('heading', { name: 'Temporada 2024' })).toBeInTheDocument()
    expect(screen.getByText('10V / 5E / 5D')).toBeInTheDocument()
    expect(screen.getByText('150-90')).toBeInTheDocument() // corners total 2024
  })

  it('filters the season stats card by Local and Visitante', async () => {
    mockHappyPath(makeTeam())
    const user = userEvent.setup()

    renderEquipoPage()

    // default = General: season-wide blocks render
    expect(await screen.findByRole('heading', { name: 'Temporada 2025' })).toBeInTheDocument()
    expect(screen.getByText('18V / 7E / 5D')).toBeInTheDocument()
    expect(screen.getByText('Ambos marcan')).toBeInTheDocument()
    expect(screen.getByText('15/30')).toBeInTheDocument()

    // Local: venue-specific balance replaces season-wide record; xG/corners
    // blocks (season-only fields) are hidden, never fabricated
    await user.click(screen.getByRole('button', { name: 'Local' }))
    expect(screen.getByText('10V / 3E / 2D')).toBeInTheDocument()
    expect(screen.getByText('32-12')).toBeInTheDocument() // goles local
    expect(screen.queryByText('18V / 7E / 5D')).not.toBeInTheDocument()
    expect(screen.queryByText('Ambos marcan')).not.toBeInTheDocument()
    // "Puntos de forma" lives only in the Promedios block (the top stat cards
    // keep "xG a favor" visible, so that label can't prove the block is gone)
    expect(screen.queryByText('Puntos de forma')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Visitante' })).toHaveAttribute('aria-pressed', 'false')
    expect(screen.getByRole('button', { name: 'Local' })).toHaveAttribute('aria-pressed', 'true')

    // Visitante: away-specific values
    await user.click(screen.getByRole('button', { name: 'Visitante' }))
    expect(screen.getByText('8V / 4E / 3D')).toBeInTheDocument()
    expect(screen.getByText('23-16')).toBeInTheDocument() // goles visita
    expect(screen.queryByText('10V / 3E / 2D')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Visitante' })).toHaveAttribute('aria-pressed', 'true')

    // back to General restores the season-wide blocks
    await user.click(screen.getByRole('button', { name: 'General' }))
    expect(screen.getByText('18V / 7E / 5D')).toBeInTheDocument()
    expect(screen.getByText('Ambos marcan')).toBeInTheDocument()
  })

  it('hides the season performance panel when team_stats is null', async () => {
    mockHappyPath(makeTeam({ team_stats: null }))

    renderEquipoPage()

    await screen.findByRole('heading', { name: 'Liverpool' })
    expect(screen.queryByText('stats de equipo')).not.toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: /Temporada/ })).not.toBeInTheDocument()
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
      if (path === '/teams/7/season-stats/') return Promise.resolve([])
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

  it('renders the league standings and highlights the team row', async () => {
    const standings: StandingRow[] = [
      {
        position: 1,
        team_id: 9,
        team: { name: 'Arsenal', short_name: 'ARS', tla: 'ARS', crest_url: null },
        played: 30, won: 20, drawn: 5, lost: 5,
        goals_for: 60, goals_against: 25, goal_difference: 35, points: 65,
        team_stats: null,
      },
      {
        position: 2,
        team_id: 7,
        team: { name: 'Liverpool', short_name: 'LIV', tla: 'LIV', crest_url: null },
        played: 30, won: 18, drawn: 7, lost: 5,
        goals_for: 55, goals_against: 28, goal_difference: 27, points: 61,
        team_stats: null,
      },
    ]
    mockedApiClient.mockImplementation((path: string) => {
      if (path === '/teams/7/') {
        return Promise.resolve(
          makeTeam({ competition: { id: 1, name: 'Premier League', code: 'PL' } }),
        )
      }
      if (path === '/teams/7/player-stats/') return Promise.resolve([])
      if (path === '/teams/7/season-stats/')
        return Promise.resolve([makeTeamStats()])
      if (path === '/leagues/1/standings/') return Promise.resolve(standings)
      return Promise.reject(new Error(`Unexpected path: ${path}`))
    })

    renderEquipoPage()

    expect(
      await screen.findByRole('heading', { name: 'Clasificación · Premier League' }),
    ).toBeInTheDocument()
    // The team's own row is marked (aria-current + accent styling + chip)
    const teamRow = screen.getByRole('button', { name: 'Ver equipo Liverpool' })
    expect(teamRow).toHaveAttribute('aria-current', 'true')
    expect(teamRow.className).toMatch(/bg-accent/)
    expect(within(teamRow).getByText('Este equipo')).toBeInTheDocument()
    // Other rows are not highlighted
    const otherRow = screen.getByRole('button', { name: 'Ver equipo Arsenal' })
    expect(otherRow).not.toHaveAttribute('aria-current')
    // Link to the full table
    expect(screen.getByRole('link', { name: /ver tabla completa/i })).toHaveAttribute(
      'href',
      '/tabla/1',
    )
  })

  it('hides the standings block when the profile has no competition', async () => {
    mockHappyPath(makeTeam())

    renderEquipoPage()

    await screen.findByRole('heading', { name: 'Liverpool' })
    expect(screen.queryByText(/Clasificación/)).not.toBeInTheDocument()
    expect(screen.queryByRole('link', { name: /ver tabla completa/i })).not.toBeInTheDocument()
  })
})
