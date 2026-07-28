import { useState } from 'react'
import { useMatchInsightsQuery } from './api'
import { InsightCategoryCard } from './InsightCategoryCard'
import type { TeamMini } from '../home/types'
import type { TendenciasWindow } from './types'

const WINDOW_OPTIONS: TendenciasWindow[] = [5, 10, 20]

export function InsightsTab({
  matchId,
  homeTeam,
  awayTeam,
}: {
  matchId: number
  homeTeam: TeamMini
  awayTeam: TeamMini
}) {
  const [last, setLast] = useState<TendenciasWindow>(10)
  const insightsQuery = useMatchInsightsQuery(matchId, last)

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

      {insightsQuery.isLoading ? (
        <p className="text-sm text-text-secondary">Cargando insights…</p>
      ) : insightsQuery.isError ? (
        <p className="text-sm text-loss">No se pudieron cargar los insights.</p>
      ) : insightsQuery.data ? (
        <div className="flex flex-col gap-6">
          {insightsQuery.data.categories.map((category) => (
            <InsightCategoryCard
              key={category.key}
              category={category}
              homeTeamName={homeTeam.name}
              awayTeamName={awayTeam.name}
            />
          ))}
        </div>
      ) : null}
    </div>
  )
}
