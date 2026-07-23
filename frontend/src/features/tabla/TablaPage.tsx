import { useMemo, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { useLeaguesQuery } from '../../api/leagues'
import { useStandingsQuery } from '../../api/standings'
import { filterStandingsBySearch, isTopZone } from './selectors'
import type { StandingRow } from '../../api/types'

const GRID_COLS = 'grid-cols-[36px_1fr_44px_36px_36px_36px_50px_50px_80px]'

function formatGoalDifference(value: number): string {
  return value > 0 ? `+${value}` : `${value}`
}

function StandingsRow({ row }: { row: StandingRow }) {
  const navigate = useNavigate()

  return (
    <button
      type="button"
      onClick={() => navigate(`/equipo/${row.team_id}`)}
      aria-label={`Ver equipo ${row.team.name}`}
      className={`grid ${GRID_COLS} items-center gap-2 border-t border-border-subtle bg-panel-alt px-5 py-3.5 text-left hover:bg-row-hover ${
        isTopZone(row.position) ? 'border-l-[3px] border-l-accent' : ''
      }`}
    >
      <span className="text-sm font-bold text-text-muted">{row.position}</span>
      <span className="text-sm font-semibold">{row.team.name}</span>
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

export function TablaPage() {
  const { leagueId: leagueIdParam } = useParams<{ leagueId: string }>()
  const leagueId = leagueIdParam ? Number(leagueIdParam) : null
  const [search, setSearch] = useState('')

  const leaguesQuery = useLeaguesQuery()
  const leagues = useMemo(() => leaguesQuery.data?.results ?? [], [leaguesQuery.data])
  const league = leagues.find((l) => l.id === leagueId) ?? null
  const season = league?.current_season ?? null

  const standingsQuery = useStandingsQuery(leagueId, season)

  const isLoading = leaguesQuery.isLoading || (season !== null && standingsQuery.isLoading)
  const isError = leaguesQuery.isError || standingsQuery.isError

  if (isLoading) {
    return (
      <div className="mx-auto max-w-6xl px-6 py-14 sm:px-10">
        <p className="text-sm text-text-secondary">Cargando tabla…</p>
      </div>
    )
  }

  if (isError) {
    return (
      <div className="mx-auto max-w-6xl px-6 py-14 sm:px-10">
        <p className="text-sm text-loss">No se pudo cargar la tabla.</p>
      </div>
    )
  }

  if (league === null) {
    return (
      <div className="mx-auto max-w-6xl px-6 py-14 sm:px-10">
        <p className="text-sm text-text-secondary">Competición no encontrada.</p>
      </div>
    )
  }

  if (season === null) {
    return (
      <div className="mx-auto max-w-6xl px-6 py-10 sm:px-10 sm:py-14">
        <h1 className="font-display text-[32px] font-bold tracking-tight">{league.name}</h1>
        <p className="mt-6 text-sm text-text-secondary">
          Esta competición no tiene una temporada configurada.
        </p>
      </div>
    )
  }

  const rows = standingsQuery.data ?? []
  const filteredRows = filterStandingsBySearch(rows, search)

  return (
    <div className="mx-auto max-w-6xl px-6 py-10 sm:px-10 sm:py-14">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-4">
        <h1 className="font-display text-[32px] font-bold tracking-tight">{league.name}</h1>
        <input
          type="text"
          placeholder="Buscar equipo..."
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          className="w-56 rounded-pill border border-border-strong bg-panel px-4 py-2.5 text-sm text-text-primary outline-none"
        />
      </div>
      <p className="mb-8 text-sm text-text-muted">Temporada {season}</p>

      {rows.length === 0 ? (
        <p className="text-sm text-text-secondary">Todavía no hay tabla de posiciones.</p>
      ) : (
        <>
          <div className="overflow-hidden rounded-card border border-border-subtle">
            <div
              className={`grid ${GRID_COLS} gap-2 bg-panel px-5 py-3.5 text-[11px] font-bold uppercase tracking-[0.04em] text-text-muted`}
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
            {filteredRows.map((row) => (
              <StandingsRow key={row.team_id} row={row} />
            ))}
          </div>

          <div className="mt-5 flex items-center gap-2 text-[11px] text-text-muted">
            <span className="h-2.5 w-2.5 rounded-sm bg-accent" />
            Zona de Champions League
          </div>
        </>
      )}
    </div>
  )
}
