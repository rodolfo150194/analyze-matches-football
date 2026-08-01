import { POSITION_LABEL } from './selectors'
import type { SeasonPlayerStats } from './types'

interface StatColumn {
  key: string
  label: string
  group: string
  render: (row: SeasonPlayerStats) => string
}

/** Column groups render as a secondary header row (colspan), so the table
 * reads as General → Ataque → Pases → Defensa → Disciplina. Every value comes
 * from `PlayerSeasonStatsSerializer` — no fabricated fields. */
const GROUPS = ['General', 'Ataque', 'Pases', 'Defensa', 'Disciplina'] as const

const COLUMNS: StatColumn[] = [
  { key: 'matches_played', label: 'PJ', group: 'General', render: (r) => String(r.matches_played) },
  { key: 'starts', label: 'Tit', group: 'General', render: (r) => String(r.starts) },
  { key: 'minutes_played', label: 'Min', group: 'General', render: (r) => String(r.minutes_played) },
  { key: 'goals', label: 'G', group: 'Ataque', render: (r) => String(r.goals) },
  { key: 'assists', label: 'A', group: 'Ataque', render: (r) => String(r.assists) },
  { key: 'shots_total', label: 'T', group: 'Ataque', render: (r) => String(r.shots_total) },
  { key: 'shots_on_target', label: 'TP', group: 'Ataque', render: (r) => String(r.shots_on_target) },
  { key: 'shot_accuracy_pct', label: '%Tir', group: 'Ataque', render: (r) => `${r.shot_accuracy_pct.toFixed(1)}%` },
  { key: 'key_passes', label: 'PC', group: 'Ataque', render: (r) => String(r.key_passes) },
  { key: 'pass_completion_pct', label: '%Pases', group: 'Pases', render: (r) => `${r.pass_completion_pct.toFixed(1)}%` },
  { key: 'tackles', label: 'Ent', group: 'Defensa', render: (r) => String(r.tackles) },
  { key: 'interceptions', label: 'Int', group: 'Defensa', render: (r) => String(r.interceptions) },
  { key: 'dribbles_completed', label: 'Drib', group: 'Ataque', render: (r) => String(r.dribbles_completed) },
  { key: 'fouls_drawn', label: 'FR', group: 'Ataque', render: (r) => String(r.fouls_drawn) },
  { key: 'yellow_cards', label: 'TA', group: 'Disciplina', render: (r) => String(r.yellow_cards) },
  { key: 'red_cards', label: 'TR', group: 'Disciplina', render: (r) => String(r.red_cards) },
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
      <div className="mb-4 flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="font-display text-sm font-semibold uppercase tracking-[0.08em] text-text-secondary">
          Temporada {rows[0].season}
        </h2>
        <span className="text-[11px] text-text-muted">{rows.length} jugadores</span>
      </div>
      <div className="scrollbar-theme overflow-x-auto rounded-card border border-border-subtle bg-panel">
        <table className="w-full min-w-[860px] text-left text-[13px]">
          <thead>
            <tr className="border-b border-border-subtle">
              <th rowSpan={2} className="sticky left-0 bg-panel px-4 py-2.5 font-semibold">
                Jugador
              </th>
              {GROUPS.map((group) => (
                <th
                  key={group}
                  colSpan={COLUMNS.filter((column) => column.group === group).length}
                  className="px-3 py-2 text-center text-[11px] font-semibold uppercase tracking-[0.04em] text-text-muted"
                >
                  {group}
                </th>
              ))}
            </tr>
            <tr className="border-b border-border-subtle">
              {COLUMNS.map((column) => (
                <th key={column.key} className="px-3 py-2 text-right text-[11px] font-semibold uppercase tracking-[0.04em] text-text-muted">
                  {column.label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.id} className="group border-b border-border-subtle last:border-b-0 hover:bg-row-hover">
                <td className="sticky left-0 bg-panel px-4 py-2.5 group-hover:bg-row-hover">
                  <div className="whitespace-nowrap font-semibold">
                    {row.player.short_name || row.player.name}
                  </div>
                  <div className="text-[10px] uppercase tracking-[0.05em] text-text-muted">
                    {POSITION_LABEL[row.player.position] ?? row.player.position}
                  </div>
                </td>
                {COLUMNS.map((column) => (
                  <td key={column.key} className="px-3 py-2.5 text-right tabular-nums">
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
