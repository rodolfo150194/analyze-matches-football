import { useState } from 'react'
import { Tabs, type TabDefinition } from '../../components/Tabs'
import { RowsTable } from './GoalsBreakdown'
import { firstHalfGoalsDistributionRows, firstHalfMatchTotalsRows, type TendenciasFilter } from './selectors'
import type { TendenciasConfig, TendenciasTeamBlock } from './types'

const SECTION_TABS: TabDefinition[] = [
  { id: 'porEquipo', label: 'Por Equipo' },
  { id: 'totales', label: 'Totales' },
]

const FILTER_OPTIONS: { id: TendenciasFilter; label: string }[] = [
  { id: 'all', label: 'Todo' },
  { id: 'over', label: 'Over' },
  { id: 'under', label: 'Under' },
]

/**
 * First-half analogue of `GoalsBreakdown`: same "Por Equipo"/"Totales" +
 * filter pattern, backed by `first_half.goals_scored_distribution`/
 * `goals_conceded_distribution`/`match_totals` instead of the full-match
 * distributions.
 */
export function FirstHalfBreakdown({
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
          idPrefix="tendencias-1t-section"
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
              Goles 1T Anotados
            </h3>
            <RowsTable
              rows={firstHalfGoalsDistributionRows(
                home.first_half.goals_scored_distribution,
                away.first_half.goals_scored_distribution,
                filter,
              )}
              homeMatches={home.matches}
              awayMatches={away.matches}
              config={config}
            />
          </div>
          <div>
            <h3 className="mb-2 text-[11px] font-semibold uppercase tracking-[0.05em] text-text-muted">
              Goles 1T Recibidos
            </h3>
            <RowsTable
              rows={firstHalfGoalsDistributionRows(
                home.first_half.goals_conceded_distribution,
                away.first_half.goals_conceded_distribution,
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
            rows={firstHalfMatchTotalsRows(home.first_half.match_totals, away.first_half.match_totals, filter)}
            homeMatches={home.matches}
            awayMatches={away.matches}
            config={config}
          />
        </div>
      )}
    </div>
  )
}
