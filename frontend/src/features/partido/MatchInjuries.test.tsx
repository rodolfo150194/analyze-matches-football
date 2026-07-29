import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import { MatchInjuries, injuryBadge } from './MatchInjuries'
import type { MatchInjuries as MatchInjuriesData } from './types'
import type { TeamMini } from '../home/types'

const homeTeam: TeamMini = { id: 1, name: 'Real Madrid', tla: 'RMA', crest_url: null }
const awayTeam: TeamMini = { id: 2, name: 'Barcelona', tla: 'BAR', crest_url: null }

describe('injuryBadge', () => {
  it('labels "Missing Fixture" as a loss-colored "Baja" badge', () => {
    expect(injuryBadge('Missing Fixture')).toEqual({ label: 'Baja', className: 'text-loss' })
  })

  it('labels "Questionable" as an amber-colored "Duda" badge', () => {
    expect(injuryBadge('Questionable')).toEqual({ label: 'Duda', className: 'text-amber' })
  })

  it('passes unrecognized injury types through verbatim with a muted style', () => {
    expect(injuryBadge('Unknown')).toEqual({ label: 'Unknown', className: 'text-text-muted' })
  })
})

describe('MatchInjuries component', () => {
  it('renders nothing when injuries is null', () => {
    const { container } = render(<MatchInjuries injuries={null} homeTeam={homeTeam} awayTeam={awayTeam} />)
    expect(container).toBeEmptyDOMElement()
  })

  it('shows the never-fetched empty state when synced_at is null', () => {
    const data: MatchInjuriesData = { synced_at: null, home: [], away: [] }
    render(<MatchInjuries injuries={data} homeTeam={homeTeam} awayTeam={awayTeam} />)

    expect(screen.getByText('Sin datos de bajas todavía')).toBeInTheDocument()
    expect(screen.getByText('Se consultan desde 3 días antes del partido.')).toBeInTheDocument()
  })

  it('shows the "nobody reported out" empty state when synced but no rows', () => {
    const data: MatchInjuriesData = { synced_at: '2026-07-29T00:00:00Z', home: [], away: [] }
    render(<MatchInjuries injuries={data} homeTeam={homeTeam} awayTeam={awayTeam} />)

    expect(screen.getByText('Sin bajas reportadas')).toBeInTheDocument()
    expect(screen.getByText('Ambos planteles disponibles en la última consulta.')).toBeInTheDocument()
  })

  it('renders player names, badges, and reasons per side when populated', () => {
    const data: MatchInjuriesData = {
      synced_at: '2026-07-29T00:00:00Z',
      home: [{ player_id: 10, player_name: 'Courtois', injury_type: 'Missing Fixture', reason: 'Knee injury' }],
      away: [{ player_id: null, player_name: 'Pedri', injury_type: 'Questionable', reason: null }],
    }
    render(<MatchInjuries injuries={data} homeTeam={homeTeam} awayTeam={awayTeam} />)

    expect(screen.getByText('Courtois')).toBeInTheDocument()
    expect(screen.getByText('Baja')).toBeInTheDocument()
    expect(screen.getByText('Knee injury')).toBeInTheDocument()
    expect(screen.getByText('Pedri')).toBeInTheDocument()
    expect(screen.getByText('Duda')).toBeInTheDocument()
  })

  it('shows the "Sin bajas" per-column fallback when only one side has absences', () => {
    const data: MatchInjuriesData = {
      synced_at: '2026-07-29T00:00:00Z',
      home: [{ player_id: 10, player_name: 'Courtois', injury_type: 'Missing Fixture', reason: null }],
      away: [],
    }
    render(<MatchInjuries injuries={data} homeTeam={homeTeam} awayTeam={awayTeam} />)

    expect(screen.getByText('Sin bajas')).toBeInTheDocument()
  })
})
