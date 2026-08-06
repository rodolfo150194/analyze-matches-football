import { RowsTable } from './GoalsBreakdown'
import { handicapRows } from './selectors'
import type { TendenciasConfig, TendenciasTeamBlock } from './types'

/** Simple single-table Tendencias section: handicap cover/push rates. No tabs/filter -- only 3 rows total, no over/under toggle makes sense here. */
export function HandicapBreakdown({
  home,
  away,
  config,
}: {
  home: TendenciasTeamBlock
  away: TendenciasTeamBlock
  config: TendenciasConfig
}) {
  return (
    <div className="mx-auto w-full max-w-xs">
      <h3 className="mb-2 text-[11px] font-semibold uppercase tracking-[0.05em] text-text-muted">Hándicap</h3>
      <RowsTable
        rows={handicapRows(home.handicap, away.handicap)}
        homeMatches={home.matches}
        awayMatches={away.matches}
        config={config}
      />
    </div>
  )
}
