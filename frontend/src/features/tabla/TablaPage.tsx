import { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { useLeaguesQuery, useMatchdaysQuery, useSeasonsQuery } from '../../api/leagues'
import { useStandingsQuery } from '../../api/standings'
import { TeamCrest } from '../../components/TeamCrest'
import { useMatchesQuery } from '../home/api'
import { groupCompetitionsByCountry, statusLabel } from '../home/selectors'
import { StandingsTable } from './StandingsTable'
import type { MatchListItem } from '../home/types'

/** The jornada that corresponds to today: the matchday of the next match to
 * be played (earliest kickoff still ahead). Falls back to the most recent
 * finished match when the season is over, and to null when no match carries
 * a matchday. */
function findCurrentMatchday(matches: MatchListItem[], now: Date): number | null {
  // "Current" = the jornada of the next match to be played; a match already
  // in play (kickoff passed) also counts so a live jornada doesn't jump to
  // the next one.
  const upcoming = matches
    .filter(
      (m) =>
        m.matchday !== null &&
        m.status !== 'CANCELLED' &&
        (m.status === 'IN_PLAY' || (m.status !== 'FINISHED' && new Date(m.utc_date) >= now)),
    )
    .sort((a, b) => +new Date(a.utc_date) - +new Date(b.utc_date))
  if (upcoming.length > 0) return upcoming[0].matchday

  const finished = matches
    .filter((m) => m.matchday !== null && m.status === 'FINISHED')
    .sort((a, b) => +new Date(b.utc_date) - +new Date(a.utc_date))
  if (finished.length > 0) return finished[0].matchday

  return null
}

/** "Partidos" row: same status/score/teams layout as Home's live strip. */
function FixtureRow({ match }: { match: MatchListItem }) {
  const navigate = useNavigate()

  return (
    <button
      type="button"
      onClick={() => navigate(`/partido/${match.id}`)}
      aria-label={`Ver partido ${match.home_team.name} vs ${match.away_team.name}`}
      className="grid w-full grid-cols-[70px_1fr_auto] items-center gap-4 bg-panel-alt px-6 py-4 text-left transition-colors hover:bg-row-hover"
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
              className="h-7 w-7 "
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
              className="h-7 w-7"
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

export function TablaPage() {
  const { leagueId: leagueIdParam } = useParams<{ leagueId: string }>()
  const leagueId = leagueIdParam ? Number(leagueIdParam) : null
  const [seasonOverride, setSeasonOverride] = useState<number | null>(null)
  const [matchday, setMatchday] = useState<number | null>(null)
  const matchdayInitialized = useRef(false)

  const navigate = useNavigate()
  const leaguesQuery = useLeaguesQuery()
  const leagues = useMemo(() => leaguesQuery.data?.results ?? [], [leaguesQuery.data])
  const league = leagues.find((l) => l.id === leagueId) ?? null
  const competitionGroups = useMemo(() => groupCompetitionsByCountry(leagues), [leagues])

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
    pageSize: 1000,
    enabled: fixturesEnabled,
  })

  // All season fixtures are fetched once so the jornada filter is applied
  // client-side and the "current" jornada can be derived from kickoff dates.
  const allFixtures = matchesQuery.data?.results ?? []

  // Preselect the jornada that corresponds to today's date (the next jornada
  // with matches still to be played) once the fixtures load, and re-derive it
  // whenever the competition or season changes.
  useEffect(() => {
    matchdayInitialized.current = false
    setMatchday(null)
  }, [leagueId, season])

  // Switching competition via the filter must not carry over a season picked
  // for the previous league (that season may not exist for the new one).
  useEffect(() => {
    setSeasonOverride(null)
  }, [leagueId])

  useEffect(() => {
    if (matchdayInitialized.current || matchesQuery.isLoading) return
    const current = findCurrentMatchday(allFixtures, new Date())
    if (current !== null && matchdays.includes(current)) {
      setMatchday(current)
    }
    matchdayInitialized.current = true
  }, [allFixtures, matchdays, matchesQuery.isLoading])

  const filteredFixtures = useMemo(
    () =>
      allFixtures
        .filter((m) => m.matchday === matchday)
        .sort((a, b) => +new Date(a.utc_date) - +new Date(b.utc_date)),
    [allFixtures, matchday],
  )

  // Grouping used for the "Todas las jornadas" view: one card per jornada,
  // ascending, with matchday-less matches at the end.
  const fixturesByMatchday = useMemo(() => {
    const groups = new Map<number, MatchListItem[]>()
    const orphans: MatchListItem[] = []
    for (const m of allFixtures) {
      if (m.matchday === null) {
        orphans.push(m)
        continue
      }
      const group = groups.get(m.matchday)
      if (group) group.push(m)
      else groups.set(m.matchday, [m])
    }
    const byDate = (a: MatchListItem, b: MatchListItem) =>
      +new Date(a.utc_date) - +new Date(b.utc_date)
    orphans.sort(byDate)
    for (const group of groups.values()) group.sort(byDate)
    const entries: Array<[number | null, MatchListItem[]]> = [...groups.entries()].sort(
      ([a], [b]) => a - b,
    )
    if (orphans.length > 0) entries.push([null, orphans])
    return entries
  }, [allFixtures])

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

            {competitionGroups.length > 0 && (
              <select
                aria-label="Competición"
                value={leagueId ?? ''}
                onChange={(e) => navigate(`/tabla/${e.target.value}`)}
                className="rounded-pill border border-border-strong bg-panel px-4 py-2.5 text-sm text-text-primary outline-none"
              >
                {competitionGroups.map((group) => (
                  <optgroup key={group.country} label={group.country}>
                    {group.competitions.map((competition) => (
                      <option key={competition.id} value={competition.id}>
                        {competition.name}
                      </option>
                    ))}
                  </optgroup>
                ))}
              </select>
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
            <StandingsTable rows={rows} />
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
            <div className="mb-5 flex items-center gap-3">
              <label
                htmlFor="jornada-select"
                className="shrink-0 text-[11px] font-bold uppercase tracking-[0.04em] text-text-muted"
              >
                Jornada
              </label>
              <select
                id="jornada-select"
                aria-label="Jornada"
                value={matchday ?? ''}
                onChange={(e) =>
                  setMatchday(e.target.value === '' ? null : Number(e.target.value))
                }
                className="w-full rounded-pill border border-border-strong bg-panel px-4 py-2.5 text-sm text-text-primary outline-none"
              >
                <option value="">Todas las jornadas</option>
                {matchdays.map((md) => (
                  <option key={md} value={md}>
                    Jornada {md}
                  </option>
                ))}
              </select>
            </div>
          )}

          {matchesQuery.isLoading && <p className="text-sm text-text-secondary">Cargando partidos…</p>}
          {matchesQuery.isError && <p className="text-sm text-loss">No se pudieron cargar los partidos.</p>}
          {matchesQuery.isSuccess && allFixtures.length === 0 && (
            <p className="text-sm text-text-secondary">No hay partidos para esta selección.</p>
          )}
          {matchesQuery.isSuccess &&
            allFixtures.length > 0 &&
            (matchday !== null ? (
              filteredFixtures.length === 0 ? (
                <p className="text-sm text-text-secondary">
                  No hay partidos en esta jornada.
                </p>
              ) : (
                <div className="overflow-x-auto rounded-card border border-border-subtle">
                  <div className="flex min-w-[380px] flex-col gap-px bg-border-subtle">
                    {filteredFixtures.map((match) => (
                      <FixtureRow key={match.id} match={match} />
                    ))}
                  </div>
                </div>
              )
            ) : (
              <div className="flex flex-col gap-5">
                {fixturesByMatchday.map(([md, group]) => (
                  <div key={md ?? 'sin-jornada'}>
                    <h3 className="mb-2 px-1 text-[11px] font-bold uppercase tracking-[0.08em] text-text-muted">
                      {md !== null ? `Jornada ${md}` : 'Sin jornada'}
                    </h3>
                    <div className="overflow-x-auto rounded-card border border-border-subtle">
                      <div className="flex min-w-[380px] flex-col gap-px bg-border-subtle">
                        {group.map((match) => (
                          <FixtureRow key={match.id} match={match} />
                        ))}
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            ))}
        </section>
      </div>
    </div>
  )
}
