import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useNavigate, useParams } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { ApiError, apiClient } from '../../api/client'
import { PartidoPage } from './PartidoPage'
import type { MatchDetailFull } from './types'
import type { Competition, Paginated } from '../../api/types'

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
    ...overrides,
  }
}

function mockHappyPath(match: MatchDetailFull) {
  mockedApiClient.mockImplementation((path: string) => {
    if (path === '/leagues/') return Promise.resolve(leaguesResponse)
    if (path === '/matches/42/') return Promise.resolve(match)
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

    expect(await screen.findByText('Real Madrid')).toBeInTheDocument()
    expect(screen.getByText('Barcelona')).toBeInTheDocument()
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
      }),
    )

    renderPartidoPage()

    expect(await screen.findByText('vs')).toBeInTheDocument()
  })

  it('shows the "Estadísticas" panel with real xG and N/D for the rest when the match is finished', async () => {
    mockHappyPath(makeMatch({ status: 'FINISHED' }))

    renderPartidoPage()

    expect(await screen.findByText('Estadísticas')).toBeInTheDocument()
    expect(screen.queryByText('Prepartido')).not.toBeInTheDocument()
    // xg_total 3.7, xg_difference 0.9 -> home=2.3, away=1.4
    expect(screen.getByText('2.30')).toBeInTheDocument()
    expect(screen.getByText('1.40')).toBeInTheDocument()
    expect(screen.getAllByText('N/D')).toHaveLength(10) // 5 N/D rows x 2 sides
  })

  it('shows the "Estadísticas" panel for an in-play match too', async () => {
    mockHappyPath(makeMatch({ status: 'IN_PLAY' }))

    renderPartidoPage()

    expect(await screen.findByText('Estadísticas')).toBeInTheDocument()
  })

  it('shows the "Prepartido" panel (all N/D) instead when the match has not been played', async () => {
    mockHappyPath(
      makeMatch({
        status: 'SCHEDULED',
        home_score: null,
        away_score: null,
        xg_total: null,
        xg_difference: null,
        incidents: [],
      }),
    )

    renderPartidoPage()

    expect(await screen.findByText('Prepartido')).toBeInTheDocument()
    expect(screen.queryByText('Estadísticas')).not.toBeInTheDocument()
    expect(screen.getAllByText('N/D')).toHaveLength(6) // 3 rows x 2 sides
  })

  it('renders the incident timeline ordered by minute', async () => {
    mockHappyPath(makeMatch())

    renderPartidoPage()

    const minutes = await screen.findAllByText(/^\d+'$/)
    expect(minutes.map((el) => el.textContent)).toEqual(["12'", "55'"])
  })

  it('renders odds cards with the model probability when both odds and prediction exist', async () => {
    mockHappyPath(makeMatch())

    renderPartidoPage()

    await screen.findByText('Cuotas & valor del modelo')
    // odds.home fair prob 50%, model prob_home 55% — "50.0%" appears twice:
    // once in the static odds card, once in the calculator's own implied
    // probability (its default input is derived from this same real odds).
    expect(screen.getAllByText('50.0%')).toHaveLength(2)
    expect(screen.getAllByText(/modelo 55\.0%/i)).toHaveLength(2)
  })

  it('shows N/D odds cards when odds is null', async () => {
    mockHappyPath(makeMatch({ odds: null }))

    renderPartidoPage()

    await screen.findByText('Cuotas & valor del modelo')
    expect(screen.getAllByText('N/D').length).toBeGreaterThanOrEqual(3)
  })

  it('renders the prediction calculator panel', async () => {
    mockHappyPath(makeMatch())

    renderPartidoPage()

    expect(await screen.findByText('Calculadora de predicción')).toBeInTheDocument()
  })

  it('shows the "Valor" badge naming the best-value team when an outcome has positive edge', async () => {
    // odds.home fair prob 0.5, prediction.prob_home 0.55 -> edgeHome = +5 pts (best)
    mockHappyPath(makeMatch())

    renderPartidoPage()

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

    renderPartidoPage()

    expect(await screen.findByText('Sin valor claro')).toBeInTheDocument()
  })

  it('hides the value badge entirely when there is no model prediction', async () => {
    mockHappyPath(makeMatch({ prediction: null }))

    renderPartidoPage()

    await screen.findByText('Cuotas & valor del modelo')
    expect(screen.queryByText(/^Valor:/)).not.toBeInTheDocument()
    expect(screen.queryByText('Sin valor claro')).not.toBeInTheDocument()
  })

  it('hides the value badge entirely when there is no market odds', async () => {
    mockHappyPath(makeMatch({ odds: null }))

    renderPartidoPage()

    await screen.findByText('Cuotas & valor del modelo')
    expect(screen.queryByText(/^Valor:/)).not.toBeInTheDocument()
    expect(screen.queryByText('Sin valor claro')).not.toBeInTheDocument()
  })

  it('shows an empty-state message when a played match has no recorded incidents', async () => {
    mockHappyPath(makeMatch({ status: 'FINISHED', incidents: [] }))

    renderPartidoPage()

    expect(await screen.findByText('No hay eventos registrados.')).toBeInTheDocument()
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
