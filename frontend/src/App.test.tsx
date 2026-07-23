import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import App from './App'

describe('App', () => {
  it('renders the OnsideStats wordmark', () => {
    render(
      <MemoryRouter>
        <App />
      </MemoryRouter>,
    )

    expect(
      screen.getByRole('heading', { name: /OnsideStats/i }),
    ).toBeInTheDocument()
  })

  it('renders the routed placeholder for the current path', () => {
    render(
      <MemoryRouter initialEntries={['/calendario']}>
        <App />
      </MemoryRouter>,
    )

    expect(screen.getByText('Calendario page (Batch C)')).toBeInTheDocument()
  })
})
