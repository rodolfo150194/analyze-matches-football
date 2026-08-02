import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useNavigate, useParams } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { ApiError, apiClient } from '../../api/client'
import { PartidoPage } from './PartidoPage'
import type {
  AdvancedData,
  FixtureContext as FixtureContextData,
  MatchDetailFull,
  MatchInjuries as MatchInjuriesData,
  MatchPlayerTrends,
  MatchStats,
  MatchTendencias,
  PlayerTrend,
  TendenciasTeamBlock,
} from './types'
import type { Competition, Paginated } from '../../api/types'

function noDataStats(): MatchStats {
  const empty = { home: null, away: null }
  return {
    possession: empty,
    shots: empty,
    shots_on_target: empty,
    shots_off_target: empty,
    shots_blocked: empty,
    corners: empty,
    fouls: empty,
    offsides: empty,
    yellow_cards: empty,
    red_cards: empty,
    hit_woodwork: empty,
    free_kicks_conceded: empty,
    booking_points: empty,
    xg: empty,
  }
}

function noDataAdvancedData(): AdvancedData {
  return {
    momentum_graph: null,
    best_players: null,
    lineups: null,
    shotmap_data: null,
    events_data: null,
    lineups_data: null,
    players_data: null,
    injuries_data: null,
    odds_data: null,
  }
}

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

function renderPartidoPage(initialPath = '/partido/42') {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[initialPath]}>
        <Routes>
          <Route path="/" element={<RouteEcho />} />
          <Route path="/partido/:matchId" element={<PartidoPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

function GoToMatch({ matchId }: { matchId: number }) {
  const navigate = useNavigate()
  return (
    <button type="button" onClick={() => navigate(`/partido/${matchId}`)}>
      Go to match {matchId}
    </button>
  )
}

function renderPartidoPageWithNavigator(initialPath: string, otherMatchId: number) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[initialPath]}>
        <GoToMatch matchId={otherMatchId} />
        <Routes>
          <Route path="/" element={<RouteEcho />} />
          <Route path="/partido/:matchId" element={<PartidoPage />} />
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
      id: 5,
      name: 'LaLiga',
      code: 'PD',
      country: 'Spain',
      country_code: 'ES',
      country_flag: null,
      logo_url: null,
      current_season: 2025,
    },
  ],
}

function makeMatch(overrides: Partial<MatchDetailFull> = {}): MatchDetailFull {
  return {
    id: 42,
    competition_id: 5,
    season: 2025,
    matchday: 10,
    home_team: { id: 1, name: 'Real Madrid', tla: 'RMA', crest_url: null },
    away_team: { id: 2, name: 'Barcelona', tla: 'FCB', crest_url: null },
    utc_date: '2026-07-23T18:00:00Z',
    status: 'FINISHED',
    home_score: 2,
    away_score: 1,
    result: 'H',
    total_goals: 3,
    both_teams_scored: true,
    xg_total: 3.7,
    xg_difference: 0.9,
    incidents: [
      {
        id: 1,
        incident_type: 'goal',
        time: 12,
        time_added: null,
        is_home: true,
        team_id: 1,
        player_name: 'Vinícius Jr.',
        description: null,
        score_home: 1,
        score_away: 0,
        player_in_name: null,
        player_out_name: null,
        assist_player_name: null,
      },
      {
        id: 2,
        incident_type: 'goal',
        time: 55,
        time_added: null,
        is_home: false,
        team_id: 2,
        player_name: 'Lewandowski',
        description: null,
        score_home: 1,
        score_away: 1,
        player_in_name: null,
        player_out_name: null,
        assist_player_name: null,
      },
    ],
    odds: { home: 0.5, draw: 0.25, away: 0.25 },
    prediction: {
      prob_home: 0.55,
      prob_draw: 0.25,
      prob_away: 0.2,
      prob_over_25: 0.5,
      prob_btts: 0.5,
      model_version: 'v1',
      created_at: '2026-01-01T00:00:00Z',
    },
    stats: {
      possession: { home: 58, away: 42 },
      shots: { home: 14, away: 9 },
      shots_on_target: { home: 6, away: 3 },
      shots_off_target: { home: null, away: null },
      shots_blocked: { home: null, away: null },
      corners: { home: 6, away: 4 },
      fouls: { home: 11, away: null },
      offsides: { home: null, away: null },
      yellow_cards: { home: null, away: null },
      red_cards: { home: null, away: null },
      hit_woodwork: { home: null, away: null },
      free_kicks_conceded: { home: null, away: null },
      booking_points: { home: null, away: null },
      xg: { home: 2.3, away: 1.4 },
    },
    venue: 'Santiago Bernabéu',
    referee: 'A. Mateu Lahoz',
    attendance: 73000,
    bookmaker_odds: {
      source: 'football_data',
      pinnacle_home: 1.85,
      pinnacle_draw: 3.6,
      pinnacle_away: 4.2,
      b365_home: null,
      b365_draw: null,
      b365_away: null,
      avg_home: null,
      avg_draw: null,
      avg_away: null,
      max_home: null,
      max_draw: null,
      max_away: null,
    },
    advanced_data: {
      momentum_graph: {
        graphPoints: [
          { minute: 10, value: 5 },
          { minute: 55, value: -3 },
        ],
      },
      best_players: {
        bestHomeTeamPlayer: { player: { name: 'Vinícius Jr.', position: 'FW' }, value: 8.7 },
        bestAwayTeamPlayer: { player: { name: 'Lewandowski', position: 'FW' }, value: 7.9 },
      },
      lineups: null,
      shotmap_data: null,
      events_data: null,
      lineups_data: null,
      players_data: null,
      injuries_data: null,
      odds_data: null,
    },
    half_time: null,
    head_to_head: {
      source: 'computed', home_wins: 0, draws: 0, away_wins: 0, total: 0,
      home_goals: null, away_goals: null, recent: [],
    },
    player_stats: { home: [], away: [] },
    fixture_context: null,
    injuries: null,
    ...overrides,
  }
}

function makeTendenciasBlock(overrides: Partial<TendenciasTeamBlock> = {}): TendenciasTeamBlock {
  return {
    team_id: 1,
    rank: 4,
    matches: 10,
    wins: 6,
    draws: 2,
    losses: 2,
    goals_for: { total: 18, avg: 1.8 },
    goals_against: { total: 9, avg: 0.9 },
    clean_sheets: 3,
    failed_to_score: 2,
    yellow_cards: { total: 17, avg: 1.89, matches: 9 },
    corners: { total: 52, avg: 5.78, matches: 9 },
    shots: { total: 126, avg: 14, matches: 9 },
    shots_on_target: { total: 45, avg: 5, matches: 9 },
    fouls: { total: 99, avg: 11, matches: 9 },
    offsides: { total: 18, avg: 2, matches: 9 },
    possession: { total: 522, avg: 58, matches: 9 },
    xg: { total: 14, avg: 1.56, matches: 9 },
    standing: null,
    form: ['L', 'W', 'W', 'D', 'W'],
    goals_scored_distribution: {
      at_least_1: 8,
      over_15: 5,
      under_15: 5,
      over_25: 2,
      under_25: 8,
      over_35: 1,
      under_35: 9,
    },
    goals_conceded_distribution: {
      at_least_1: 8,
      over_15: 5,
      under_15: 5,
      over_25: 2,
      under_25: 8,
      over_35: 1,
      under_35: 9,
    },
    match_totals: { over_15: 8, under_15: 2, over_25: 5, under_25: 5, over_35: 2, under_35: 8, btts: 6 },
    stat_markets: {
      match_totals: { corners: null, shots: null, shots_on_target: null, cards: null },
      team: { corners: null, shots: null, shots_on_target: null, cards: null },
    },
    first_half: { goals_scored_distribution: null, goals_conceded_distribution: null, match_totals: null },
    handicap: null,
    ...overrides,
  }
}

function tendenciasResponse(): MatchTendencias {
  return {
    last: 10,
    venue: 'all',
    home: makeTendenciasBlock({ team_id: 1 }),
    away: makeTendenciasBlock({ team_id: 2 }),
  }
}

function makePlayerTrend(overrides: Partial<PlayerTrend> = {}): PlayerTrend {
  const market = { rate: 0.5, avg: 1, line: 1, appearances: 8 }
  return {
    player_id: 1,
    name: 'Bellingham',
    position: 'MF',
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

function playerTrendsResponse(): MatchPlayerTrends {
  return {
    last: 10,
    home: [makePlayerTrend()],
    away: [makePlayerTrend({ player_id: 2, name: 'Lewandowski' })],
  }
}

function mockHappyPath(match: MatchDetailFull) {
  mockedApiClient.mockImplementation((path: string) => {
    if (path === '/leagues/') return Promise.resolve(leaguesResponse)
    if (path === '/matches/42/') return Promise.resolve(match)
    if (path === '/matches/42/tendencias/') return Promise.resolve(tendenciasResponse())
    if (path === '/matches/42/player-trends/') return Promise.resolve(playerTrendsResponse())
    return Promise.reject(new Error(`unexpected apiClient call: ${path}`))
  })
}

describe('PartidoPage', () => {
  it('shows a loading state while the match is being fetched', () => {
    mockedApiClient.mockReturnValue(new Promise(() => {}))

    renderPartidoPage()

    expect(screen.getByText(/cargando partido/i)).toBeInTheDocument()
  })

  it('shows a not-found state for a 404 response', async () => {
    mockedApiClient.mockRejectedValue(new ApiError(404, 'Not Found'))

    renderPartidoPage()

    expect(await screen.findByText(/partido no encontrado/i)).toBeInTheDocument()
  })

  it('shows a generic error state for a non-404 failure', async () => {
    mockedApiClient.mockRejectedValue(new ApiError(500, 'Server Error'))

    renderPartidoPage()

    expect(await screen.findByText(/no se pudo cargar el partido/i)).toBeInTheDocument()
  })

  it('navigates home when the back link is clicked', async () => {
    mockHappyPath(makeMatch())
    const user = userEvent.setup()

    renderPartidoPage()

    await user.click(await screen.findByText(/volver/i))

    expect(await screen.findByText(/^Route params:\s*$/)).toBeInTheDocument()
  })

  it('renders the score for a played match, team names, and competition name', async () => {
    mockHappyPath(makeMatch())

    renderPartidoPage()

    // "Real Madrid"/"Barcelona" also appear as team labels in the Mejores
    // jugadores section (BestPlayers) for this fixture, so assert presence
    // rather than uniqueness.
    expect((await screen.findAllByText('Real Madrid')).length).toBeGreaterThanOrEqual(1)
    expect(screen.getAllByText('Barcelona').length).toBeGreaterThanOrEqual(1)
    expect(screen.getByText('2 – 1')).toBeInTheDocument()
    expect(screen.getByText('LaLiga')).toBeInTheDocument()
  })

  it('renders "vs" instead of a score for a match that has not been played yet', async () => {
    mockHappyPath(
      makeMatch({
        status: 'SCHEDULED',
        home_score: null,
        away_score: null,
        result: null,
        total_goals: null,
        both_teams_scored: null,
        xg_total: null,
        xg_difference: null,
        incidents: [],
        stats: noDataStats(),
        venue: null,
        referee: null,
        attendance: null,
        bookmaker_odds: null,
        advanced_data: noDataAdvancedData(),
      }),
    )

    renderPartidoPage()

    expect(await screen.findByText('vs')).toBeInTheDocument()
  })

  it('shows the "Estadísticas" panel with real per-side stats and N/D only where data is missing', async () => {
    mockHappyPath(makeMatch({ status: 'FINISHED' }))

    renderPartidoPage()

    expect(await screen.findByText('Estadísticas')).toBeInTheDocument()
    expect(screen.queryByText('Prepartido')).not.toBeInTheDocument()
    // stats.xg home=2.3, away=1.4 (real values, no longer derived from xg_total/xg_difference)
    expect(screen.getByText('2.30')).toBeInTheDocument()
    expect(screen.getByText('1.40')).toBeInTheDocument()
    // possession 58/42, shots 14/9, shots_on_target 6/3, corners 6/4 are all real —
    // only `fouls` (home: 11, away: null) is incomplete, so that single row renders N/D.
    expect(screen.getByText('58.00')).toBeInTheDocument()
    expect(screen.getByText('42.00')).toBeInTheDocument()
    expect(screen.getAllByText('N/D')).toHaveLength(2) // fouls row x 2 sides
  })

  it('shows the "Estadísticas" panel for an in-play match too', async () => {
    mockHappyPath(makeMatch({ status: 'IN_PLAY' }))

    renderPartidoPage()

    expect(await screen.findByText('Estadísticas')).toBeInTheDocument()
  })

  it('defaults to the Tendencias tab (no "Resumen"/"Prepartido") when the match has not been played', async () => {
    mockHappyPath(
      makeMatch({
        status: 'SCHEDULED',
        home_score: null,
        away_score: null,
        xg_total: null,
        xg_difference: null,
        incidents: [],
        stats: noDataStats(),
        venue: null,
        referee: null,
        attendance: null,
        bookmaker_odds: null,
        advanced_data: noDataAdvancedData(),
      }),
    )

    renderPartidoPage()

    expect(await screen.findByRole('tab', { name: /tendencias/i, selected: true })).toBeInTheDocument()
    expect(screen.queryByRole('tab', { name: /^resumen$/i })).not.toBeInTheDocument()
    expect(screen.queryByText('Prepartido')).not.toBeInTheDocument()
    expect(screen.queryByText('Estadísticas')).not.toBeInTheDocument()
  })

  it('renders the "Tendencias jugadores" tab with ranked players for both sides', async () => {
    mockHappyPath(makeMatch())
    const user = userEvent.setup()

    renderPartidoPage()

    await user.click(await screen.findByRole('tab', { name: /tendencias jugadores/i }))
    expect(await screen.findByText('Bellingham')).toBeInTheDocument()
    expect(screen.getByText('Lewandowski')).toBeInTheDocument()
  })

  it('renders the incident timeline ordered by minute', async () => {
    mockHappyPath(makeMatch())

    renderPartidoPage()

    const minutes = await screen.findAllByText(/^\d+'$/)
    expect(minutes.map((el) => el.textContent)).toEqual(["12'", "55'"])
  })

  it('renders odds cards with the model probability when both odds and prediction exist', async () => {
    mockHappyPath(makeMatch())
    const user = userEvent.setup()

    renderPartidoPage()

    await user.click(await screen.findByRole('tab', { name: /predicciones/i }))
    await screen.findByText('Cuotas & valor del modelo')
    // odds.home fair prob 50%, model prob_home 55% — "50.0%" appears twice:
    // once in the static odds card, once in the calculator's own implied
    // probability (its default input is derived from this same real odds).
    expect(screen.getAllByText('50.0%')).toHaveLength(2)
    expect(screen.getAllByText(/modelo 55\.0%/i)).toHaveLength(2)
    // bookmaker_odds.pinnacle_home 1.85 is the best available price (source: football_data)
    expect(screen.getByText('Cuota 1.85')).toBeInTheDocument()
  })

  it('shows N/D odds cards when odds is null', async () => {
    mockHappyPath(makeMatch({ odds: null, bookmaker_odds: null }))
    const user = userEvent.setup()

    renderPartidoPage()

    await user.click(await screen.findByRole('tab', { name: /predicciones/i }))
    await screen.findByText('Cuotas & valor del modelo')
    expect(screen.getAllByText('N/D').length).toBeGreaterThanOrEqual(3)
    expect(screen.queryByText(/^Cuota /)).not.toBeInTheDocument()
  })

  it('renders the prediction calculator panel', async () => {
    mockHappyPath(makeMatch())
    const user = userEvent.setup()

    renderPartidoPage()

    await user.click(await screen.findByRole('tab', { name: /predicciones/i }))
    expect(await screen.findByText('Calculadora de predicción')).toBeInTheDocument()
  })

  it('shows the "Valor" badge naming the best-value team when an outcome has positive edge', async () => {
    // odds.home fair prob 0.5, prediction.prob_home 0.55 -> edgeHome = +5 pts (best)
    mockHappyPath(makeMatch())
    const user = userEvent.setup()

    renderPartidoPage()

    await user.click(await screen.findByRole('tab', { name: /predicciones/i }))
    expect(await screen.findByText('Valor: Real Madrid')).toBeInTheDocument()
  })

  it('shows "Sin valor claro" when no outcome has a positive edge', async () => {
    mockHappyPath(
      makeMatch({
        odds: { home: 0.55, draw: 0.25, away: 0.2 },
        prediction: {
          prob_home: 0.55,
          prob_draw: 0.25,
          prob_away: 0.2,
          prob_over_25: 0.5,
          prob_btts: 0.5,
          model_version: 'v1',
          created_at: '2026-01-01T00:00:00Z',
        },
      }),
    )
    const user = userEvent.setup()

    renderPartidoPage()

    await user.click(await screen.findByRole('tab', { name: /predicciones/i }))
    expect(await screen.findByText('Sin valor claro')).toBeInTheDocument()
  })

  it('hides the value badge entirely when there is no model prediction', async () => {
    mockHappyPath(makeMatch({ prediction: null }))
    const user = userEvent.setup()

    renderPartidoPage()

    await user.click(await screen.findByRole('tab', { name: /predicciones/i }))
    await screen.findByText('Cuotas & valor del modelo')
    expect(screen.queryByText(/^Valor:/)).not.toBeInTheDocument()
    expect(screen.queryByText('Sin valor claro')).not.toBeInTheDocument()
  })

  it('hides the value badge entirely when there is no market odds', async () => {
    mockHappyPath(makeMatch({ odds: null }))
    const user = userEvent.setup()

    renderPartidoPage()

    await user.click(await screen.findByRole('tab', { name: /predicciones/i }))
    await screen.findByText('Cuotas & valor del modelo')
    expect(screen.queryByText(/^Valor:/)).not.toBeInTheDocument()
    expect(screen.queryByText('Sin valor claro')).not.toBeInTheDocument()
  })

  it('shows an empty-state message when a played match has no recorded incidents', async () => {
    mockHappyPath(makeMatch({ status: 'FINISHED', incidents: [] }))

    renderPartidoPage()

    expect(await screen.findByText('No hay eventos registrados.')).toBeInTheDocument()
  })

  it('shows the venue/referee line when at least one is present', async () => {
    mockHappyPath(makeMatch())

    renderPartidoPage()

    expect(await screen.findByText('Santiago Bernabéu · A. Mateu Lahoz')).toBeInTheDocument()
  })

  it('hides the venue/referee line when both are null', async () => {
    mockHappyPath(makeMatch({ venue: null, referee: null }))

    renderPartidoPage()

    await screen.findByText('Estadísticas')
    expect(screen.queryByText(/Santiago Bernabéu|Mateu Lahoz/)).not.toBeInTheDocument()
  })

  it('renders BestPlayers and MomentumChart sections when advanced_data has data', async () => {
    mockHappyPath(makeMatch())

    renderPartidoPage()

    expect(await screen.findByText('Mejores jugadores')).toBeInTheDocument()
    expect(screen.getByText('Momentum')).toBeInTheDocument()
  })

  it('hides BestPlayers and MomentumChart sections when best_players/momentum_graph are null', async () => {
    mockHappyPath(
      makeMatch({
        advanced_data: { ...makeMatch().advanced_data, best_players: null, momentum_graph: null },
      }),
    )

    renderPartidoPage()

    await screen.findByText('Estadísticas')
    expect(screen.queryByText('Mejores jugadores')).not.toBeInTheDocument()
    expect(screen.queryByText('Momentum')).not.toBeInTheDocument()
  })

  it('renders the ShotMap section when advanced_data.shotmap_data is present', async () => {
    mockHappyPath(
      makeMatch({
        advanced_data: {
          ...makeMatch().advanced_data,
          shotmap_data: {
            shotmap: [
              {
                id: 1,
                player: { name: 'Vinícius Jr.' },
                isHome: true,
                shotType: 'goal',
                playerCoordinates: { x: 10, y: 20 },
                time: 45,
              },
            ],
          },
        },
      }),
    )

    renderPartidoPage()

    expect(await screen.findByText('Mapa de tiros')).toBeInTheDocument()
  })

  it('renders nothing extra when advanced_data.shotmap_data is null, without console error', async () => {
    const errorSpy = vi.spyOn(console, 'error').mockImplementation(() => {})
    mockHappyPath(makeMatch({ advanced_data: { ...makeMatch().advanced_data, shotmap_data: null } }))

    renderPartidoPage()

    await screen.findByText('Estadísticas')
    expect(screen.queryByText('Mapa de tiros')).not.toBeInTheDocument()
    expect(errorSpy).not.toHaveBeenCalled()
    errorSpy.mockRestore()
  })

  it('shows the "Mitades" card with 1st/2nd half scores when half_time is present', async () => {
    mockHappyPath(
      makeMatch({
        half_time: { home_score_ht: 1, away_score_ht: 0, second_half: { home: 1, away: 1 } },
      }),
    )

    renderPartidoPage()

    expect(await screen.findByText('Mitades')).toBeInTheDocument()
    expect(screen.getByText('1 – 0')).toBeInTheDocument()
  })

  it('hides the "Mitades" card when half_time is null', async () => {
    mockHappyPath(makeMatch({ half_time: null }))

    renderPartidoPage()

    await screen.findByText('Estadísticas')
    expect(screen.queryByText('Mitades')).not.toBeInTheDocument()
  })

  it('filters the Cronología timeline by half using the tabs', async () => {
    mockHappyPath(makeMatch()) // incidents at minute 12 (home goal) and 55 (away goal)
    const user = userEvent.setup()

    renderPartidoPage()

    await screen.findByText('Estadísticas')
    expect(screen.getAllByText(/^\d+'$/).map((el) => el.textContent)).toEqual(["12'", "55'"])

    await user.click(screen.getByRole('button', { name: /1er tiempo/i }))
    expect(screen.getAllByText(/^\d+'$/).map((el) => el.textContent)).toEqual(["12'"])

    await user.click(screen.getByRole('button', { name: /2do tiempo/i }))
    expect(screen.getAllByText(/^\d+'$/).map((el) => el.textContent)).toEqual(["55'"])

    await user.click(screen.getByRole('button', { name: /^todo$/i }))
    expect(screen.getAllByText(/^\d+'$/).map((el) => el.textContent)).toEqual(["12'", "55'"])
  })

  it('renders the "Historial de enfrentamientos" section when head_to_head has prior meetings', async () => {
    mockHappyPath(
      makeMatch({
        head_to_head: {
          source: 'computed',
          home_wins: 1,
          draws: 0,
          away_wins: 0,
          total: 1,
          home_goals: null,
          away_goals: null,
          recent: [
            {
              key: 'm-5',
              date: '2025-01-01T00:00:00Z',
              home_team_id: 1,
              away_team_id: 2,
              home_score: 2,
              away_score: 0,
            },
          ],
        },
      }),
    )
    const user = userEvent.setup()

    renderPartidoPage()

    await user.click(await screen.findByRole('tab', { name: /h2h/i }))
    expect(await screen.findByText('Historial de enfrentamientos')).toBeInTheDocument()
  })

  it('hides the "Historial de enfrentamientos" section when there are no prior meetings', async () => {
    mockHappyPath(
      makeMatch({
        head_to_head: {
          source: 'computed', home_wins: 0, draws: 0, away_wins: 0, total: 0,
          home_goals: null, away_goals: null, recent: [],
        },
      }),
    )

    renderPartidoPage()

    await screen.findByText('Estadísticas')
    expect(screen.queryByText('Historial de enfrentamientos')).not.toBeInTheDocument()
  })

  it('shows head_to_head even for a scheduled (pre-match) fixture', async () => {
    mockHappyPath(
      makeMatch({
        status: 'SCHEDULED',
        home_score: null,
        away_score: null,
        result: null,
        total_goals: null,
        both_teams_scored: null,
        xg_total: null,
        xg_difference: null,
        incidents: [],
        stats: noDataStats(),
        venue: null,
        referee: null,
        attendance: null,
        bookmaker_odds: null,
        advanced_data: noDataAdvancedData(),
        half_time: null,
        head_to_head: {
          source: 'computed',
          home_wins: 2,
          draws: 1,
          away_wins: 0,
          total: 3,
          home_goals: null,
          away_goals: null,
          recent: [
            {
              key: 'm-1',
              date: '2025-01-01T00:00:00Z',
              home_team_id: 1,
              away_team_id: 2,
              home_score: 1,
              away_score: 0,
            },
          ],
        },
      }),
    )
    const user = userEvent.setup()

    renderPartidoPage()

    await screen.findByRole('tab', { name: /tendencias/i, selected: true })
    await user.click(screen.getByRole('tab', { name: /h2h/i }))
    expect(await screen.findByText('Historial de enfrentamientos')).toBeInTheDocument()
  })

  it('renders the fixture context panel alongside the h2h history when fixture_context is present', async () => {
    const fixtureContext: FixtureContextData = {
      home: { rest_days_since_prev: 5, days_until_next: null, previous: null, next: null },
      away: { rest_days_since_prev: null, days_until_next: 6, previous: null, next: null },
    }
    mockHappyPath(makeMatch({ status: 'SCHEDULED', fixture_context: fixtureContext }))
    const user = userEvent.setup()

    renderPartidoPage()

    await user.click(await screen.findByRole('tab', { name: /h2h/i }))
    expect(await screen.findByText('Contexto de calendario')).toBeInTheDocument()
    expect(screen.getByText('Descanso: 5 días')).toBeInTheDocument()
    expect(screen.getByText('Próximo partido en 6 días')).toBeInTheDocument()
  })

  it('hides the fixture context panel when fixture_context is null (non-SCHEDULED match)', async () => {
    mockHappyPath(makeMatch({ fixture_context: null }))
    const user = userEvent.setup()

    renderPartidoPage()

    await user.click(await screen.findByRole('tab', { name: /h2h/i }))
    await screen.findByRole('tab', { name: /h2h/i, selected: true })
    expect(screen.queryByText('Contexto de calendario')).not.toBeInTheDocument()
  })

  it('renders the injuries panel above the h2h history, even when head_to_head.total is 0', async () => {
    const injuries: MatchInjuriesData = {
      synced_at: '2026-07-29T00:00:00Z',
      home: [{ player_id: 10, player_name: 'Courtois', injury_type: 'Missing Fixture', reason: null }],
      away: [],
    }
    mockHappyPath(
      makeMatch({
        status: 'SCHEDULED',
        injuries,
        head_to_head: {
          source: 'computed', home_wins: 0, draws: 0, away_wins: 0, total: 0,
          home_goals: null, away_goals: null, recent: [],
        },
      }),
    )
    const user = userEvent.setup()

    renderPartidoPage()

    await user.click(await screen.findByRole('tab', { name: /h2h/i }))
    expect(await screen.findByText('Bajas y dudas')).toBeInTheDocument()
    expect(screen.getByText('Courtois')).toBeInTheDocument()
    expect(screen.queryByText('Historial de enfrentamientos')).not.toBeInTheDocument()
  })

  it('hides the injuries panel when injuries is null (non-SCHEDULED match)', async () => {
    mockHappyPath(makeMatch({ injuries: null }))
    const user = userEvent.setup()

    renderPartidoPage()

    await user.click(await screen.findByRole('tab', { name: /h2h/i }))
    await screen.findByRole('tab', { name: /h2h/i, selected: true })
    expect(screen.queryByText('Bajas y dudas')).not.toBeInTheDocument()
  })

  it('shows the player stats table when player_stats is non-empty, for a finished match', async () => {
    mockHappyPath(
      makeMatch({
        player_stats: {
          home: [
            {
              player_id: 1,
              name: 'Bellingham',
              position: 'MF',
              started: true,
              substitute: false,
              minutes_played: 90,
              rating: 8.7,
              goals: 1,
              assists: 1,
              xg: 0.8,
              xa: 0.4,
              shots: 4,
              key_passes: 3,
              tackles: 1,
              shirt_number: 5,
              yellow_card: false,
              red_card: false,
              shots_on_target: 2,
              passes_attempted: 40,
              interceptions: 1,
              blocked_shots: 0,
              duels_won: 3,
              duels_lost: 2,
              dribbles_successful: 1,
              dribbles_attempted: 2,
              was_fouled: 1,
              fouls_committed: 1,
              offsides: 0,
            },
          ],
          away: [],
        },
      }),
    )
    const user = userEvent.setup()

    renderPartidoPage()

    await user.click(await screen.findByRole('tab', { name: /^jugadores$/i }))
    expect(await screen.findByText('Estadísticas de jugadores')).toBeInTheDocument()
    expect(screen.getByText('Bellingham')).toBeInTheDocument()
  })

  it('hides the player stats table when player_stats is empty', async () => {
    mockHappyPath(makeMatch({ player_stats: { home: [], away: [] } }))
    const user = userEvent.setup()

    renderPartidoPage()

    await user.click(await screen.findByRole('tab', { name: /^jugadores$/i }))
    expect(screen.queryByText('Estadísticas de jugadores')).not.toBeInTheDocument()
  })

  it('shows an Alineaciones tab with confirmed lineups for a scheduled match', async () => {
    mockHappyPath(
      makeMatch({
        status: 'SCHEDULED',
        advanced_data: {
          ...noDataAdvancedData(),
          lineups: {
            home: [{ player_api_id: 1, player_name: 'Courtois', shirt_number: 1, position: 'G', started: true }],
            away: [],
          },
        },
      }),
    )
    const user = userEvent.setup()

    renderPartidoPage()

    await user.click(await screen.findByRole('tab', { name: /alineaciones/i }))
    expect(await screen.findByText('Courtois')).toBeInTheDocument()
  })

  it('does not show an Alineaciones tab when advanced_data.lineups is null', async () => {
    mockHappyPath(makeMatch({ advanced_data: noDataAdvancedData() }))

    renderPartidoPage()

    await screen.findByRole('tab', { name: /resumen/i, selected: true })
    expect(screen.queryByRole('tab', { name: /alineaciones/i })).not.toBeInTheDocument()
  })

  it('resets the prediction calculator inputs when navigating to a different match', async () => {
    const otherMatch = makeMatch({
      id: 99,
      odds: { home: 0.4, draw: 0.3, away: 0.3 },
    })
    mockedApiClient.mockImplementation((path: string) => {
      if (path === '/leagues/') return Promise.resolve(leaguesResponse)
      if (path === '/matches/42/') return Promise.resolve(makeMatch())
      if (path === '/matches/99/') return Promise.resolve(otherMatch)
      return Promise.reject(new Error(`unexpected apiClient call: ${path}`))
    })
    const user = userEvent.setup()

    renderPartidoPageWithNavigator('/partido/42', 99)

    await user.click(await screen.findByRole('tab', { name: /predicciones/i }))
    const homeInput = await screen.findByRole('spinbutton', { name: /1 · real madrid/i })
    expect(homeInput).toHaveValue(2) // match 42: 1/0.5 = 2.00

    await user.clear(homeInput)
    await user.type(homeInput, '9.99')
    expect(homeInput).toHaveValue(9.99)

    await user.click(screen.getByRole('button', { name: /go to match 99/i }))

    const homeInputAfterNav = await screen.findByRole('spinbutton', { name: /1 · real madrid/i })
    expect(homeInputAfterNav).toHaveValue(2.5) // match 99: 1/0.4 = 2.50, not the typed 9.99
  })
})
