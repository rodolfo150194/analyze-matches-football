import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useParams } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { vi } from 'vitest'
import { ApiError } from '../../api/client'
import { apiClient } from '../../api/client'
import { EquipoPage } from './EquipoPage'
import type { TeamProfile } from './types'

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
    mockedApiClient.mockResolvedValue(makeTeam())

    renderEquipoPage()

    expect(await screen.findByRole('heading', { name: 'Liverpool' })).toBeInTheDocument()
    expect(screen.getByText('1.85')).toBeInTheDocument()
    expect(screen.getByText('0.92')).toBeInTheDocument()
    // 2 stat cards (Posesión + Ataque, no backing field) + 4 venue fields (venue: null)
    expect(screen.getAllByText('N/D')).toHaveLength(6)
  })

  it('shows N/D for all 4 stat cards when team_stats is null (no current_season configured)', async () => {
    mockedApiClient.mockResolvedValue(makeTeam({ team_stats: null }))

    renderEquipoPage()

    await screen.findByRole('heading', { name: 'Liverpool' })
    // 4 stat cards + 4 venue fields (venue: null)
    expect(screen.getAllByText('N/D')).toHaveLength(8)
  })

  it('renders venue details when venue data is present', async () => {
    mockedApiClient.mockResolvedValue(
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
    mockedApiClient.mockResolvedValue(makeTeam({ venue: null }))

    renderEquipoPage()

    await screen.findByRole('heading', { name: 'Liverpool' })
    expect(screen.getByText('Sin imagen')).toBeInTheDocument()
    expect(screen.getAllByText('N/D')).toHaveLength(6)
  })

  it('renders 5 form squares mapped from the form string', async () => {
    mockedApiClient.mockResolvedValue(makeTeam({ form: 'WWDLW' }))

    renderEquipoPage()

    expect(await screen.findAllByText('V')).toHaveLength(3)
    expect(screen.getAllByText('D')).toHaveLength(1)
    expect(screen.getAllByText('E')).toHaveLength(1)
  })

  it('renders one xG trend bar per entry, oldest to newest', async () => {
    mockedApiClient.mockResolvedValue(makeTeam())

    renderEquipoPage()

    await screen.findByRole('heading', { name: 'Liverpool' })
    // oldest match (01/01) renders before the newest (15/01)
    const labels = screen.getAllByText(/^\d{2}\/\d{2}$/)
    expect(labels.map((el) => el.textContent)).toEqual(['01/01', '08/01', '15/01'])
  })

  it('renders fewer than 6 xG trend bars without padding', async () => {
    mockedApiClient.mockResolvedValue(
      makeTeam({
        xg_trend: [{ match_id: 1, utc_date: '2026-01-01T00:00:00Z', xg_for: 1.0, xg_against: 0.5 }],
      }),
    )

    renderEquipoPage()

    expect(await screen.findAllByText(/^\d{2}\/\d{2}$/)).toHaveLength(1)
  })

  it('renders upcoming fixtures and navigates to the match page on click', async () => {
    mockedApiClient.mockResolvedValue(makeTeam())
    const user = userEvent.setup()

    renderEquipoPage()

    const fixtureLink = await screen.findByRole('link', { name: /chelsea/i })
    await user.click(fixtureLink)

    expect(await screen.findByText(/matchId=101/)).toBeInTheDocument()
  })

  it('shows an empty state when there are no upcoming fixtures', async () => {
    mockedApiClient.mockResolvedValue(makeTeam({ upcoming_fixtures: [] }))

    renderEquipoPage()

    expect(await screen.findByText(/no hay partidos programados/i)).toBeInTheDocument()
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
