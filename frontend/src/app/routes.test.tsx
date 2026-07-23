import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { AppRoutes } from './routes'

// The "/" route now renders the real HomePage (Batch C1), "/tabla/:leagueId"
// the real TablaPage (Batch C2), "/equipo/:teamId" the real EquipoPage
// (Batch C3), and "/partido/:matchId" the real PartidoPage (Batch C4)
// instead of placeholders — their rendering/data-fetching behavior is
// covered by features/home/HomePage.test.tsx, features/tabla/TablaPage.test.tsx,
// features/equipo/EquipoPage.test.tsx, and features/partido/PartidoPage.test.tsx
// respectively, not here.
describe('AppRoutes', () => {
  it('renders the placeholder for /calendario', () => {
    render(
      <MemoryRouter initialEntries={['/calendario']}>
        <AppRoutes />
      </MemoryRouter>,
    )

    expect(screen.getByText('Calendario page (Batch C)')).toBeInTheDocument()
  })
})
