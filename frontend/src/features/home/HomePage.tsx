import { useMemo } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useSelectedLeague } from '../../app/selected-league-context'
import { useLeaguesQuery } from '../../api/leagues'
import { useStandingsQuery } from '../../api/standings'
import { useMatchDetailQuery, useMatchesQuery } from './api'
import { selectFeaturedMatch, selectLiveMatches, topStandingsRows } from './selectors'
import type { MatchListItem } from './types'

function statusLabel(match: MatchListItem): { text: string; className: string } {
  switch (match.status) {
    case 'IN_PLAY':
      return { text: 'EN VIVO', className: 'text-accent' }
    case 'FINISHED':
      return { text: 'FINALIZADO', className: 'text-text-secondary' }
    case 'POSTPONED':
      return { text: 'APLAZADO', className: 'text-text-secondary' }
    case 'CANCELLED':
      return { text: 'CANCELADO', className: 'text-loss' }
    case 'SCHEDULED':
    default:
      return {
        text: new Date(match.utc_date).toLocaleTimeString('es-ES', {
          hour: '2-digit',
          minute: '2-digit',
        }),
        className: 'text-info',
      }
  }
}

function initials(name: string): string {
  return name
    .split(' ')
    .filter(Boolean)
    .map((word) => word[0])
    .join('')
    .slice(0, 3)
    .toUpperCase()
}

function scoreLabel(match: MatchListItem): string {
  if (match.home_score === null || match.away_score === null) return 'vs'
  return `${match.home_score} – ${match.away_score}`
}

function QuickStat({ label, value }: { label: string; value: string }) {
  return (
    <div className="text-center">
      <div className="mb-1 text-[11px] uppercase tracking-[0.06em] text-text-secondary">{label}</div>
      <div className="font-display text-base font-semibold">{value}</div>
    </div>
  )
}

export function HomePage() {
  const navigate = useNavigate()
  const { selectedLeagueId } = useSelectedLeague()

  const leaguesQuery = useLeaguesQuery()
  const inPlayQuery = useMatchesQuery('IN_PLAY')
  const finishedQuery = useMatchesQuery('FINISHED')

  const leagues = useMemo(() => leaguesQuery.data?.results ?? [], [leaguesQuery.data])
  const leagueNameById = useMemo(
    () => new Map(leagues.map((league) => [league.id, league.name])),
    [leagues],
  )

  // No league selected yet in the header Context: default to the first
  // league from the API rather than leaving the standings panel empty.
  const effectiveLeagueId = selectedLeagueId ?? leagues[0]?.id ?? null
  const effectiveLeague = leagues.find((league) => league.id === effectiveLeagueId) ?? null
  const season = effectiveLeague?.current_season ?? null

  const standingsQuery = useStandingsQuery(effectiveLeagueId, season)

  const matches = [...(inPlayQuery.data?.results ?? []), ...(finishedQuery.data?.results ?? [])]
  const featuredMatch = selectFeaturedMatch(matches)
  const liveMatches = selectLiveMatches(matches, featuredMatch?.id ?? null)

  // Split xG is derivable from the detail endpoint's aggregate xg_total /
  // xg_difference. Posesión and Tiros have no equivalent field anywhere in
  // the API (list or detail) — shown as "N/D" rather than fabricated.
  const featuredDetailQuery = useMatchDetailQuery(featuredMatch?.id ?? null)
  const detail = featuredDetailQuery.data
  let xgLabel = 'N/D'
  if (detail && detail.xg_total !== null && detail.xg_difference !== null) {
    const xgHome = (detail.xg_total + detail.xg_difference) / 2
    const xgAway = (detail.xg_total - detail.xg_difference) / 2
    xgLabel = `${xgHome.toFixed(1)} – ${xgAway.toFixed(1)}`
  }

  const isLoading = inPlayQuery.isLoading || finishedQuery.isLoading || leaguesQuery.isLoading
  const isError = inPlayQuery.isError || finishedQuery.isError || leaguesQuery.isError

  if (isLoading) {
    return (
      <div className="mx-auto max-w-6xl px-6 py-14 sm:px-10">
        <p className="text-sm text-text-secondary">Cargando partidos…</p>
      </div>
    )
  }

  if (isError) {
    return (
      <div className="mx-auto max-w-6xl px-6 py-14 sm:px-10">
        <p className="text-sm text-loss">
          No se pudieron cargar los datos de inicio. Intentá recargar la página.
        </p>
      </div>
    )
  }

  return (
    <div className="mx-auto max-w-6xl px-6 py-10 sm:px-10 sm:py-14">
      <h2 className="mb-6 font-display text-sm font-semibold uppercase tracking-[0.08em] text-text-secondary">
        Partido destacado
      </h2>

      {featuredMatch ? (
        <button
          type="button"
          onClick={() => navigate(`/partido/${featuredMatch.id}`)}
          aria-label={`Ver partido ${featuredMatch.home_team.name} vs ${featuredMatch.away_team.name}`}
          className="mb-16 w-full rounded-card border border-border-strong bg-panel p-11 text-left"
        >
          <div className="mb-7 flex items-center gap-3">
            <span
              className={`text-xs font-bold uppercase tracking-[0.08em] ${statusLabel(featuredMatch).className}`}
            >
              {statusLabel(featuredMatch).text}
            </span>
            <span className="h-1 w-1 rounded-full bg-draw" />
            <span className="text-xs font-semibold text-text-secondary">
              {leagueNameById.get(featuredMatch.competition_id) ?? ''}
            </span>
          </div>

          <div className="grid grid-cols-[1fr_auto_1fr] items-center gap-8">
            <div className="flex items-center justify-end gap-5 text-right">
              <span className="font-display text-2xl font-semibold">
                {featuredMatch.home_team.name}
              </span>
              <span className="flex h-14 w-14 shrink-0 items-center justify-center rounded-full border border-border-strong bg-bg font-display text-lg font-bold text-accent">
                {initials(featuredMatch.home_team.name)}
              </span>
            </div>
            <div className="whitespace-nowrap font-display text-5xl font-bold tracking-tight">
              {scoreLabel(featuredMatch)}
            </div>
            <div className="flex items-center gap-5">
              <span className="flex h-14 w-14 shrink-0 items-center justify-center rounded-full border border-border-strong bg-bg font-display text-lg font-bold text-accent">
                {initials(featuredMatch.away_team.name)}
              </span>
              <span className="font-display text-2xl font-semibold">
                {featuredMatch.away_team.name}
              </span>
            </div>
          </div>

          <div className="mt-8 flex justify-center gap-10 border-t border-border-subtle pt-7">
            <QuickStat label="xG" value={xgLabel} />
            <QuickStat label="Posesión" value="N/D" />
            <QuickStat label="Tiros" value="N/D" />
          </div>
        </button>
      ) : (
        <p className="mb-16 text-sm text-text-secondary">No hay partidos para destacar todavía.</p>
      )}

      <div className="grid items-start gap-14 lg:grid-cols-[1.5fr_1fr]">
        <section>
          <h2 className="mb-5 font-display text-sm font-semibold uppercase tracking-[0.08em] text-text-secondary">
            Resultados en vivo
          </h2>
          {liveMatches.length === 0 ? (
            <p className="text-sm text-text-secondary">No hay más partidos para mostrar.</p>
          ) : (
            <div className="flex flex-col gap-px overflow-hidden rounded-card border border-border-subtle bg-border-subtle">
              {liveMatches.map((match) => (
                <button
                  key={match.id}
                  type="button"
                  onClick={() => navigate(`/partido/${match.id}`)}
                  aria-label={`Ver partido ${match.home_team.name} vs ${match.away_team.name}`}
                  className="grid grid-cols-[70px_1fr_auto] items-center gap-4 bg-panel-alt px-6 py-4 text-left hover:bg-row-hover"
                >
                  <span
                    className={`text-xs font-bold uppercase tracking-[0.04em] ${statusLabel(match).className}`}
                  >
                    {statusLabel(match).text}
                  </span>
                  <span className="flex flex-col gap-1.5">
                    <span className="flex justify-between text-sm font-semibold">
                      <span>{match.home_team.name}</span>
                      <span className="font-display">{match.home_score ?? '-'}</span>
                    </span>
                    <span className="flex justify-between text-sm font-semibold">
                      <span>{match.away_team.name}</span>
                      <span className="font-display">{match.away_score ?? '-'}</span>
                    </span>
                  </span>
                  <span className="whitespace-nowrap text-xs text-text-muted">
                    {leagueNameById.get(match.competition_id) ?? ''}
                  </span>
                </button>
              ))}
            </div>
          )}
        </section>

        <section>
          <div className="mb-5 flex items-baseline justify-between">
            <h2 className="font-display text-sm font-semibold uppercase tracking-[0.08em] text-text-secondary">
              {effectiveLeague?.name ?? 'Tabla'}
            </h2>
            {effectiveLeagueId !== null && (
              <Link to={`/tabla/${effectiveLeagueId}`} className="text-xs font-bold text-accent">
                Ver todo &rarr;
              </Link>
            )}
          </div>

          {effectiveLeagueId === null && (
            <p className="text-sm text-text-secondary">No hay competiciones disponibles.</p>
          )}
          {effectiveLeagueId !== null && season === null && (
            <p className="text-sm text-text-secondary">
              Esta competición no tiene una temporada configurada.
            </p>
          )}
          {standingsQuery.isLoading && (
            <p className="text-sm text-text-secondary">Cargando tabla…</p>
          )}
          {standingsQuery.isError && (
            <p className="text-sm text-loss">No se pudo cargar la tabla.</p>
          )}
          {standingsQuery.data && standingsQuery.data.length === 0 && (
            <p className="text-sm text-text-secondary">Todavía no hay tabla de posiciones.</p>
          )}
          {standingsQuery.data && standingsQuery.data.length > 0 && (
            <div className="overflow-hidden rounded-card border border-border-subtle">
              {topStandingsRows(standingsQuery.data).map((row) => (
                <button
                  key={row.team_id}
                  type="button"
                  onClick={() => navigate(`/equipo/${row.team_id}`)}
                  aria-label={`Ver equipo ${row.team.name}`}
                  className="flex w-full items-center gap-3 border-b border-border-subtle bg-panel-alt px-4 py-3 text-left last:border-b-0 hover:bg-row-hover"
                >
                  <span className="w-5 text-sm font-bold text-text-muted">{row.position}</span>
                  <span className="flex-1 text-sm font-semibold">{row.team.name}</span>
                  <span className="font-display text-sm font-bold text-accent">{row.points}</span>
                </button>
              ))}
            </div>
          )}
        </section>
      </div>
    </div>
  )
}
