import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { SelectedLeagueProvider } from './app/selected-league-context'
import App from './App'

// AppHeader (mounted on every route) now fetches leagues for real via
// TanStack Query — mock the api client so App renders deterministically
// without a real network call. Rendered at /calendario (not "/") so this
// suite stays focused on routing/header wiring, not HomePage's own
// data-fetching behavior (covered in features/home/HomePage.test.tsx).
vi.mock('./api/client', () => ({
  apiClient: vi.fn().mockResolvedValue({ count: 0, next: null, previous: null, results: [] }),
}))

function renderApp(path: string) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={queryClient}>
      <SelectedLeagueProvider>
        <MemoryRouter initialEntries={[path]}>
          <App />
        </MemoryRouter>
      </SelectedLeagueProvider>
    </QueryClientProvider>,
  )
}

describe('App', () => {
  it('renders the OnsideStats wordmark', () => {
    renderApp('/calendario')

    expect(
      screen.getByRole('heading', { name: /OnsideStats/i }),
    ).toBeInTheDocument()
  })

  it('renders the routed CalendarioPage for the current path', () => {
    renderApp('/calendario')

    expect(screen.getByRole('heading', { name: 'Calendario' })).toBeInTheDocument()
  })
})
