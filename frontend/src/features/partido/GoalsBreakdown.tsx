import { useState } from 'react'
import { Tabs, type TabDefinition } from '../../components/Tabs'
import { goalsDistributionRows, matchTotalsRows, type TendenciasFilter, type TendenciasRow } from './selectors'
import type { TendenciasConfig, TendenciasTeamBlock } from './types'
import { wilsonInterval } from './wilson'

const SECTION_TABS: TabDefinition[] = [
  { id: 'porEquipo', label: 'Por Equipo' },
  { id: 'totales', label: 'Totales' },
]

const FILTER_OPTIONS: { id: TendenciasFilter; label: string }[] = [
  { id: 'all', label: 'Todo' },
  { id: 'over', label: 'Over' },
  { id: 'under', label: 'Under' },
]

/** A value counts as "hot" once it reaches `threshold` of its sample size (skipped when the sample is empty, to avoid dividing by zero). */
function isHot(value: number | string, matches: number, threshold: number): boolean {
  return typeof value === 'number' && matches > 0 && value / matches >= threshold
}

/** Lights up a side's value once it's "hot" (see `isHot`). */
function highlightClass(value: number | string, matches: number, threshold: number): string {
  return isHot(value, matches, threshold) ? 'text-accent font-bold' : ''
}

/** Wilson bounds for a row's side value, or `[null, null]` when the value isn't numeric (e.g. Promedio's formatted string, or '—' placeholders). */
function ciBounds(value: number | string, matches: number, z: number): [number | null, number | null] {
  if (typeof value !== 'number') return [null, null]
  return wilsonInterval(value, matches, z)
}

/**
 * Combined per-row divergence signal via Wilson CI non-overlap (design D-2):
 * `'one'` (real contra-tendencia) when one side's lower bound exceeds the
 * other's upper bound, computed with `config.z`. Otherwise `'both'` when
 * both sides individually clear `config.trend_threshold`; else `'neither'`.
 * A single hot side with overlapping CIs is no longer `'one'` -- CI
 * non-overlap is the only signal for a real divergence now. Always
 * `'neither'` for Promedio rows (not an over/under hit-rate).
 */
export function rowDivergence(
  row: TendenciasRow,
  homeMatches: number,
  awayMatches: number,
  config: TendenciasConfig,
): 'both' | 'one' | 'neither' {
  if (row.isPromedio) return 'neither'
  const hMatches = row.homeMatches ?? homeMatches
  const aMatches = row.awayMatches ?? awayMatches
  const [homeLower, homeUpper] = ciBounds(row.home, hMatches, config.z)
  const [awayLower, awayUpper] = ciBounds(row.away, aMatches, config.z)

  const nonOverlap =
    (homeLower !== null && awayUpper !== null && homeLower > awayUpper) ||
    (awayLower !== null && homeUpper !== null && awayLower > homeUpper)
  if (nonOverlap) return 'one'

  const homeHot = isHot(row.home, hMatches, config.trend_threshold)
  const awayHot = isHot(row.away, aMatches, config.trend_threshold)
  if (homeHot && awayHot) return 'both'
  return 'neither'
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
  config,
}: {
  rows: TendenciasRow[]
  homeMatches: number
  awayMatches: number
  config: TendenciasConfig
}) {
  return (
    <div className="flex flex-col">
      {rows.map((row) => {
        const divergence = rowDivergence(row, homeMatches, awayMatches, config)
        return (
          <div
            key={row.label}
            className="grid grid-cols-[1fr_auto_1fr] items-center gap-3 border-b border-border-subtle py-2.5 text-[13px]"
          >
            <span
              className={`text-right font-semibold ${row.isPromedio ? '' : highlightClass(row.home, row.homeMatches ?? homeMatches, config.trend_threshold)}`}
            >
              {row.home}
            </span>
            <span className="flex items-center justify-center gap-1 text-center text-[11px] font-semibold uppercase tracking-[0.05em] text-text-muted">
              {divergence === 'both' ? <span className="text-accent">●</span> : null}
              {divergence === 'one' ? <span className="text-amber">○</span> : null}
              <span>{row.label}</span>
            </span>
            <span
              className={`font-semibold ${row.isPromedio ? '' : highlightClass(row.away, row.awayMatches ?? awayMatches, config.trend_threshold)}`}
            >
              {row.away}
            </span>
          </div>
        )
      })}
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
export function GoalsBreakdown({
  home,
  away,
  config,
}: {
  home: TendenciasTeamBlock
  away: TendenciasTeamBlock
  config: TendenciasConfig
}) {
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
              config={config}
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
              config={config}
            />
          </div>
        </div>
      ) : (
        <div className="mx-auto w-full max-w-xs">
          <RowsTable
            rows={matchTotalsRows(home.match_totals, away.match_totals, filter)}
            homeMatches={home.matches}
            awayMatches={away.matches}
            config={config}
          />
        </div>
      )}
    </div>
  )
}
