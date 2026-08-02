import { useState } from 'react'
import { Tabs, type TabDefinition } from '../../components/Tabs'
import { goalsDistributionRows, matchTotalsRows, type TendenciasFilter, type TendenciasRow } from './selectors'
import type { TendenciasTeamBlock } from './types'

const SECTION_TABS: TabDefinition[] = [
  { id: 'porEquipo', label: 'Por Equipo' },
  { id: 'totales', label: 'Totales' },
]

const FILTER_OPTIONS: { id: TendenciasFilter; label: string }[] = [
  { id: 'all', label: 'Todo' },
  { id: 'over', label: 'Over' },
  { id: 'under', label: 'Under' },
]

/** Lights up a side's value once it reaches 70% of that side's sample size (skipped when the sample is empty, to avoid dividing by zero). */
function highlightClass(value: number | string, matches: number): string {
  if (typeof value !== 'number' || matches === 0) return ''
  return value / matches >= 0.7 ? 'text-accent font-bold' : ''
}

/**
 * Shared row renderer for every Tendencias breakdown section (goals and
 * stat markets). `homeMatches`/`awayMatches` are the fallback (pool-level)
 * denominators; a row's own `homeMatches`/`awayMatches` (when set) take
 * precedence, since stat-market blocks have their own ~93%-coverage sample
 * size distinct from the pool's overall match count (see design D7).
 */
export function RowsTable({
  rows,
  homeMatches,
  awayMatches,
}: {
  rows: TendenciasRow[]
  homeMatches: number
  awayMatches: number
}) {
  return (
    <div className="flex flex-col">
      {rows.map((row) => (
        <div
          key={row.label}
          className="grid grid-cols-[1fr_auto_1fr] items-center gap-3 border-b border-border-subtle py-2.5 text-[13px]"
        >
          <span
            className={`text-right font-semibold ${row.isPromedio ? '' : highlightClass(row.home, row.homeMatches ?? homeMatches)}`}
          >
            {row.home}
          </span>
          <span className="text-center text-[11px] font-semibold uppercase tracking-[0.05em] text-text-muted">
            {row.label}
          </span>
          <span
            className={`font-semibold ${row.isPromedio ? '' : highlightClass(row.away, row.awayMatches ?? awayMatches)}`}
          >
            {row.away}
          </span>
        </div>
      ))}
    </div>
  )
}

/**
 * Center panel of the Tendencias tab. "Por Equipo" pairs home/away goals
 * scored + conceded distributions; "Totales" pairs each team's own
 * match-total over/under rate + BTTS (kept as a home/away pair — see
 * `matchTotalsRows` — rather than one team's numbers, since each team's
 * `match_totals` comes from its own independent match sample).
 */
export function GoalsBreakdown({ home, away }: { home: TendenciasTeamBlock; away: TendenciasTeamBlock }) {
  const [section, setSection] = useState<'porEquipo' | 'totales'>('porEquipo')
  const [filter, setFilter] = useState<TendenciasFilter>('all')

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Tabs
          tabs={SECTION_TABS}
          activeId={section}
          onChange={(id) => setSection(id as 'porEquipo' | 'totales')}
          size="sm"
          idPrefix="tendencias-section"
        />
        <div className="flex gap-1.5">
          {FILTER_OPTIONS.map((option) => (
            <button
              key={option.id}
              type="button"
              onClick={() => setFilter(option.id)}
              aria-pressed={filter === option.id}
              className={`rounded-pill border px-2.5 py-1 text-[10px] font-bold uppercase tracking-[0.04em] ${
                filter === option.id
                  ? 'border-accent bg-accent text-bg'
                  : 'border-border-subtle text-text-secondary'
              }`}
            >
              {option.label}
            </button>
          ))}
        </div>
      </div>

      {section === 'porEquipo' ? (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
          <div>
            <h3 className="mb-2 text-[11px] font-semibold uppercase tracking-[0.05em] text-text-muted">
              Goles Anotados
            </h3>
            <RowsTable
              rows={goalsDistributionRows(
                home.goals_for.avg,
                away.goals_for.avg,
                home.goals_scored_distribution,
                away.goals_scored_distribution,
                filter,
              )}
              homeMatches={home.matches}
              awayMatches={away.matches}
            />
          </div>
          <div>
            <h3 className="mb-2 text-[11px] font-semibold uppercase tracking-[0.05em] text-text-muted">
              Goles Recibidos
            </h3>
            <RowsTable
              rows={goalsDistributionRows(
                home.goals_against.avg,
                away.goals_against.avg,
                home.goals_conceded_distribution,
                away.goals_conceded_distribution,
                filter,
              )}
              homeMatches={home.matches}
              awayMatches={away.matches}
            />
          </div>
        </div>
      ) : (
        <div className="mx-auto w-full max-w-xs">
          <RowsTable
            rows={matchTotalsRows(home.match_totals, away.match_totals, filter)}
            homeMatches={home.matches}
            awayMatches={away.matches}
          />
        </div>
      )}
    </div>
  )
}
