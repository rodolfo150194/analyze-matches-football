import { useState } from 'react'
import { useMatchInsightsQuery } from './api'
import { InsightCategoryCard } from './InsightCategoryCard'
import { WindowToggle } from './WindowToggle'
import type { TeamMini } from '../home/types'
import type { TendenciasWindow } from './types'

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
      <WindowToggle value={last} onChange={setLast} />

      {insightsQuery.isLoading ? (
        <p className="text-sm text-text-secondary">Cargando insights…</p>
      ) : insightsQuery.isError ? (
        <p className="text-sm text-loss">No se pudieron cargar los insights.</p>
      ) : insightsQuery.data ? (
        <div className="grid gap-6 lg:grid-cols-2 lg:items-start">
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
