import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { ApiError } from '../../api/client'
import { getInitials } from '../../components/initials'
import { TeamCrest } from '../../components/TeamCrest'
import { useTeamPlayerStatsQuery, useTeamProfileQuery } from './api'
import { formSquares, xgTrendBars } from './selectors'
import { SeasonStatsTable } from './SeasonStatsTable'
import type { SquadPlayer, TeamCoach } from './types'

const POSITION_LABEL: Record<string, string> = {
  GK: 'Arquero',
  DF: 'Defensor',
  MF: 'Mediocampista',
  FW: 'Delantero',
}

function PlayerCard({ player }: { player: SquadPlayer }) {
  const [failed, setFailed] = useState(false)
  const showPhoto = player.photo !== null && !failed

  return (
    <div className="flex items-center gap-3 rounded-card border border-border-subtle bg-panel-alt p-3">
      <span className="flex h-11 w-11 shrink-0 items-center justify-center overflow-hidden rounded-full border border-border-strong bg-panel font-display text-xs font-bold text-accent">
        {showPhoto ? (
          <img
            src={player.photo ?? undefined}
            alt={player.name}
            className="h-full w-full object-cover"
            onError={() => setFailed(true)}
          />
        ) : (
          getInitials(player.name)
        )}
      </span>
      <div className="min-w-0">
        <div className="truncate text-sm font-semibold">{player.short_name || player.name}</div>
        <div className="text-[11px] text-text-muted">{POSITION_LABEL[player.position] ?? player.position}</div>
      </div>
    </div>
  )
}

function StatCard({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-card border border-border-subtle bg-panel p-5">
      <div className="mb-2 text-[11px] uppercase tracking-[0.05em] text-text-muted">{label}</div>
      <div className="font-display text-2xl font-bold">{value}</div>
    </div>
  )
}

function VenueField({ label, value }: { label: string; value: string | null }) {
  return (
    <div>
      <div className="mb-1 text-[11px] uppercase tracking-[0.05em] text-text-muted">{label}</div>
      <div className="text-sm font-semibold">{value ?? 'N/D'}</div>
    </div>
  )
}

function CoachBlock({ coach }: { coach: TeamCoach | null }) {
  const [failed, setFailed] = useState(false)
  const showPhoto = coach?.photo !== null && coach?.photo !== undefined && !failed

  return (
    <div className="mt-14">
      <h2 className="mb-5 font-display text-sm font-semibold uppercase tracking-[0.08em] text-text-secondary">
        Entrenador
      </h2>
      {coach === null ? (
        <p className="text-sm text-text-secondary">Sin datos de entrenador</p>
      ) : (
        <div className="flex items-center gap-4 rounded-card border border-border-subtle bg-panel p-5">
          <span className="flex h-14 w-14 shrink-0 items-center justify-center overflow-hidden rounded-full border border-border-strong bg-panel-alt font-display text-sm font-bold text-accent">
            {showPhoto ? (
              <img
                src={coach.photo ?? undefined}
                alt={coach.name}
                className="h-full w-full object-cover"
                onError={() => setFailed(true)}
              />
            ) : (
              getInitials(coach.name)
            )}
          </span>
          <div>
            <div className="text-sm font-semibold">{coach.name}</div>
            <div className="text-[11px] text-text-muted">
              {coach.nationality ?? 'N/D'}
              {coach.tenure_start_date && ` · desde ${coach.tenure_start_date}`}
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

function VenueImage({ src, alt }: { src: string | null; alt: string }) {
  const [failed, setFailed] = useState(false)
  const showImage = src !== null && !failed

  return (
    <div className="flex min-h-[140px] items-center justify-center overflow-hidden rounded-card bg-panel-alt">
      {showImage ? (
        <img
          src={src}
          alt={alt}
          className="h-full w-full object-cover"
          onError={() => setFailed(true)}
        />
      ) : (
        <span className="text-[11px] text-text-muted">Sin imagen</span>
      )}
    </div>
  )
}

export function EquipoPage() {
  const navigate = useNavigate()
  const { teamId: teamIdParam } = useParams<{ teamId: string }>()
  const teamId = teamIdParam ? Number(teamIdParam) : null

  const teamQuery = useTeamProfileQuery(teamId)
  const playerStatsQuery = useTeamPlayerStatsQuery(teamId)

  if (teamQuery.isLoading) {
    return (
      <div className="mx-auto max-w-5xl px-6 py-14 sm:px-10">
        <p className="text-sm text-text-secondary">Cargando equipo…</p>
      </div>
    )
  }

  if (teamQuery.isError) {
    const notFound = teamQuery.error instanceof ApiError && teamQuery.error.status === 404
    return (
      <div className="mx-auto max-w-5xl px-6 py-14 sm:px-10">
        <p className="text-sm text-loss">
          {notFound ? 'Equipo no encontrado.' : 'No se pudo cargar el equipo.'}
        </p>
      </div>
    )
  }

  const team = teamQuery.data
  if (!team) return null

  const stats = team.team_stats
  const bars = xgTrendBars(team.xg_trend)
  const squares = formSquares(team.form)

  return (
    <div className="mx-auto max-w-5xl px-6 py-10 sm:px-10 sm:py-14">
      {/* No leagueId/position/points are returned by `/api/teams/:id/` (only
          id/name/short_name/tla/crest_url/team_stats/form/xg_trend/upcoming_fixtures
          — see TeamProfileSerializer), so the design's "back to table" link
          and "League · Posición N · Pts pts" header line can't be built
          honestly without fabricating data. Browser-history back covers the
          "return to wherever I came from" intent without inventing a
          league id, and the position/points line is omitted entirely —
          same honesty precedent as Tabla's omitted "Jornada" subtitle. */}
      <button
        type="button"
        onClick={() => navigate(-1)}
        className="mb-6 text-sm text-text-secondary"
      >
        &larr; Volver
      </button>

      <div className="mb-10 flex items-center gap-6">
        <TeamCrest crestUrl={team.crest_url} name={team.name} className="h-[84px] w-[84px] bg-panel text-2xl" />
        <h1 className="font-display text-[34px] font-bold tracking-tight">{team.name}</h1>
      </div>

      <div className="mb-12 grid grid-cols-2 gap-4 sm:grid-cols-4">
        <StatCard label="xG a favor" value={stats ? stats.avg_xg_for.toFixed(2) : 'N/D'} />
        <StatCard label="xG en contra" value={stats ? stats.avg_xg_against.toFixed(2) : 'N/D'} />
        {/* Posesión/Ataque have no backing field anywhere in `TeamStats` —
            N/D rather than fabricated, regardless of whether team_stats
            itself resolved (same precedent as Home's Posesión/Tiros). */}
        <StatCard label="Posesión media" value="N/D" />
        <StatCard label="Ataque" value="N/D" />
      </div>

      <div className="grid gap-14 lg:grid-cols-[1.3fr_1fr]">
        <div>
          <h2 className="mb-5 font-display text-sm font-semibold uppercase tracking-[0.08em] text-text-secondary">
            Tendencia xG (últimos 6)
          </h2>
          {bars.length === 0 ? (
            <p className="text-sm text-text-secondary">Todavía no jugó partidos.</p>
          ) : (
            <div className="flex h-[140px] items-end gap-3 rounded-card border border-border-subtle bg-panel p-5">
              {bars.map((bar) => (
                <div
                  key={bar.matchId}
                  className="flex h-full flex-1 flex-col items-center justify-end gap-2"
                >
                  <div className="w-full rounded-t-sm bg-accent" style={{ height: `${bar.heightPct}%` }} />
                  <span className="text-[10px] text-text-muted">{bar.label}</span>
                </div>
              ))}
            </div>
          )}

          <h2 className="mb-5 mt-10 font-display text-sm font-semibold uppercase tracking-[0.08em] text-text-secondary">
            Forma reciente
          </h2>
          {squares.length === 0 ? (
            <p className="text-sm text-text-secondary">Sin partidos jugados todavía.</p>
          ) : (
            <div className="flex gap-2">
              {squares.map((square) => (
                <span
                  key={square.key}
                  className={`flex h-9 w-9 items-center justify-center rounded font-display text-sm font-bold ${square.barClass} ${square.textClass}`}
                >
                  {square.letter}
                </span>
              ))}
            </div>
          )}
        </div>

        <div>
          <h2 className="mb-5 font-display text-sm font-semibold uppercase tracking-[0.08em] text-text-secondary">
            Próximos partidos
          </h2>
          {team.upcoming_fixtures.length === 0 ? (
            <p className="text-sm text-text-secondary">No hay partidos programados.</p>
          ) : (
            <div className="flex flex-col gap-px overflow-hidden rounded-card border border-border-subtle bg-border-subtle">
              {team.upcoming_fixtures.map((fixture) => {
                const opponent =
                  fixture.home_team.id === team.id ? fixture.away_team : fixture.home_team
                return (
                  <Link
                    key={fixture.id}
                    to={`/partido/${fixture.id}`}
                    aria-label={`Ver partido vs ${opponent.name}`}
                    className="bg-panel-alt px-5 py-4 hover:bg-row-hover"
                  >
                    <div className="mb-1.5 text-[11px] text-text-muted">
                      {new Date(fixture.utc_date).toLocaleDateString('es-ES', {
                        day: '2-digit',
                        month: '2-digit',
                        year: 'numeric',
                      })}
                    </div>
                    <div className="text-sm font-semibold">vs {opponent.name}</div>
                  </Link>
                )
              })}
            </div>
          )}
        </div>
      </div>

      <CoachBlock coach={team.coach} />

      <div className="mt-14">
        <h2 className="mb-5 font-display text-sm font-semibold uppercase tracking-[0.08em] text-text-secondary">
          Estadio
        </h2>
        <div className="grid gap-5 rounded-card border border-border-subtle bg-panel p-5 lg:grid-cols-[1fr_1.2fr]">
          <VenueImage src={team.venue?.image ?? null} alt={team.venue?.name ?? team.name} />
          <div className="grid grid-cols-2 gap-4">
            <VenueField label="Nombre" value={team.venue?.name ?? null} />
            <VenueField label="Ciudad" value={team.venue?.city ?? null} />
            <VenueField
              label="Capacidad"
              value={team.venue?.capacity != null ? team.venue.capacity.toLocaleString('es-ES') : null}
            />
            <VenueField label="Superficie" value={team.venue?.surface ?? null} />
          </div>
        </div>
      </div>

      <div className="mt-14">
        <h2 className="mb-5 font-display text-sm font-semibold uppercase tracking-[0.08em] text-text-secondary">
          Plantilla
        </h2>
        {team.squad.length === 0 ? (
          <p className="text-sm text-text-secondary">No hay jugadores cargados para este equipo.</p>
        ) : (
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {team.squad.map((player) => (
              <PlayerCard key={player.id} player={player} />
            ))}
          </div>
        )}
      </div>

      {/* Silent absence (design): no error/placeholder when the request
          fails or the team has no rows for the season — SeasonStatsTable
          itself returns null for an empty array. */}
      <SeasonStatsTable rows={playerStatsQuery.data ?? []} />
    </div>
  )
}
