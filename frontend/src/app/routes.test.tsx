import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { AppRoutes } from './routes'

// The "/" route now renders the real HomePage (Batch C1) and "/tabla/:leagueId"
// the real TablaPage (Batch C2) instead of placeholders — their
// rendering/data-fetching behavior is covered by features/home/HomePage.test.tsx
// and features/tabla/TablaPage.test.tsx respectively, not here.
describe('AppRoutes', () => {
  it.each([
    ['/equipo/2', 'Equipo page (Batch C)'],
    ['/partido/3', 'Partido page (Batch C)'],
    ['/calendario', 'Calendario page (Batch C)'],
  ])('renders the placeholder for %s', (path, expectedText) => {
    render(
      <MemoryRouter initialEntries={[path]}>
        <AppRoutes />
      </MemoryRouter>,
    )

    expect(screen.getByText(expectedText)).toBeInTheDocument()
  })
})
