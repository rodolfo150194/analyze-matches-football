import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import { PlayerTrendCard, formatPlayerMarketLine, hasInsufficientMarketSample } from './PlayerTrendCard'
import type { PlayerTrend, PlayerTrendMarket } from './types'

function market(overrides: Partial<PlayerTrendMarket> = {}): PlayerTrendMarket {
  return { rate: 0.75, avg: 2.6, line: 2, appearances: 8, ...overrides }
}

function makePlayer(overrides: Partial<PlayerTrend> = {}): PlayerTrend {
  return {
    player_id: 1,
    name: 'O. Watkins',
    position: 'FW',
    photo: null,
    appearances: 8,
    headline: 'shots',
    markets: {
      goals: market({ rate: 0.5, avg: 0.6, line: 1, appearances: 8 }),
      assists: market({ rate: 0.25, avg: 0.3, line: 1, appearances: 8 }),
      shots: market({ rate: 0.75, avg: 2.6, line: 2, appearances: 8 }),
      // shots_on_target/key_passes/tackles are non-nullable IntegerFields —
      // the backend only ever reports them as fully covered (appearances
      // equal to the player's total) or pool-wide uncovered (appearances: 0,
      // rate/avg null), never a partial count. This fixture models the
      // pool-wide-uncovered case (a real sync gap for this competition).
      shots_on_target: market({ rate: null, avg: null, line: 1, appearances: 0 }),
      key_passes: market({ rate: null, avg: null, line: 2, appearances: 0 }),
      tackles: market({ rate: null, avg: null, line: 3, appearances: 0 }),
      yellow_card: market({ rate: 0.13, avg: 0.13, line: true, appearances: 8 }),
      xg: market({ rate: 0.62, avg: 0.4, line: 0.3, appearances: 8 }),
      xa: market({ rate: 0.88, avg: 0.22, line: 0.2, appearances: 8 }),
      rating: market({ rate: 0.5, avg: 6.9, line: 7, appearances: 8 }),
    },
    ...overrides,
  }
}

describe('hasInsufficientMarketSample', () => {
  it('is false when the market has at least 3 covered appearances', () => {
    expect(hasInsufficientMarketSample(market({ appearances: 3 }))).toBe(false)
  })

  it('is true when the market has fewer than 3 covered appearances', () => {
    expect(hasInsufficientMarketSample(market({ appearances: 2 }))).toBe(true)
  })

  it('is true when the market has zero covered appearances', () => {
    expect(hasInsufficientMarketSample(market({ appearances: 0, rate: null, avg: null }))).toBe(true)
  })
})

describe('formatPlayerMarketLine', () => {
  it('formats a numeric-line market with avg and hit-rate', () => {
    expect(formatPlayerMarketLine(market({ avg: 2.6, rate: 0.75, line: 2 }))).toBe('2.6 avg · 75% ≥2')
  })

  it('formats a boolean-line market as a plain hit-rate percentage', () => {
    expect(formatPlayerMarketLine(market({ avg: 0.13, rate: 0.13, line: true }))).toBe('13%')
  })

  it('renders a dash when the market has no coverage at all', () => {
    expect(formatPlayerMarketLine(market({ avg: null, rate: null, appearances: 0 }))).toBe('—')
  })
})

describe('PlayerTrendCard', () => {
  it('renders the player name, position and total appearances', () => {
    render(<PlayerTrendCard player={makePlayer()} />)

    expect(screen.getByText('O. Watkins')).toBeInTheDocument()
    expect(screen.getByText('FW · 8 apariciones')).toBeInTheDocument()
  })

  it('renders a formatted value with its sample size for a well-covered market', () => {
    render(<PlayerTrendCard player={makePlayer()} />)

    expect(screen.getByText('2.6 avg · 75% ≥2 (8)')).toBeInTheDocument()
  })

  it('renders "Datos insuficientes" instead of a number for a market with too small a sample', () => {
    render(<PlayerTrendCard player={makePlayer()} />)

    // shots_on_target/key_passes/tackles are pool-wide uncovered (appearances: 0)
    expect(screen.getAllByText('Datos insuficientes')).toHaveLength(3)
  })
})
