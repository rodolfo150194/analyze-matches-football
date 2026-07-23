import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import App from './App'

describe('App', () => {
  it('renders the OnsideStats wordmark', () => {
    render(<App />)

    expect(
      screen.getByRole('heading', { name: /OnsideStats/i }),
    ).toBeInTheDocument()
  })
})
