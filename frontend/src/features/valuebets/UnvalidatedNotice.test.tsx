import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import { UnvalidatedNotice } from './UnvalidatedNotice'

describe('UnvalidatedNotice', () => {
  it('renders the disclaimer text prominently', () => {
    render(<UnvalidatedNotice disclaimer="unvalidated — no historical backtest yet" />)

    expect(screen.getByText(/unvalidated — no historical backtest yet/i)).toBeInTheDocument()
  })

  it('is announced as a status region for assistive tech', () => {
    render(<UnvalidatedNotice disclaimer="unvalidated — no historical backtest yet" />)

    expect(screen.getByRole('status')).toBeInTheDocument()
  })
})
