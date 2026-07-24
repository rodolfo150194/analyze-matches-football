import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import { HalfTimeSplit } from './HalfTimeSplit'
import type { HalfTimeSplit as HalfTimeSplitData } from './types'

describe('HalfTimeSplit', () => {
  it('renders the 1st and 2nd half scores', () => {
    const halfTime: HalfTimeSplitData = {
      home_score_ht: 1,
      away_score_ht: 0,
      second_half: { home: 1, away: 1 },
    }

    render(<HalfTimeSplit halfTime={halfTime} />)

    expect(screen.getByText('Mitades')).toBeInTheDocument()
    expect(screen.getByText('1 – 0')).toBeInTheDocument()
    expect(screen.getByText('1 – 1')).toBeInTheDocument()
  })

  it('shows N/D for the 2nd half when second_half is null (final score not available yet)', () => {
    const halfTime: HalfTimeSplitData = {
      home_score_ht: 0,
      away_score_ht: 0,
      second_half: null,
    }

    render(<HalfTimeSplit halfTime={halfTime} />)

    expect(screen.getByText('0 – 0')).toBeInTheDocument()
    expect(screen.getByText('N/D')).toBeInTheDocument()
  })
})
