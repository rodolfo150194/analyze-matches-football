import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { AppRoutes } from './routes'

describe('AppRoutes', () => {
  it.each([
    ['/', 'Home page (Batch C)'],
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
