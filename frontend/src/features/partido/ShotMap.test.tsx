import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { ShotMap } from './ShotMap.tsx'
import type { Shot, ShotmapData } from './types'

function makeShot(overrides: Partial<Shot>): Shot {
  return {
    id: 1,
    player: { name: 'Test Player' },
    isHome: true,
    shotType: 'goal',
    playerCoordinates: { x: 10, y: 20 },
    time: 45,
    ...overrides,
  }
}

describe('ShotMap', () => {
  it('renders the header, legend, and one marker per valid shot', () => {
    const shotmapData: ShotmapData = {
      shotmap: [
        makeShot({ id: 1, isHome: true, shotType: 'goal', player: { name: 'Vinícius Jr.' } }),
        makeShot({ id: 2, isHome: false, shotType: 'save', player: { name: 'Lewandowski' } }),
      ],
    }

    render(<ShotMap shotmapData={shotmapData} homeTeamShort="RMA" awayTeamShort="FCB" />)

    expect(screen.getByText('Mapa de tiros')).toBeInTheDocument()
    expect(screen.getByText('Gol')).toBeInTheDocument()
    expect(screen.getByText('Parada')).toBeInTheDocument()
    expect(screen.getByText('Fuera')).toBeInTheDocument()
    expect(screen.getByText('Bloqueado')).toBeInTheDocument()
    expect(screen.getByText('Palo')).toBeInTheDocument()
    expect(screen.getAllByRole('img').length).toBe(2)
  })

  it('renders nothing when shotmap is an empty array', () => {
    const { container } = render(
      <ShotMap shotmapData={{ shotmap: [] }} homeTeamShort="RMA" awayTeamShort="FCB" />,
    )

    expect(container).toBeEmptyDOMElement()
  })

  it('renders nothing when the shotmap key is absent', () => {
    const { container } = render(
      <ShotMap shotmapData={{} as ShotmapData} homeTeamShort="RMA" awayTeamShort="FCB" />,
    )

    expect(container).toBeEmptyDOMElement()
  })

  it('renders a marker with the raw label for an unknown shotType', () => {
    const shotmapData: ShotmapData = {
      shotmap: [makeShot({ shotType: 'deflected-own-goal' })],
    }

    const { container } = render(
      <ShotMap shotmapData={shotmapData} homeTeamShort="RMA" awayTeamShort="FCB" />,
    )

    expect(screen.getByRole('img')).toHaveAttribute('aria-label', expect.stringContaining('Test Player'))
    expect(container.querySelector('title')?.textContent).toContain('deflected-own-goal')
  })

  it('skips a shot with malformed coordinates while still rendering its siblings', () => {
    const shotmapData: ShotmapData = {
      shotmap: [
        makeShot({ id: 1, player: { name: 'Good Shot' }, playerCoordinates: { x: 10, y: 20 } }),
        makeShot({
          id: 2,
          player: { name: 'Bad Shot' },
          playerCoordinates: undefined as unknown as Shot['playerCoordinates'],
        }),
      ],
    }

    render(<ShotMap shotmapData={shotmapData} homeTeamShort="RMA" awayTeamShort="FCB" />)

    expect(screen.getAllByRole('img').length).toBe(1)
    expect(screen.getByLabelText(/Good Shot/)).toBeInTheDocument()
    expect(screen.queryByLabelText(/Bad Shot/)).not.toBeInTheDocument()
  })

  it('filters markers by team via the toggle and updates aria-pressed', async () => {
    const shotmapData: ShotmapData = {
      shotmap: [
        makeShot({ id: 1, isHome: true, player: { name: 'Home Shooter' } }),
        makeShot({ id: 2, isHome: false, player: { name: 'Away Shooter' } }),
      ],
    }
    const user = userEvent.setup()

    render(<ShotMap shotmapData={shotmapData} homeTeamShort="RMA" awayTeamShort="FCB" />)

    expect(screen.getAllByRole('img').length).toBe(2)

    const homeButton = screen.getByRole('button', { name: 'RMA' })
    await user.click(homeButton)

    expect(homeButton).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getAllByRole('img').length).toBe(1)
    expect(screen.getByLabelText(/Home Shooter/)).toBeInTheDocument()
  })

  it('exposes an aria-label with the player name and minute on every marker', () => {
    const shotmapData: ShotmapData = {
      shotmap: [makeShot({ player: { name: 'Vinícius Jr.' }, time: 78 })],
    }

    render(<ShotMap shotmapData={shotmapData} homeTeamShort="RMA" awayTeamShort="FCB" />)

    expect(screen.getByLabelText(/Vinícius Jr\..*78/)).toBeInTheDocument()
  })
})
