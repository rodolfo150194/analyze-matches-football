import { useState } from 'react'
import { useMatchTendenciasQuery } from './api'
import { TeamTrendColumn } from './TeamTrendColumn'
import { GoalsBreakdown } from './GoalsBreakdown'
import { StatMarketsBreakdown } from './StatMarketsBreakdown'
import type { TeamMini } from '../home/types'
import type { TendenciasVenue, TendenciasWindow } from './types'

const WINDOW_OPTIONS: TendenciasWindow[] = [5, 10, 20]

/**
 * Home and away sides can be filtered by venue independently (e.g. home
 * team's home-only record next to away team's away-only record), so this
 * fires two separate `useMatchTendenciasQuery` calls — react-query dedupes
 * them into one request when both filters happen to match.
 */
export function TendenciasTab({
  matchId,
  homeTeam,
  awayTeam,
}: {
  matchId: number
  homeTeam: TeamMini
  awayTeam: TeamMini
}) {
  const [last, setLast] = useState<TendenciasWindow>(10)
  const [venueHome, setVenueHome] = useState<TendenciasVenue>('all')
  const [venueAway, setVenueAway] = useState<TendenciasVenue>('all')

  const homeQuery = useMatchTendenciasQuery(matchId, last, venueHome)
  const awayQuery = useMatchTendenciasQuery(matchId, last, venueAway)

  return (
    <div>
      <div className="mb-6 flex flex-wrap items-center gap-3">
        <span className="text-[11px] font-semibold uppercase tracking-[0.05em] text-text-muted">Últimos</span>
        <div className="flex gap-1.5">
          {WINDOW_OPTIONS.map((option) => (
            <button
              key={option}
              type="button"
              onClick={() => setLast(option)}
              aria-pressed={last === option}
              className={`rounded-pill border px-3 py-1.5 text-[11px] font-bold uppercase tracking-[0.04em] ${
                last === option
                  ? 'border-accent bg-accent text-bg'
                  : 'border-border-subtle text-text-secondary'
              }`}
            >
              {option}
            </button>
          ))}
        </div>
      </div>

      {homeQuery.isLoading || awayQuery.isLoading ? (
        <p className="text-sm text-text-secondary">Cargando tendencias…</p>
      ) : homeQuery.isError || awayQuery.isError ? (
        <p className="text-sm text-loss">No se pudieron cargar las tendencias.</p>
      ) : homeQuery.data && awayQuery.data ? (
        <div className="grid grid-cols-2 gap-6 lg:grid-cols-[minmax(0,15rem)_minmax(0,1fr)_minmax(0,15rem)]">
          <TeamTrendColumn
            team={homeTeam}
            data={homeQuery.data.home}
            last={last}
            venue={venueHome}
            onVenueChange={setVenueHome}
          />
          <GoalsBreakdown home={homeQuery.data.home} away={awayQuery.data.away} />
          <div className="col-span-2 lg:col-span-1">
            <TeamTrendColumn
              team={awayTeam}
              data={awayQuery.data.away}
              last={last}
              venue={venueAway}
              onVenueChange={setVenueAway}
            />
          </div>
        </div>
      ) : null}

      {homeQuery.data && awayQuery.data ? (
        <div className="mt-8">
          <StatMarketsBreakdown home={homeQuery.data.home} away={awayQuery.data.away} />
        </div>
      ) : null}
    </div>
  )
}
