import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import { StandingBlock, formatStandingHeadline } from './StandingBlock'
import type { TendenciasStanding } from './types'

const officialStanding: TendenciasStanding = {
  rank: 4,
  points: 31,
  goals_diff: 12,
  description: 'Champions League',
  played: 18,
  home: { played: 9, win: 7, draw: 1, lose: 1, goals_for: 20, goals_against: 8 },
  away: { played: 9, win: 4, draw: 2, lose: 3, goals_for: 15, goals_against: 12 },
  form: 'WWDLW',
  source: 'official',
}

const computedStanding: TendenciasStanding = {
  rank: 7,
  points: null,
  goals_diff: null,
  description: null,
  played: null,
  home: null,
  away: null,
  form: null,
  source: 'computed',
}

describe('formatStandingHeadline', () => {
  it('shows rank and points for an official standing row', () => {
    expect(formatStandingHeadline(officialStanding)).toBe('4° · 31 pts')
  })

  it('shows only rank for a fallback (computed) standing', () => {
    expect(formatStandingHeadline(computedStanding)).toBe('7°')
  })

  it('shows a fixed message when there is no standing data at all', () => {
    expect(formatStandingHeadline(null)).toBe('Sin datos de tabla disponibles')
  })
})

describe('StandingBlock', () => {
  it('renders rank, points, description and the home/away split for an official standing', () => {
    render(<StandingBlock standing={officialStanding} />)

    expect(screen.getByText('Temporada')).toBeInTheDocument()
    expect(screen.getByText('4° · 31 pts')).toBeInTheDocument()
    expect(screen.getByText('Champions League')).toBeInTheDocument()
    expect(screen.getByText('7G 1E 1P · 20-8')).toBeInTheDocument()
    expect(screen.getByText('4G 2E 3P · 15-12')).toBeInTheDocument()
  })

  it('renders only the rank, without a split, for the computed fallback', () => {
    render(<StandingBlock standing={computedStanding} />)

    expect(screen.getByText('7°')).toBeInTheDocument()
    expect(screen.queryByText('Local')).not.toBeInTheDocument()
    expect(screen.queryByText('Visitante')).not.toBeInTheDocument()
  })

  it('renders form chips when the official standing has a form string', () => {
    render(<StandingBlock standing={officialStanding} />)

    expect(screen.getAllByText('W', { selector: 'span' })).toHaveLength(3)
    expect(screen.getAllByText('D', { selector: 'span' })).toHaveLength(1)
    expect(screen.getAllByText('L', { selector: 'span' })).toHaveLength(1)
  })

  it('renders no form chips when form is null', () => {
    render(<StandingBlock standing={computedStanding} />)

    expect(screen.queryByTestId('standing-form')).not.toBeInTheDocument()
  })

  it('renders the fallback message when there is no standing data', () => {
    render(<StandingBlock standing={null} />)

    expect(screen.getByText('Sin datos de tabla disponibles')).toBeInTheDocument()
  })
})
