import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { AppRoutes } from './routes'

// The "/" route now renders the real HomePage (Batch C1) instead of a
// placeholder — its rendering/data-fetching behavior is covered by
// features/home/HomePage.test.tsx, not here.
describe('AppRoutes', () => {
  it.each([
    ['/tabla/1', 'Tabla page (Batch C)'],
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
