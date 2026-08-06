import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { apiClient } from '../api/client'
import { useLogoutMutation, useSessionQuery } from '../api/auth/queries'
import { AppHeader } from './AppHeader'
import type { Competition, Paginated } from '../api/types'

vi.mock('../api/client', () => ({
  apiClient: vi.fn(),
  apiPost: vi.fn(),
}))

vi.mock('../api/auth/queries', () => ({
  useSessionQuery: vi.fn(),
  useLogoutMutation: vi.fn(),
}))

const mockedApiClient = vi.mocked(apiClient)
const mockedUseSessionQuery = vi.mocked(useSessionQuery)
const mockedUseLogoutMutation = vi.mocked(useLogoutMutation)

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

function renderHeader(session?: ReturnType<typeof useSessionQuery>) {
  mockedApiClient.mockResolvedValue(leaguesResponse)
  mockedUseSessionQuery.mockReturnValue(
    session ?? ({ data: undefined } as ReturnType<typeof useSessionQuery>),
  )
  mockedUseLogoutMutation.mockReturnValue(
    { mutate: vi.fn(), isPending: false } as unknown as ReturnType<typeof useLogoutMutation>,
  )
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={['/']}>
        <AppHeader />
        <Routes>
          <Route path="/" element={<LocationEcho />} />
          <Route path="/value-bets" element={<LocationEcho />} />
          <Route path="/calibracion" element={<LocationEcho />} />
          <Route path="/login" element={<LocationEcho />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('AppHeader', () => {
  it('renders the OnsideStats wordmark', () => {
    renderHeader()

    expect(screen.getByRole('heading', { name: /OnsideStats/i })).toBeInTheDocument()
  })

  it('defaults the sport selector to Fútbol', () => {
    renderHeader()

    expect(screen.getByRole('button', { name: /Fútbol/ })).toBeInTheDocument()
  })

  it('shows MLB and NBA as disabled "Próximamente" options that cannot be selected', async () => {
    const user = userEvent.setup()
    renderHeader()

    await user.click(screen.getByRole('button', { name: /Fútbol/ }))

    expect(screen.getAllByText('Próximamente')).toHaveLength(2)
    expect(screen.queryByRole('button', { name: 'MLB' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'NBA' })).not.toBeInTheDocument()

    // Selecting the only available sport keeps the trigger label unchanged.
    await user.click(screen.getByRole('button', { name: 'Fútbol' }))
    expect(screen.getByRole('button', { name: /Fútbol/ })).toBeInTheDocument()
  })

  it('navigates to /value-bets when Value Bets is clicked', async () => {
    const user = userEvent.setup()
    renderHeader()

    await user.click(screen.getByRole('button', { name: /value bets/i }))

    expect(await screen.findByText('Location: /value-bets')).toBeInTheDocument()
  })

  it('navigates to /login when Login is clicked while logged out', async () => {
    const user = userEvent.setup()
    renderHeader()

    await user.click(screen.getByRole('button', { name: /login/i }))

    expect(await screen.findByText('Location: /login')).toBeInTheDocument()
  })

  it('renders the theme toggle between Value Bets and Login', () => {
    renderHeader()

    const valueBetsButton = screen.getByRole('button', { name: /value bets/i })
    const toggleButton = screen.getByRole('button', { name: /cambiar a tema/i })
    const loginButton = screen.getByRole('button', { name: /login/i })
    const buttons = screen.getAllByRole('button')

    expect(buttons.indexOf(valueBetsButton)).toBeLessThan(buttons.indexOf(toggleButton))
    expect(buttons.indexOf(toggleButton)).toBeLessThan(buttons.indexOf(loginButton))
  })

  it('does not render a sync trigger button', () => {
    renderHeader()

    expect(screen.queryByRole('button', { name: /sincronizar/i })).not.toBeInTheDocument()
  })

  it('shows the Calibración link regardless of login state', () => {
    renderHeader()

    expect(screen.getByRole('button', { name: /calibración/i })).toBeInTheDocument()
  })

  it('navigates to /calibracion when Calibración is clicked', async () => {
    const user = userEvent.setup()
    renderHeader()

    await user.click(screen.getByRole('button', { name: /calibración/i }))

    expect(await screen.findByText('Location: /calibracion')).toBeInTheDocument()
  })

  it('renders the team search box', async () => {
    renderHeader()

    expect(screen.getByRole('combobox')).toBeInTheDocument()
  })
})
