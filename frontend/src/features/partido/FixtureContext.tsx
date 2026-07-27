import type { AdjacentMatch, FixtureContext as FixtureContextData, FixtureContextSide } from './types'
import type { TeamMini } from '../home/types'

interface FixtureContextProps {
  fixtureContext: FixtureContextData | null
  homeTeam: TeamMini
  awayTeam: TeamMini
}

const STAKES_LABEL: Record<'title' | 'relegation', string> = {
  title: 'Pelea título',
  relegation: 'Pelea descenso',
}

export function formatRestDays(days: number | null): string {
  if (days === null) return 'Sin partido previo registrado'
  return `Descanso: ${days} día${days === 1 ? '' : 's'}`
}

export function formatDaysUntilNext(days: number | null): string {
  if (days === null) return 'Sin próximo partido programado'
  return `Próximo partido en ${days} día${days === 1 ? '' : 's'}`
}

export function formatAdjacentOpponent(match: AdjacentMatch): string {
  return match.different_competition ? `vs ${match.opponent.name} (${match.competition.name})` : `vs ${match.opponent.name}`
}

export function stakesLabel(stakes: 'title' | 'relegation' | null): string | null {
  return stakes === null ? null : STAKES_LABEL[stakes]
}

function AdjacentMatchRow({ label, match }: { label: string; match: AdjacentMatch | null }) {
  if (match === null) return null
  const stakes = stakesLabel(match.opponent_stakes)
  return (
    <div className="flex flex-col gap-0.5">
      <span className="text-[10px] uppercase tracking-wide text-text-muted">{label}</span>
      <p className="text-[12px] text-text-secondary">{formatAdjacentOpponent(match)}</p>
      {match.different_league_type && (
        <span className="text-[10px] text-info">Cambio de tipo de competencia</span>
      )}
      {stakes && (
        <span className="w-fit rounded-pill bg-accent px-2 py-0.5 text-[10px] font-bold uppercase tracking-[0.04em] text-bg">
          {stakes}
        </span>
      )}
    </div>
  )
}

function TeamFixtureColumn({ label, side }: { label: string; side: FixtureContextSide }) {
  return (
    <div className="flex flex-col gap-3">
      <span className="text-[11px] font-semibold uppercase tracking-[0.05em] text-text-muted">{label}</span>
      <p className="text-sm font-semibold text-text-secondary">{formatRestDays(side.rest_days_since_prev)}</p>
      <AdjacentMatchRow label="Anterior" match={side.previous} />
      <p className="text-sm font-semibold text-text-secondary">{formatDaysUntilNext(side.days_until_next)}</p>
      <AdjacentMatchRow label="Próximo" match={side.next} />
    </div>
  )
}

/**
 * Rest-days / adjacent-fixture context panel — sibling of `<HeadToHead>` in
 * `PartidoPage.tsx`'s h2h tab, not nested inside it: `HeadToHead` early-
 * returns `null` when `total === 0`, which would otherwise hide this panel
 * for first-ever meetings, exactly when it matters most (design D2/File
 * Changes note). `null` whenever `fixture_context` is `null` (non-SCHEDULED
 * matches, per backend's `get_fixture_context`).
 */
export function FixtureContext({ fixtureContext, homeTeam, awayTeam }: FixtureContextProps) {
  if (fixtureContext === null) return null

  return (
    <div className="mb-10 rounded-card border border-border-subtle bg-panel p-8">
      <h2 className="mb-6 font-display text-sm font-semibold uppercase tracking-[0.08em] text-text-secondary">
        Contexto de calendario
      </h2>
      <div className="grid grid-cols-2 gap-6">
        <TeamFixtureColumn label={homeTeam.name} side={fixtureContext.home} />
        <TeamFixtureColumn label={awayTeam.name} side={fixtureContext.away} />
      </div>
    </div>
  )
}
