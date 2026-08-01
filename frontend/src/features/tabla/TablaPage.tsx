import { useMemo, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { useLeaguesQuery, useMatchdaysQuery, useSeasonsQuery } from '../../api/leagues'
import { useStandingsQuery } from '../../api/standings'
import { TeamCrest } from '../../components/TeamCrest'
import { useMatchesQuery } from '../home/api'
import { statusLabel } from '../home/selectors'
import { isTopZone } from './selectors'
import type { StandingRow } from '../../api/types'
import type { MatchListItem } from '../home/types'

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
      className={`grid ${GRID_COLS} items-center gap-2 border-t border-border-subtle bg-panel-alt px-5 py-3.5 text-left transition-colors hover:bg-row-hover ${
        isTopZone(row.position) ? 'border-l-[3px] border-l-accent' : ''
      }`}
    >
      <span className="text-sm font-bold text-text-muted">{row.position}</span>
      <span className="flex min-w-0 items-center gap-2.5 text-sm font-semibold">
        <TeamCrest
          crestUrl={row.team.crest_url}
          name={row.team.name}
          className="h-5 w-5 shrink-0 bg-white text-[9px]"
          textColor="text-bg"
          decorative
        />
        <span className="truncate">{row.team.name}</span>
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

/** "Partidos" row: same status/score/teams layout as Home's live strip. */
function FixtureRow({ match }: { match: MatchListItem }) {
  const navigate = useNavigate()

  return (
    <button
      type="button"
      onClick={() => navigate(`/partido/${match.id}`)}
      aria-label={`Ver partido ${match.home_team.name} vs ${match.away_team.name}`}
      className="grid grid-cols-[70px_1fr_auto] items-center gap-4 bg-panel-alt px-6 py-4 text-left transition-colors hover:bg-row-hover"
    >
      <span className={`text-xs font-bold uppercase tracking-[0.04em] ${statusLabel(match).className}`}>
        {statusLabel(match).text}
      </span>
      <span className="flex flex-col gap-1.5">
        <span className="flex items-center justify-between gap-3 text-sm font-semibold">
          <span className="flex min-w-0 items-center gap-2">
            <TeamCrest
              crestUrl={match.home_team.crest_url}
              name={match.home_team.name}
              className="h-5 w-5 shrink-0 bg-white text-[9px]"
              textColor="text-bg"
              decorative
            />
            <span className="truncate">{match.home_team.name}</span>
          </span>
          <span className="font-display shrink-0">{match.home_score ?? '-'}</span>
        </span>
        <span className="flex items-center justify-between gap-3 text-sm font-semibold">
          <span className="flex min-w-0 items-center gap-2">
            <TeamCrest
              crestUrl={match.away_team.crest_url}
              name={match.away_team.name}
              className="h-5 w-5 shrink-0 bg-white text-[9px]"
              textColor="text-bg"
              decorative
            />
            <span className="truncate">{match.away_team.name}</span>
          </span>
          <span className="font-display shrink-0">{match.away_score ?? '-'}</span>
        </span>
      </span>
      <span className="whitespace-nowrap text-xs text-text-muted">
        {match.matchday !== null ? `J${match.matchday}` : ''}
      </span>
    </button>
  )
}

/** Jornada filter pill, mirroring the Tabs/TrendFilter pill pattern. */
function jornadaPillClasses(active: boolean): string {
  return `shrink-0 whitespace-nowrap rounded-pill border px-3 py-1.5 text-[11px] font-bold uppercase tracking-[0.04em] transition-colors ${
    active
      ? 'border-accent bg-accent text-bg'
      : 'border-border-subtle text-text-secondary hover:border-border-strong hover:text-text-primary'
  }`
}

export function TablaPage() {
  const { leagueId: leagueIdParam } = useParams<{ leagueId: string }>()
  const leagueId = leagueIdParam ? Number(leagueIdParam) : null
  const [seasonOverride, setSeasonOverride] = useState<number | null>(null)
  const [matchday, setMatchday] = useState<number | null>(null)

  const leaguesQuery = useLeaguesQuery()
  const leagues = useMemo(() => leaguesQuery.data?.results ?? [], [leaguesQuery.data])
  const league = leagues.find((l) => l.id === leagueId) ?? null

  const seasonsQuery = useSeasonsQuery(leagueId)
  const seasons = seasonsQuery.data ?? []

  // Prefer the user's explicit pick, then the competition's configured
  // current_season, then fall back to the newest season with match data —
  // a league missing current_season shouldn't dead-end if it has history.
  const season = seasonOverride ?? league?.current_season ?? seasons[0] ?? null

  const standingsQuery = useStandingsQuery(leagueId, season)

  const fixturesEnabled = leagueId !== null && season !== null

  const matchdaysQuery = useMatchdaysQuery(leagueId, season)
  const matchdays = matchdaysQuery.data ?? []

  const matchesQuery = useMatchesQuery({
    competition: leagueId ?? undefined,
    season: season ?? undefined,
    matchday: matchday ?? undefined,
    pageSize: 100,
    enabled: fixturesEnabled,
  })

  const isLoading =
    leaguesQuery.isLoading || seasonsQuery.isLoading || (season !== null && standingsQuery.isLoading)
  const isError = leaguesQuery.isError || seasonsQuery.isError || standingsQuery.isError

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
  const matches = matchesQuery.data?.results ?? []

  return (
    <div className="mx-auto w-full max-w-[90rem] px-6 py-10 sm:px-10 sm:py-14">
      {/* Header: crest + league name, season picker and current leader. */}
      <header className="mb-10">
        <div className="flex flex-wrap items-end justify-between gap-6">
          <div className="flex items-center gap-4">
            <TeamCrest
              crestUrl={league.logo_url}
              name={league.name}
              className="h-14 w-14 shrink-0 bg-white text-sm"
              padding="p-0"
              decorative
            />
            <div>
              <p className="mb-1 text-[11px] font-bold uppercase tracking-[0.18em] text-accent">
                Clasificación
              </p>
              <h1 className="font-display text-[40px] font-bold leading-none tracking-tight">
                {league.name}
              </h1>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-3">
            {rows.length > 0 && (
              <div className="flex items-center gap-2.5 rounded-pill border border-border-strong bg-panel px-4 py-2.5">
                <span className="text-[10px] font-bold uppercase tracking-[0.14em] text-text-muted">
                  Líder
                </span>
                <span className="max-w-36 truncate text-sm font-bold">{rows[0].team.name}</span>
                <span className="font-display text-sm font-bold text-accent">
                  {rows[0].points} pts
                </span>
              </div>
            )}

            {seasons.length > 0 && (
              <select
                aria-label="Temporada"
                value={season ?? ''}
                onChange={(e) => setSeasonOverride(Number(e.target.value))}
                className="rounded-pill border border-border-strong bg-panel px-4 py-2.5 text-sm text-text-primary outline-none"
              >
                {seasons.map((s) => (
                  <option key={s} value={s}>
                    Temporada {s}
                  </option>
                ))}
              </select>
            )}
          </div>
        </div>
      </header>

      <div className="grid items-start gap-10 xl:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)]">
        <section className="min-w-0">
          <div className="mb-5 flex items-baseline justify-between">
            <h2 className="font-display text-sm font-semibold uppercase tracking-[0.08em] text-text-secondary">
              Tabla
            </h2>
            <span className="text-xs text-text-muted">{rows.length} equipos</span>
          </div>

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
                {rows.map((row) => (
                  <StandingsRow key={row.team_id} row={row} />
                ))}
              </div>

              <div className="mt-5 flex items-center gap-2 text-[11px] text-text-muted">
                <span className="h-2.5 w-2.5 rounded-sm bg-accent" />
                Zona de Champions League
              </div>
            </>
          )}
        </section>

        <section className="min-w-0 xl:sticky xl:top-24">
          <div className="mb-5 flex items-baseline justify-between">
            <h2 className="font-display text-sm font-semibold uppercase tracking-[0.08em] text-text-secondary">
              Partidos
            </h2>
            <span className="text-xs text-text-muted">
              {matchday !== null ? `Jornada ${matchday}` : 'Todas las jornadas'}
            </span>
          </div>

          {matchdays.length > 0 && (
            <div
              role="group"
              aria-label="Jornada"
              className="scrollbar-theme -mx-1 mb-5 flex gap-2 overflow-x-auto px-1 pb-1"
            >
              <button
                type="button"
                aria-pressed={matchday === null}
                onClick={() => setMatchday(null)}
                className={jornadaPillClasses(matchday === null)}
              >
                Todas
              </button>
              {matchdays.map((md) => (
                <button
                  key={md}
                  type="button"
                  aria-pressed={matchday === md}
                  onClick={() => setMatchday(md)}
                  className={jornadaPillClasses(matchday === md)}
                >
                  J{md}
                </button>
              ))}
            </div>
          )}

          {matchesQuery.isLoading && <p className="text-sm text-text-secondary">Cargando partidos…</p>}
          {matchesQuery.isError && <p className="text-sm text-loss">No se pudieron cargar los partidos.</p>}
          {matchesQuery.isSuccess && matches.length === 0 && (
            <p className="text-sm text-text-secondary">No hay partidos para esta selección.</p>
          )}
          {matchesQuery.isSuccess && matches.length > 0 && (
            <div className="flex flex-col gap-px overflow-hidden rounded-card border border-border-subtle bg-border-subtle">
              {matches.map((match) => (
                <FixtureRow key={match.id} match={match} />
              ))}
            </div>
          )}
        </section>
      </div>
    </div>
  )
}
