import { useEffect, useMemo, useState, type ReactNode } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { ApiError } from '../../api/client'
import { Modal } from '../../components/Modal'
import { getInitials } from '../../components/initials'
import { TeamCrest } from '../../components/TeamCrest'
import { useTeamPlayerStatsQuery, useTeamProfileQuery } from './api'
import {
  formSquares,
  groupSquadByPosition,
  POSITION_LABEL,
  seasonTotals,
  xgTrendBars,
  type PositionGroup,
} from './selectors'
import { SeasonStatsTable } from './SeasonStatsTable'
import type { SeasonPlayerStats, SquadPlayer, TeamCoach, TeamFixtureRow, TeamStats } from './types'

function PlayerAvatar({
  photo,
  name,
  size = 'h-11 w-11 text-xs',
}: {
  photo: string | null
  name: string
  size?: string
}) {
  const [failed, setFailed] = useState(false)
  const showPhoto = photo !== null && !failed

  return (
    <span
      className={`flex shrink-0 items-center justify-center overflow-hidden rounded-full border border-border-strong bg-panel font-display font-bold text-accent ${size}`}
    >
      {showPhoto ? (
        <img
          src={photo}
          alt={name}
          className="h-full w-full object-cover"
          onError={() => setFailed(true)}
        />
      ) : (
        getInitials(name)
      )}
    </span>
  )
}

function PlayerCard({
  player,
  seasonStats,
}: {
  player: SquadPlayer
  seasonStats?: SeasonPlayerStats | undefined
}) {
  return (
    <div className="group flex items-center gap-3 rounded-card border border-border-subtle bg-panel-alt p-3 transition-colors hover:border-border-strong hover:bg-row-hover">
      <PlayerAvatar photo={player.photo} name={player.name} />
      <div className="min-w-0 flex-1">
        <div className="truncate text-sm font-semibold">{player.short_name || player.name}</div>
        <div className="text-[11px] text-text-muted">{POSITION_LABEL[player.position] ?? player.position}</div>
      </div>
      {seasonStats && (
        <div className="shrink-0 text-right">
          <div
            aria-label={`${seasonStats.goals} goles en temporada`}
            className="font-display text-sm font-bold text-accent"
          >
            {seasonStats.goals}
          </div>
          <div aria-hidden className="text-[10px] text-text-muted">
            goles
          </div>
        </div>
      )}
    </div>
  )
}

function StatCard({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="rounded-card border border-border-subtle bg-panel p-4 sm:p-5">
      <div className="mb-1.5 text-[11px] uppercase tracking-[0.05em] text-text-muted">{label}</div>
      <div className="font-display text-2xl font-bold leading-none sm:text-[28px]">{value}</div>
      {hint && <div className="mt-1.5 text-[11px] text-text-muted">{hint}</div>}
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
  return (
    <div>
      {coach === null ? (
        <p className="text-sm text-text-secondary">Sin datos de entrenador</p>
      ) : (
        <div className="flex items-center gap-4 rounded-card border border-border-subtle bg-panel p-5">
          <PlayerAvatar photo={coach.photo} name={coach.name} size="h-14 w-14 text-sm" />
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
    <div className="flex min-h-[160px] items-center justify-center overflow-hidden rounded-card bg-panel-alt">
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

function SectionTitle({ children }: { children: ReactNode }) {
  return (
    <h2 className="mb-4 font-display text-sm font-semibold uppercase tracking-[0.08em] text-text-secondary">
      {children}
    </h2>
  )
}

function PositionFilter({
  groups,
  active,
  onSelect,
}: {
  groups: PositionGroup[]
  active: string | null
  onSelect: (position: string | null) => void
}) {
  return (
    <div className="flex flex-wrap gap-2" role="group" aria-label="Filtrar por posición">
      <button
        type="button"
        onClick={() => onSelect(null)}
        aria-pressed={active === null}
        className={`rounded-pill border px-3 py-1.5 text-[11px] font-bold uppercase tracking-[0.04em] transition-colors ${
          active === null
            ? 'border-accent bg-accent text-bg'
            : 'border-border-subtle text-text-secondary hover:border-border-strong hover:text-text-primary'
        }`}
      >
        Todos
      </button>
      {groups.map((group) => (
        <button
          key={group.position}
          type="button"
          onClick={() => onSelect(group.position)}
          aria-pressed={active === group.position}
          className={`rounded-pill border px-3 py-1.5 text-[11px] font-bold uppercase tracking-[0.04em] transition-colors ${
            active === group.position
              ? 'border-accent bg-accent text-bg'
              : 'border-border-subtle text-text-secondary hover:border-border-strong hover:text-text-primary'
          }`}
        >
          {group.label} · {group.players.length}
        </button>
      ))}
    </div>
  )
}

function FormLegend({ squares }: { squares: ReturnType<typeof formSquares> }) {
  return (
    <div role="group" aria-labelledby="equipo-forma-reciente" className="flex gap-1.5">
      {squares.map((square) => (
        <span
          key={square.key}
          title={square.title}
          className={`flex h-8 w-8 items-center justify-center rounded font-display text-sm font-bold sm:h-9 sm:w-9 ${square.barClass} ${square.textClass}`}
        >
          {square.letter}
        </span>
      ))}
    </div>
  )
}

/** V/E/D result chip for a finished team-perspective fixture row. */
const RESULT_LETTER: Record<string, { letter: string; barClass: string; textClass: string; title: string }> = {
  W: { letter: 'V', barClass: 'bg-accent', textClass: 'text-bg', title: 'Victoria' },
  D: { letter: 'E', barClass: 'bg-draw', textClass: 'text-text-primary', title: 'Empate' },
  L: { letter: 'D', barClass: 'bg-loss', textClass: 'text-bg', title: 'Derrota' },
}

/** Unknown result (missing scores) renders a neutral chip, never a fake loss. */
const UNKNOWN_RESULT = { letter: '?', barClass: 'bg-draw', textClass: 'text-text-primary', title: 'Resultado desconocido' }

/** Chip shown in place of a result for upcoming (SCHEDULED) fixtures. */
const UPCOMING_MARK = { letter: 'P', barClass: 'bg-draw', textClass: 'text-text-primary', title: 'Próximo' }

function fixtureMark(fixture: TeamFixtureRow) {
  // Status (not team_result) decides the row kind: a FINISHED match missing
  // its result must show the neutral "?" chip, never "P".
  const isFinished = fixture.status === 'FINISHED'
  return {
    isFinished,
    mark: isFinished ? (RESULT_LETTER[fixture.team_result ?? ''] ?? UNKNOWN_RESULT) : UPCOMING_MARK,
  }
}

/** Compact list row used inside the fixtures modal. */
function FixtureRow({ fixture }: { fixture: TeamFixtureRow }) {
  const opponent = fixture.is_home ? fixture.away_team : fixture.home_team
  const { isFinished, mark } = fixtureMark(fixture)

  return (
    <Link
      to={`/partido/${fixture.id}`}
      aria-label={`Ver partido vs ${opponent.name}`}
      className="group flex items-center gap-3 bg-panel px-4 py-3 transition-colors hover:bg-row-hover"
    >
      <span
        title={mark.title}
        className={`flex h-7 w-7 shrink-0 items-center justify-center rounded font-display text-xs font-bold ${mark.barClass} ${mark.textClass}`}
      >
        {mark.letter}
      </span>
      <span
        className={`shrink-0 rounded-pill px-1.5 py-0.5 text-[9px] font-bold uppercase tracking-[0.05em] ${
          fixture.is_home ? 'bg-accent text-bg' : 'bg-draw text-text-secondary'
        }`}
      >
        {fixture.is_home ? 'Local' : 'Visita'}
      </span>
      <TeamCrest
        crestUrl={opponent.crest_url}
        name={opponent.name}
        className="h-8 w-8 shrink-0 bg-panel-alt text-[10px]"
        decorative
      />
      <span className="min-w-0 flex-1 truncate text-sm font-semibold">{opponent.name}</span>
      <span
        className={`whitespace-nowrap font-display text-sm font-bold tabular-nums ${isFinished ? '' : 'text-text-muted'}`}
      >
        {isFinished ? `${fixture.home_score ?? '-'}-${fixture.away_score ?? '-'}` : 'vs'}
      </span>
      <span className="shrink-0 text-[11px] text-text-muted">
        {new Date(fixture.utc_date).toLocaleDateString('es-ES', {
          day: '2-digit',
          month: '2-digit',
        })}
      </span>
    </Link>
  )
}

/** Compact card for the most recent finished match or the next scheduled one. */
function FixtureCard({
  title,
  emptyMessage,
  match,
  onSeeMore,
}: {
  title: string
  emptyMessage: string
  match: TeamFixtureRow | null
  onSeeMore: () => void
}) {
  const opponent = match === null ? null : (match.is_home ? match.away_team : match.home_team)
  const { isFinished, mark } = match === null ? { isFinished: false, mark: null } : fixtureMark(match)

  return (
    <div className="overflow-hidden rounded-card border border-border-subtle bg-panel">
      <div className="flex items-center justify-between gap-2 border-b border-border-subtle px-5 py-3.5">
        <h3 className="font-display text-xs font-semibold uppercase tracking-[0.08em] text-text-secondary">
          {title}
        </h3>
        {match !== null && (
          <button
            type="button"
            onClick={onSeeMore}
            className="text-[11px] font-bold text-accent transition-colors hover:text-text-primary"
          >
            Ver más &rarr;
          </button>
        )}
      </div>
      {match === null || opponent === null || mark === null ? (
        <p className="px-5 py-6 text-sm text-text-secondary">{emptyMessage}</p>
      ) : (
        <Link
          to={`/partido/${match.id}`}
          aria-label={`Ver partido vs ${opponent.name}`}
          className="group flex items-center gap-4 p-5 transition-colors hover:bg-row-hover"
        >
          <span
            title={mark.title}
            className={`flex h-10 w-10 shrink-0 items-center justify-center rounded font-display text-sm font-bold ${mark.barClass} ${mark.textClass}`}
          >
            {mark.letter}
          </span>
          <TeamCrest
            crestUrl={opponent.crest_url}
            name={opponent.name}
            className="h-10 w-10 shrink-0 bg-panel-alt text-sm"
            decorative
          />
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-2">
              <span
                className={`shrink-0 rounded-pill px-1.5 py-0.5 text-[9px] font-bold uppercase tracking-[0.05em] ${
                  match.is_home ? 'bg-accent text-bg' : 'bg-draw text-text-secondary'
                }`}
              >
                {match.is_home ? 'Local' : 'Visita'}
              </span>
              <span className="truncate text-sm font-semibold">{opponent.name}</span>
            </div>
            <div className="mt-1 text-[11px] text-text-muted">
              {new Date(match.utc_date).toLocaleDateString('es-ES', {
                weekday: 'short',
                day: '2-digit',
                month: 'short',
              })}
            </div>
          </div>
          <div className="shrink-0 text-right">
            <div className={`font-display text-xl font-bold tabular-nums ${isFinished ? '' : 'text-text-muted'}`}>
              {isFinished ? `${match.home_score ?? '-'}-${match.away_score ?? '-'}` : 'vs'}
            </div>
            <div className="mt-0.5 text-[10px] text-text-muted">
              {isFinished ? 'finalizado' : 'programado'}
            </div>
          </div>
        </Link>
      )}
    </div>
  )
}



/**
 * "Partidos" section: a compact card for the last finished match and one for
 * the next scheduled match, each opening a modal with the full corresponding
 * list (finished most-recent-first, upcoming soonest-first). The
 * `key={team.id}` at the call site remounts this so the modal resets per team.
 */
function TeamFixtures({ fixtures }: { fixtures: TeamFixtureRow[] }) {
  const [modal, setModal] = useState<'finished' | 'upcoming' | null>(null)
  const finished = fixtures.filter((fixture) => fixture.status === 'FINISHED')
  const upcoming = fixtures.filter((fixture) => fixture.status !== 'FINISHED')

  return (
    <div className="animate-rise-in mt-14" style={{ animationDelay: '240ms' }}>
      <div className="mb-4 flex flex-wrap items-baseline justify-between gap-2">
        <SectionTitle>Partidos</SectionTitle>
        <span className="text-[11px] text-text-muted">
          {finished.length} finalizados · {upcoming.length} próximos
        </span>
      </div>
      {fixtures.length === 0 ? (
        <p className="text-sm text-text-secondary">No hay partidos registrados todavía.</p>
      ) : (
        <div className="grid gap-4 sm:grid-cols-2">
          <FixtureCard
            title="Último partido"
            emptyMessage="Sin partidos jugados todavía."
            match={finished[0] ?? null}
            onSeeMore={() => setModal('finished')}
          />
          <FixtureCard
            title="Próximo partido"
            emptyMessage="Sin partidos programados."
            match={upcoming[0] ?? null}
            onSeeMore={() => setModal('upcoming')}
          />
        </div>
      )}
      {modal === 'finished' && (
        <Modal title="Partidos finalizados" onClose={() => setModal(null)}>
          <div className="flex flex-col gap-px bg-border-subtle p-2">
            {finished.map((fixture) => (
              <FixtureRow key={fixture.id} fixture={fixture} />
            ))}
          </div>
        </Modal>
      )}
      {modal === 'upcoming' && (
        <Modal title="Próximos partidos" onClose={() => setModal(null)}>
          <div className="flex flex-col gap-px bg-border-subtle p-2">
            {upcoming.map((fixture) => (
              <FixtureRow key={fixture.id} fixture={fixture} />
            ))}
          </div>
        </Modal>
      )}
    </div>
  )
}

function StatRow({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-baseline justify-between gap-2 border-b border-border-subtle py-1.5 last:border-b-0">
      <span className="text-[12px] text-text-muted">{label}</span>
      <span className="text-[13px] font-bold tabular-nums">{value}</span>
    </div>
  )
}

function StatBlock({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div>
      <div className="mb-1.5 text-[11px] font-semibold uppercase tracking-[0.05em] text-text-secondary">
        {title}
      </div>
      <div>{children}</div>
    </div>
  )
}

/** Full season breakdown from `TeamStats` — every value is a real backend
 * field, no fabrication. `Record` rows show "V / E / D" for the win/draw/loss
 * split and "–" placeholders only where data is genuinely absent. */
function SeasonPerformance({ stats }: { stats: TeamStats }) {
  const record = `${stats.wins}V / ${stats.draws}E / ${stats.losses}D`
  return (
    <div className="rounded-card border border-border-subtle bg-panel p-5 sm:p-6">
      <div className="mb-4 flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="font-display text-sm font-semibold uppercase tracking-[0.08em] text-text-secondary">
          Temporada {stats.season}
        </h2>
        <span className="text-[11px] text-text-muted">stats de equipo</span>
      </div>

      <div className="grid gap-6 sm:grid-cols-2 xl:grid-cols-4">
        <StatBlock title="Balance">
          <StatRow label="Partidos" value={String(stats.matches_played)} />
          <StatRow label="Récord" value={record} />
          <StatRow label="Goles a favor" value={String(stats.goals_for)} />
          <StatRow label="Goles en contra" value={String(stats.goals_against)} />
          <StatRow label="Diferencia" value={String(stats.goal_difference)} />
          <StatRow label="Puntos" value={String(stats.points)} />
        </StatBlock>

        <StatBlock title="Promedios">
          <StatRow label="Goles / partido" value={stats.avg_goals_for.toFixed(2)} />
          <StatRow label="Recibidos / partido" value={stats.avg_goals_against.toFixed(2)} />
          <StatRow label="xG a favor" value={stats.avg_xg_for.toFixed(2)} />
          <StatRow label="xG en contra" value={stats.avg_xg_against.toFixed(2)} />
          <StatRow label="xG overperformance" value={stats.xg_overperformance.toFixed(2)} />
          <StatRow label="Puntos de forma" value={stats.form_points.toFixed(1)} />
        </StatBlock>

        <StatBlock title="Mercados">
          <StatRow label="Ambos marcan" value={`${stats.btts_count}/${stats.matches_played}`} />
          <StatRow label="Más de 2.5" value={`${stats.over_25_count}/${stats.matches_played}`} />
          <StatRow label="Valla invicta" value={String(stats.clean_sheets)} />
          <StatRow label="Sin marcar" value={String(stats.failed_to_score)} />
          <StatRow label="xG total a favor" value={stats.total_xg_for.toFixed(1)} />
          <StatRow label="xG total en contra" value={stats.total_xg_against.toFixed(1)} />
        </StatBlock>

        <StatBlock title="Local / Visitante">
          <div className="mb-1 text-[11px] text-text-muted">
            Local: {stats.home_wins}V-{stats.home_draws}E-{stats.home_losses}D
          </div>
          <StatRow label="Goles local" value={`${stats.home_goals_for}-${stats.home_goals_against}`} />
          <div className="mt-2 mb-1 text-[11px] text-text-muted">
            Visitante: {stats.away_wins}V-{stats.away_draws}E-{stats.away_losses}D
          </div>
          <StatRow label="Goles visita" value={`${stats.away_goals_for}-${stats.away_goals_against}`} />
        </StatBlock>
      </div>
    </div>
  )
}

export function EquipoPage() {
  const navigate = useNavigate()
  const { teamId: teamIdParam } = useParams<{ teamId: string }>()
  const teamId = teamIdParam ? Number(teamIdParam) : null

  const teamQuery = useTeamProfileQuery(teamId)
  const playerStatsQuery = useTeamPlayerStatsQuery(teamId)

  const [activePosition, setActivePosition] = useState<string | null>(null)

  // React Router reuses this component instance across :teamId changes, so
  // reset the position filter whenever the team changes (avoids landing on
  // another team with a stale, possibly empty filter).
  useEffect(() => {
    setActivePosition(null)
  }, [teamId])

  // All hooks above the early returns so the loading/error paths stay
  // consistent between renders (Rules of Hooks).
  const statsByPlayer = useMemo(() => {
    const map = new Map<number, SeasonPlayerStats>()
    for (const row of playerStatsQuery.data ?? []) map.set(row.player.id, row)
    return map
  }, [playerStatsQuery.data])
  const totals = seasonTotals(playerStatsQuery.data ?? [])
  const hasSeasonStats = (playerStatsQuery.data?.length ?? 0) > 0
  const formRecord = useMemo(() => {
    const counts = { wins: 0, draws: 0, losses: 0 }
    for (const letter of teamQuery.data?.form ?? '') {
      if (letter === 'W') counts.wins += 1
      else if (letter === 'D') counts.draws += 1
      else if (letter === 'L') counts.losses += 1
    }
    return counts
  }, [teamQuery.data?.form])

  // Unified fixtures list: finished matches (most-recent-first) followed by
  // upcoming ones (soonest-first, backend-ordered), so the two cards + modals
  // read as a timeline. `key={team.id}` on TeamFixtures resets modal state.
  const fixtures = useMemo<TeamFixtureRow[]>(() => {
    const profile = teamQuery.data
    if (!profile) return []
    const upcoming = (profile.upcoming_fixtures ?? []).map((fixture) => ({
      ...fixture,
      team_result: null,
      is_home: fixture.home_team.id === profile.id,
    }))
    return [...(profile.recent_fixtures ?? []), ...upcoming]
  }, [teamQuery.data])

  if (teamQuery.isLoading) {
    return (
      <div className="mx-auto max-w-6xl px-6 py-14 sm:px-10">
        <p className="text-sm text-text-secondary">Cargando equipo…</p>
      </div>
    )
  }

  if (teamQuery.isError) {
    const notFound = teamQuery.error instanceof ApiError && teamQuery.error.status === 404
    return (
      <div className="mx-auto max-w-6xl px-6 py-14 sm:px-10">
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
  const positionGroups = groupSquadByPosition(team.squad)
  const visibleGroups =
    activePosition === null
      ? positionGroups
      : positionGroups.filter((group) => group.position === activePosition)

  return (
    <div className="mx-auto max-w-6xl px-6 py-10 sm:px-10 sm:py-14">
      <button
        type="button"
        onClick={() => navigate(-1)}
        className="mb-8 inline-block text-sm text-text-secondary transition-colors hover:text-text-primary"
      >
        &larr; Volver
      </button>

      <div className="animate-rise-in" style={{ animationDelay: '0ms' }}>
      {/* Hero: identity + form. No leagueId/position/points are returned by
          `/api/teams/:id/` (only id/name/short_name/tla/crest_url/team_stats/
          form/xg_trend/upcoming_fixtures — see TeamProfileSerializer), so the
          design's "League · Posición N · Pts pts" line can't be built honestly. */}
      <div className="mb-10 overflow-hidden rounded-card border border-border-subtle bg-panel">
        <div className="flex flex-col gap-6 p-6 sm:flex-row sm:items-center sm:justify-between sm:p-8">
          <div className="flex items-center gap-5">
            <TeamCrest
              crestUrl={team.crest_url}
              name={team.name}
              className="h-[76px] w-[76px] shrink-0 bg-panel-alt text-2xl"
            />
            <div>
              <h1 className="font-display text-[32px] font-bold tracking-tight sm:text-[38px]">
                {team.name}
              </h1>
              <div className="mt-1 flex flex-wrap items-center gap-2 text-[12px] text-text-muted">
                {team.tla && <span className="font-bold uppercase tracking-[0.08em]">{team.tla}</span>}
                {team.venue?.city && (
                  <>
                    <span aria-hidden>·</span>
                    <span>{team.venue.city}</span>
                  </>
                )}
              </div>
            </div>
          </div>

          {squares.length > 0 && (
            <div className="sm:text-right">
              <div
                id="equipo-forma-reciente"
                className="mb-2.5 text-[11px] uppercase tracking-[0.05em] text-text-muted"
              >
                Forma reciente
              </div>
              <FormLegend squares={squares} />
              <div className="mt-2 text-[11px] text-text-muted">
                {formRecord.wins}V · {formRecord.draws}E · {formRecord.losses}D
              </div>
            </div>
          )}
        </div>
      </div>
      </div>

      {/* Real stats only. xG + season goals/assists come from the API; a
          missing team_stats row renders N/D rather than fabricating. */}
      <div className="animate-rise-in" style={{ animationDelay: '80ms' }}>
      <div className="mb-12 grid grid-cols-2 gap-4 sm:grid-cols-4">
        <StatCard
          label="xG a favor"
          value={stats ? stats.avg_xg_for.toFixed(2) : 'N/D'}
          hint="media por partido"
        />
        <StatCard
          label="xG en contra"
          value={stats ? stats.avg_xg_against.toFixed(2) : 'N/D'}
          hint="media por partido"
        />
        <StatCard
          label="Goles en temporada"
          value={hasSeasonStats ? String(totals.goals) : 'N/D'}
          hint={hasSeasonStats ? 'suma del plantel' : undefined}
        />
        <StatCard
          label="Asistencias"
          value={hasSeasonStats ? String(totals.assists) : 'N/D'}
          hint={hasSeasonStats ? 'suma del plantel' : undefined}
        />
      </div>
      </div>

      <div className="grid animate-rise-in items-start gap-10 lg:grid-cols-[1.4fr_1fr]" style={{ animationDelay: '160ms' }}>
        <div>
          <SectionTitle>Tendencia xG · últimos 6</SectionTitle>
          {bars.length === 0 ? (
            <p className="text-sm text-text-secondary">Todavía no jugó partidos.</p>
          ) : (
            <div className="rounded-card border border-border-subtle bg-panel p-5">
              <div className="flex h-[150px] items-end gap-2.5 sm:gap-4">
                {bars.map((bar) => (
                  <div
                    key={bar.matchId}
                    className="flex h-full flex-1 flex-col items-center justify-end gap-1.5"
                  >
                    <div className="flex w-full flex-1 items-end justify-center gap-1">
                      <div
                        className="w-full max-w-[14px] rounded-t-sm bg-accent"
                        style={{ height: `${bar.forHeightPct}%` }}
                        title={`A favor: ${bar.forValue.toFixed(2)}`}
                      />
                      <div
                        className="w-full max-w-[14px] rounded-t-sm bg-loss/70"
                        style={{ height: `${bar.againstHeightPct}%` }}
                        title={`En contra: ${bar.againstValue.toFixed(2)}`}
                      />
                    </div>
                    <span className="whitespace-nowrap text-[10px] text-text-muted">{bar.label}</span>
                  </div>
                ))}
              </div>
              <div className="mt-4 flex items-center gap-4 border-t border-border-subtle pt-3 text-[11px] text-text-muted">
                <span className="flex items-center gap-1.5">
                  <span className="h-2 w-2 rounded-sm bg-accent" /> A favor
                </span>
                <span className="flex items-center gap-1.5">
                  <span className="h-2 w-2 rounded-sm bg-loss/70" /> En contra
                </span>
              </div>
            </div>
          )}
        </div>

        <div>{stats && <SeasonPerformance stats={stats} />}</div>
      </div>

      {/* Last/next match cards, each opening a modal with the full list. */}
      <TeamFixtures key={team.id} fixtures={fixtures} />

      {/* Plantilla: grouped by position with a filter; each card shows the
          player's season goals when player-stats resolved (real data). */}
      <div className="animate-rise-in mt-14" style={{ animationDelay: '320ms' }}>
        <div className="mb-4 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <SectionTitle>Plantilla</SectionTitle>
          {positionGroups.length > 0 && (
            <PositionFilter
              groups={positionGroups}
              active={activePosition}
              onSelect={setActivePosition}
            />
          )}
        </div>
        {team.squad.length === 0 ? (
          <p className="text-sm text-text-secondary">No hay jugadores cargados para este equipo.</p>
        ) : visibleGroups.length === 0 ? (
          <p className="text-sm text-text-secondary">No hay jugadores en esta posición.</p>
        ) : (
          <div className="flex flex-col gap-8">
            {visibleGroups.map((group) => (
              <div key={group.position}>
                <h3 className="mb-3 font-display text-sm font-semibold text-text-primary">
                  {group.label}
                  <span className="ml-2 text-xs font-normal text-text-muted">
                    {group.players.length}
                  </span>
                </h3>
                <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
                  {group.players.map((player) => (
                    <PlayerCard
                      key={player.id}
                      player={player}
                      seasonStats={statsByPlayer.get(player.id)}
                    />
                  ))}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Silent absence (design): no error/placeholder when the request
          fails or the team has no rows for the season — SeasonStatsTable
          itself returns null for an empty array. */}
      <SeasonStatsTable rows={playerStatsQuery.data ?? []} />

      <div className="animate-rise-in mt-14 grid gap-10 lg:grid-cols-[1fr_1fr]" style={{ animationDelay: '400ms' }}>
        <div>
          <SectionTitle>Entrenador</SectionTitle>
          <CoachBlock coach={team.coach} />
        </div>

        <div>
          <SectionTitle>Estadio</SectionTitle>
          <div className="grid gap-5 rounded-card border border-border-subtle bg-panel p-5">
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
      </div>
    </div>
  )
}
