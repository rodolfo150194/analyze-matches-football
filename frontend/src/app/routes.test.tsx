import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { AppRoutes } from './routes'

// A route-wiring smoke test: every screen fetches real data via TanStack
// Query, so apiClient is mocked to never resolve (each screen's own
// isLoading branch is a stable, cheap thing to assert on) rather than
// mocking per-screen response shapes here — that's already covered by each
// screen's own test file. This only proves routes.tsx wires each path to
// the RIGHT component, a guarantee that eroded silently across several
// batches as each screen's placeholder row was removed one at a time.
vi.mock('../api/client', async () => {
  const actual = await vi.importActual<typeof import('../api/client')>('../api/client')
  return { ...actual, apiClient: vi.fn(() => new Promise(() => {})) }
})

// CalibracionPage gates on the session before rendering; mock the auth query
// as logged-out so the route-wiring assertion is deterministic and needs no
// network/auth plumbing.
vi.mock('../api/auth/queries', () => ({
  useSessionQuery: () => ({ data: { meta: { is_authenticated: false } } }),
}))

function renderAt(path: string) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[path]}>
        <AppRoutes />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('AppRoutes', () => {
  it('wires "/" to HomePage', () => {
    renderAt('/')

    expect(screen.getByText('Cargando partidos…')).toBeInTheDocument()
  })

  it('wires "/tabla/:leagueId" to TablaPage', () => {
    renderAt('/tabla/5')

    expect(screen.getByText('Cargando tabla…')).toBeInTheDocument()
  })

  it('wires "/equipo/:teamId" to EquipoPage', () => {
    renderAt('/equipo/7')

    expect(screen.getByText('Cargando equipo…')).toBeInTheDocument()
  })

  it('wires "/partido/:matchId" to PartidoPage', () => {
    renderAt('/partido/42')

    expect(screen.getByText('Cargando partido…')).toBeInTheDocument()
  })

  it('wires "/value-bets" to ValueBetsPage', () => {
    renderAt('/value-bets')

    expect(screen.getByRole('heading', { name: 'Value Bets' })).toBeInTheDocument()
  })

  it('wires "/calibracion" to CalibracionPage', () => {
    renderAt('/calibracion')

    expect(screen.getByRole('heading', { name: /calibración de tendencias/i })).toBeInTheDocument()
  })
})
