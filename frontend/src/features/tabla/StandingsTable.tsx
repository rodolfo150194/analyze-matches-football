import { useNavigate } from 'react-router-dom'
import { TeamCrest } from '../../components/TeamCrest'
import { isTopZone } from './selectors'
import type { StandingRow } from '../../api/types'

const GRID_COLS = 'grid-cols-[36px_1fr_44px_36px_36px_36px_50px_50px_80px]'

function formatGoalDifference(value: number): string {
  return value > 0 ? `+${value}` : `${value}`
}

function StandingsRow({ row, highlighted }: { row: StandingRow; highlighted: boolean }) {
  const navigate = useNavigate()

  return (
    <button
      type="button"
      onClick={() => navigate(`/equipo/${row.team_id}`)}
      aria-label={`Ver equipo ${row.team.name}`}
      aria-current={highlighted ? 'true' : undefined}
      className={`grid w-full ${GRID_COLS} items-center gap-2 border-l-[3px] border-t border-border-subtle px-5 py-3.5 text-left transition-colors hover:bg-row-hover ${
        isTopZone(row.position) ? 'border-l-accent' : 'border-l-transparent'
      } ${highlighted ? 'bg-accent/10 ring-1 ring-inset ring-accent/50' : 'bg-panel-alt'}`}
    >
      <span className={`text-sm font-bold ${highlighted ? 'text-accent' : 'text-text-muted'}`}>
        {row.position}
      </span>
      <span className="flex min-w-0 items-center gap-2.5 text-sm font-semibold">
        <TeamCrest
          crestUrl={row.team.crest_url}
          name={row.team.name}
          className="h-10 w-10"
          textColor="text-bg"
          decorative
        />
        <span className={`truncate ${highlighted ? 'text-accent' : ''}`}>{row.team.name}</span>
        {highlighted && (
          <span className="shrink-0 rounded-pill bg-accent px-1.5 py-0.5 text-[9px] font-bold uppercase tracking-[0.06em] text-bg">
            Este equipo
          </span>
        )}
      </span>
      <span className="text-center text-sm text-text-secondary">{row.played}</span>
      <span className="text-center text-sm text-text-secondary">{row.won}</span>
      <span className="text-center text-sm text-text-secondary">{row.drawn}</span>
      <span className="text-center text-sm text-text-secondary">{row.lost}</span>
      <span className="text-center text-sm font-semibold">
        {formatGoalDifference(row.goal_difference)}
      </span>
      <span className="text-center font-display text-[15px] font-bold text-accent">
        {row.points}
      </span>
      {/* "Forma" has no data source in the standings response (only the
          team-profile endpoint derives form, and Equipo isn't built yet) —
          shown as "N/D" rather than fabricated, same precedent as Home's
          Posesión/Tiros quick stats. */}
      <span className="text-sm text-text-muted">N/D</span>
    </button>
  )
}

/** Standings table shared by Tabla (full page) and Equipo (the team's own
 * league table). `highlightTeamId` accents that team's row (used on the team
 * profile so the visitor can spot the team at a glance). */
export function StandingsTable({
  rows,
  highlightTeamId = null,
}: {
  rows: StandingRow[]
  highlightTeamId?: number | null
}) {
  return (
    <>
      <div className="overflow-x-auto rounded-card border border-border-subtle">
        <div className="min-w-[520px]">
          <div
            className={`grid ${GRID_COLS} gap-2 border-l-[3px] border-l-transparent bg-panel px-5 py-3.5 text-[11px] font-bold uppercase tracking-[0.04em] text-text-muted`}
          >
            <span>#</span>
            <span>Equipo</span>
            <span className="text-center">PJ</span>
            <span className="text-center">G</span>
            <span className="text-center">E</span>
            <span className="text-center">P</span>
            <span className="text-center">DG</span>
            <span className="text-center">Pts</span>
            <span>Forma</span>
          </div>
          {rows.map((row) => (
            <StandingsRow
              key={row.team_id}
              row={row}
              highlighted={row.team_id === highlightTeamId}
            />
          ))}
        </div>
      </div>

      <div className="mt-5 flex items-center gap-2 text-[11px] text-text-muted">
        <span className="h-2.5 w-2.5 rounded-sm bg-accent" />
        Zona de Champions League
      </div>
    </>
  )
}
