import { useState } from 'react'
import { Tabs, type TabDefinition } from '../../components/Tabs'
import { RowsTable } from './GoalsBreakdown'
import { distributionRows, STAT_MARKET_TOTAL_LINES, type TendenciasFilter } from './selectors'
import type { StatMarketKey, TendenciasConfig, TendenciasTeamBlock } from './types'

const SECTION_TABS: TabDefinition[] = [
  { id: 'porEquipo', label: 'Por Equipo' },
  { id: 'totales', label: 'Totales' },
]

const FILTER_OPTIONS: { id: TendenciasFilter; label: string }[] = [
  { id: 'all', label: 'Todo' },
  { id: 'over', label: 'Over' },
  { id: 'under', label: 'Under' },
]

/** Fixed threshold lines per stat family. `totalLines` comes from
 * `STAT_MARKET_TOTAL_LINES` (single source, shared with Insights);
 * `teamLines` hand-mirrors `STAT_MARKETS` in `backend/predictions/api/services.py`
 * (design D8 — no codegen exists). */
const STAT_MARKET_SECTIONS: { key: StatMarketKey; label: string; totalLines: number[]; teamLines: number[] }[] = [
  { key: 'corners', label: 'Córners', totalLines: STAT_MARKET_TOTAL_LINES.corners, teamLines: [3.5, 4.5, 5.5] },
  { key: 'shots', label: 'Tiros', totalLines: STAT_MARKET_TOTAL_LINES.shots, teamLines: [9.5, 11.5, 13.5] },
  { key: 'shots_on_target', label: 'Tiros al arco', totalLines: STAT_MARKET_TOTAL_LINES.shots_on_target, teamLines: [2.5, 3.5, 4.5] },
  { key: 'cards', label: 'Tarjetas', totalLines: STAT_MARKET_TOTAL_LINES.cards, teamLines: [1.5, 2.5] },
]

/**
 * Sibling section to `GoalsBreakdown`, rendered as an additional Tendencias
 * block (not replacing it): Corners/Tiros/Tiros al arco/Tarjetas Over/Under
 * distributions, at team-level ("Por Equipo", for-only) and match-total
 * ("Totales") -- same tabs/filter pattern as `GoalsBreakdown`. Each row
 * carries its own block's `matches` denominator via `distributionRows`, not
 * the outer pool's (see the `highlightClass` per-market-denominator fix).
 */
export function StatMarketsBreakdown({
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
          idPrefix="stat-markets-section"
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

      <div className="grid grid-cols-1 gap-6 sm:grid-cols-2 xl:grid-cols-4">
        {STAT_MARKET_SECTIONS.map(({ key, label, totalLines, teamLines }) => (
          <div
            key={key}
            data-testid={`stat-markets-${key}`}
            className="rounded-card border border-border-subtle bg-panel px-6 py-5"
          >
            <h3 className="mb-3 text-[11px] font-semibold uppercase tracking-[0.05em] text-text-muted">
              {label}
            </h3>
            {section === 'porEquipo' ? (
              <RowsTable
                rows={distributionRows(teamLines, home.stat_markets.team[key], away.stat_markets.team[key], filter)}
                homeMatches={home.matches}
                awayMatches={away.matches}
                config={config}
              />
            ) : (
              <RowsTable
                rows={distributionRows(
                  totalLines,
                  home.stat_markets.match_totals[key],
                  away.stat_markets.match_totals[key],
                  filter,
                )}
                homeMatches={home.matches}
                awayMatches={away.matches}
                config={config}
              />
            )}
          </div>
        ))}
      </div>
    </div>
  )
}
