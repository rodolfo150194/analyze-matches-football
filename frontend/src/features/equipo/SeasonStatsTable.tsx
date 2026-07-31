import type { SeasonPlayerStats } from './types'

interface StatColumn {
  key: string
  label: string
  render: (row: SeasonPlayerStats) => string
}

// Approved default column set (proposal Q3): matches, minutes, goals, assists,
// shots/on target, key passes, pass %, tackles, yellow/red — no GK column in
// v1, so no N/D formatter is needed here (design D8 / interfaces note).
const COLUMNS: StatColumn[] = [
  { key: 'matches_played', label: 'PJ', render: (r) => String(r.matches_played) },
  { key: 'minutes_played', label: 'Min', render: (r) => String(r.minutes_played) },
  { key: 'goals', label: 'G', render: (r) => String(r.goals) },
  { key: 'assists', label: 'A', render: (r) => String(r.assists) },
  { key: 'shots_total', label: 'T', render: (r) => String(r.shots_total) },
  { key: 'shots_on_target', label: 'TP', render: (r) => String(r.shots_on_target) },
  { key: 'key_passes', label: 'PC', render: (r) => String(r.key_passes) },
  { key: 'pass_completion_pct', label: '%Pases', render: (r) => `${r.pass_completion_pct.toFixed(1)}%` },
  { key: 'tackles', label: 'Ent', render: (r) => String(r.tackles) },
  { key: 'cards', label: 'TA/TR', render: (r) => `${r.yellow_cards}/${r.red_cards}` },
]

interface SeasonStatsTableProps {
  rows: SeasonPlayerStats[]
}

/**
 * Season-aggregate stats table for `EquipoPage`'s Plantilla section.
 * Renders nothing when `rows` is empty — silent absence, not an error or
 * empty-state placeholder (design: row omission, never fabrication).
 * Rows are rendered in the order received — the API already orders by
 * `-minutes_played` (design D4), so no client-side sort is needed here.
 */
export function SeasonStatsTable({ rows }: SeasonStatsTableProps) {
  if (rows.length === 0) return null

  return (
    <div className="mt-14">
      <h2 className="mb-5 font-display text-sm font-semibold uppercase tracking-[0.08em] text-text-secondary">
        Temporada {rows[0].season}
      </h2>
      <div className="overflow-x-auto rounded-card border border-border-subtle bg-panel p-5">
        <table className="w-full text-left text-[13px]">
          <thead>
            <tr className="border-b border-border-subtle text-[11px] uppercase tracking-[0.04em] text-text-muted">
              <th className="py-2 pr-2 font-semibold">Jugador</th>
              {COLUMNS.map((column) => (
                <th key={column.key} className="py-2 pr-2 text-right font-semibold">
                  {column.label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.id} className="border-b border-border-subtle">
                <td className="py-2 pr-2 font-semibold">{row.player.short_name || row.player.name}</td>
                {COLUMNS.map((column) => (
                  <td key={column.key} className="py-2 pr-2 text-right">
                    {column.render(row)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}
