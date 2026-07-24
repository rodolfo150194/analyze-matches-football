import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useParams, useLocation } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { SelectedLeagueProvider } from '../app/selected-league-context'
import { apiClient } from '../api/client'
import { AppHeader } from './AppHeader'
import type { Competition, Paginated } from '../api/types'

vi.mock('../api/client', () => ({
  apiClient: vi.fn(),
}))

const mockedApiClient = vi.mocked(apiClient)

const leaguesResponse: Paginated<Competition> = {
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
}

function LocationEcho() {
  const location = useLocation()
  return <div>Location: {location.pathname}</div>
}

function TablaEcho() {
  const params = useParams()
  return <div>Tabla for leagueId={params.leagueId}</div>
}

function renderHeader() {
  mockedApiClient.mockResolvedValue(leaguesResponse)
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={queryClient}>
      <SelectedLeagueProvider>
        <MemoryRouter initialEntries={['/']}>
          <AppHeader />
          <Routes>
            <Route path="/" element={<LocationEcho />} />
            <Route path="/calendario" element={<LocationEcho />} />
            <Route path="/tabla/:leagueId" element={<TablaEcho />} />
          </Routes>
        </MemoryRouter>
      </SelectedLeagueProvider>
    </QueryClientProvider>,
  )
}

describe('AppHeader', () => {
  it('renders the OnsideStats wordmark', () => {
    renderHeader()

    expect(screen.getByRole('heading', { name: /OnsideStats/i })).toBeInTheDocument()
  })

  it('defaults the competition dropdown to the first league when none is selected', async () => {
    renderHeader()

    expect(await screen.findByRole('button', { name: /Premier League/ })).toBeInTheDocument()
  })

  it('toggles the league menu open and closed, and selecting a league updates the label', async () => {
    const user = userEvent.setup()
    renderHeader()

    const trigger = await screen.findByRole('button', { name: /Premier League/ })
    await user.click(trigger)

    const laLigaOption = await screen.findByRole('button', { name: 'LaLiga' })
    await user.click(laLigaOption)

    expect(await screen.findByRole('button', { name: /LaLiga/ })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Premier League' })).not.toBeInTheDocument()
  })

  it('navigates to /calendario when Calendario is clicked', async () => {
    const user = userEvent.setup()
    renderHeader()

    await user.click(screen.getByRole('button', { name: /calendario/i }))

    expect(await screen.findByText('Location: /calendario')).toBeInTheDocument()
  })

  it('navigates to /tabla/:effectiveLeagueId when Ver tabla is clicked', async () => {
    const user = userEvent.setup()
    renderHeader()

    await screen.findByRole('button', { name: /Premier League/ })
    await user.click(screen.getByRole('button', { name: /ver tabla/i }))

    expect(await screen.findByText('Tabla for leagueId=1')).toBeInTheDocument()
  })

  it('renders the team search box', async () => {
    renderHeader()

    expect(screen.getByRole('combobox')).toBeInTheDocument()
  })
})
