import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import { MomentumChart } from './MomentumChart'
import type { MomentumGraph } from './types'

describe('MomentumChart', () => {
  it('renders the section header and legend when there are points', () => {
    const momentum: MomentumGraph = {
      graphPoints: [
        { minute: 10, value: 5 },
        { minute: 55, value: -3 },
      ],
    }

    render(<MomentumChart momentum={momentum} homeTeamShort="RMA" awayTeamShort="FCB" />)

    expect(screen.getByText('Momentum')).toBeInTheDocument()
    expect(screen.getByText('RMA')).toBeInTheDocument()
    expect(screen.getByText('FCB')).toBeInTheDocument()
  })

  it('renders nothing when graphPoints is empty', () => {
    const { container } = render(
      <MomentumChart momentum={{ graphPoints: [] }} homeTeamShort="RMA" awayTeamShort="FCB" />,
    )

    expect(container).toBeEmptyDOMElement()
  })

  it('does not crash with a mix of positive, negative, and zero values', () => {
    const momentum: MomentumGraph = {
      graphPoints: [
        { minute: 5, value: 8 },
        { minute: 20, value: 0 },
        { minute: 40, value: -6 },
        { minute: 60, value: 2 },
        { minute: 80, value: -1 },
      ],
    }

    render(<MomentumChart momentum={momentum} homeTeamShort="RMA" awayTeamShort="FCB" />)

    expect(screen.getByText('Momentum')).toBeInTheDocument()
    expect(screen.getByText('RMA')).toBeInTheDocument()
    expect(screen.getByText('FCB')).toBeInTheDocument()
  })
})
