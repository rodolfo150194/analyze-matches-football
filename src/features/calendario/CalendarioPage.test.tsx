import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useParams } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { apiClient } from '../../api/client'
import { CalendarioPage } from './CalendarioPage'
import type { Paginated } from '../../api/types'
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

function renderCalendarioPage() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={['/calendario']}>
        <Routes>
          <Route path="/calendario" element={<CalendarioPage />} />
          <Route path="/partido/:matchId" element={<RouteEcho />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

function makeMatch(overrides: Partial<MatchListItem>): MatchListItem {
  return {
    id: 1,
    competition_id: 1,
    season: 2026,
    matchday: 1,
    home_team: { id: 1, name: 'Real Madrid', tla: 'RMA', crest_url: null },
    away_team: { id: 2, name: 'Barcelona', tla: 'FCB', crest_url: null },
    utc_date: '2026-07-23T18:00:00Z',
    status: 'FINISHED',
    home_score: 2,
    away_score: 1,
    result: 'H',
    ...overrides,
  }
}

function emptyResponse(): Paginated<MatchListItem> {
  return { count: 0, next: null, previous: null, results: [] }
}

function responseWith(...matches: MatchListItem[]): Paginated<MatchListItem> {
  return { count: matches.length, next: null, previous: null, results: matches }
}

describe('CalendarioPage', () => {
  it('shows a loading state while matches are being fetched', () => {
    mockedApiClient.mockReturnValue(new Promise(() => {}))

    renderCalendarioPage()

    expect(screen.getByText(/cargando partidos/i)).toBeInTheDocument()
  })

  it('shows an error state when the matches request fails', async () => {
    mockedApiClient.mockRejectedValue(new Error('network error'))

    renderCalendarioPage()

    expect(await screen.findByText(/no se pudieron cargar los partidos/i)).toBeInTheDocument()
  })

  it('shows the empty-state message when there are no matches for the selected date', async () => {
    mockedApiClient.mockResolvedValue(emptyResponse())

    renderCalendarioPage()

    expect(await screen.findByText('No hay partidos programados este día.')).toBeInTheDocument()
  })

  it('fetches matches filtered by the default (today) date, formatted as YYYY-MM-DD', async () => {
    mockedApiClient.mockResolvedValue(emptyResponse())

    renderCalendarioPage()

    await screen.findByText('No hay partidos programados este día.')

    const [path, params] = mockedApiClient.mock.calls[0]
    expect(path).toBe('/matches/')
    expect(params).toMatchObject({ status: undefined })
    expect(params?.date).toMatch(/^\d{4}-\d{2}-\d{2}$/)
  })

  it('renders a flat list of matches for the selected date', async () => {
    mockedApiClient.mockResolvedValue(
      responseWith(makeMatch({ id: 10 }), makeMatch({ id: 11, home_team: { id: 3, name: 'Arsenal', tla: 'ARS', crest_url: null }, away_team: { id: 4, name: 'Chelsea', tla: 'CHE', crest_url: null } })),
    )

    renderCalendarioPage()

    expect(await screen.findByText('Real Madrid')).toBeInTheDocument()
    expect(screen.getByText('Barcelona')).toBeInTheDocument()
    expect(screen.getByText('Arsenal')).toBeInTheDocument()
    expect(screen.getByText('Chelsea')).toBeInTheDocument()
  })

  it('navigates to the match detail when a row is clicked', async () => {
    mockedApiClient.mockResolvedValue(responseWith(makeMatch({ id: 42 })))
    const user = userEvent.setup()

    renderCalendarioPage()

    await user.click(await screen.findByRole('button', { name: /ver partido real madrid vs barcelona/i }))

    expect(await screen.findByText(/matchId=42/)).toBeInTheDocument()
  })

  it('selecting a date chip refetches matches for that date and highlights the chip', async () => {
    mockedApiClient.mockResolvedValue(emptyResponse())
    const user = userEvent.setup()

    renderCalendarioPage()
    await screen.findByText('No hay partidos programados este día.')

    mockedApiClient.mockClear()
    mockedApiClient.mockResolvedValue(responseWith(makeMatch({ id: 77 })))

    // Exactly one of the 8 chips is selected (aria-pressed="true") by
    // default (today); pick any other (unselected) chip to click.
    const unselectedChips = screen.getAllByRole('button', { pressed: false })
    expect(unselectedChips).toHaveLength(7)

    await user.click(unselectedChips[0])

    expect(await screen.findByText('Real Madrid')).toBeInTheDocument()
    expect(unselectedChips[0]).toHaveAttribute('aria-pressed', 'true')
  })

  it('selecting a date via the native date input drives the same selectedDate state as the chips', async () => {
    mockedApiClient.mockResolvedValue(emptyResponse())
    const user = userEvent.setup()

    renderCalendarioPage()
    await screen.findByText('No hay partidos programados este día.')

    mockedApiClient.mockClear()
    mockedApiClient.mockResolvedValue(responseWith(makeMatch({ id: 99 })))

    const dateInput = screen.getByLabelText(/seleccionar fecha/i)
    await user.clear(dateInput)
    await user.type(dateInput, '2026-12-25')

    expect(await screen.findByText('Real Madrid')).toBeInTheDocument()
    const lastCallParams = mockedApiClient.mock.calls.at(-1)?.[1]
    expect(lastCallParams?.date).toBe('2026-12-25')
  })
})
