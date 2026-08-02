import { useEffect, useMemo, useState, type ReactNode } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { ApiError } from '../../api/client'
import { Modal } from '../../components/Modal'
import { getInitials } from '../../components/initials'
import { TeamCrest } from '../../components/TeamCrest'
import { useTeamPlayerStatsQuery, useTeamProfileQuery, useTeamSeasonStatsQuery } from './api'
import { useStandingsQuery } from '../../api/standings'
import { StandingsTable } from '../tabla/StandingsTable'
import { formSquares, seasonTotals } from './selectors'
import { SeasonStatsTable } from './SeasonStatsTable'
import type { TeamCoach, TeamFixtureRow, TeamStats } from './types'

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

function StatCard({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="rounded-card border border-border-subtle bg-panel px-3 py-2.5">
      <div className="mb-0.5 text-[10px] uppercase tracking-[0.05em] text-text-muted">{label}</div>
      <div className="font-display text-lg font-bold leading-none sm:text-xl">{value}</div>
      {hint && <div className="mt-1 text-[10px] text-text-muted">{hint}</div>}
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
        className="h-8 w-8"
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
            className="h-10 w-10 shrink-0"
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
    <div className="animate-rise-in my-3" style={{ animationDelay: '240ms' }}>
      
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

/** Venue options for the season-stats card's Local/Visitante filter. */
type VenueFilter = 'all' | 'home' | 'away'

const VENUE_OPTIONS: { value: VenueFilter; label: string }[] = [
  { value: 'all', label: 'General' },
  { value: 'home', label: 'Local' },
  { value: 'away', label: 'Visitante' },
]

/** The only `TeamStats` fields the model breaks down by home/away — xG,
 * corners, and market stats are season-wide only, so the Promedios/Mercados
 * blocks render solely in General mode. */
function venueSlice(stats: TeamStats, venue: 'home' | 'away') {
  const home = venue === 'home'
  return {
    matches: home ? stats.home_matches : stats.away_matches,
    wins: home ? stats.home_wins : stats.away_wins,
    draws: home ? stats.home_draws : stats.away_draws,
    losses: home ? stats.home_losses : stats.away_losses,
    goalsFor: home ? stats.home_goals_for : stats.away_goals_for,
    goalsAgainst: home ? stats.home_goals_against : stats.away_goals_against,
  }
}

function VenueFilterPills({
  active,
  onChange,
}: {
  active: VenueFilter
  onChange: (venue: VenueFilter) => void
}) {
  return (
    <div role="group" aria-label="Filtrar por local o visitante" className="flex flex-wrap gap-1.5">
      {VENUE_OPTIONS.map((option) => (
        <button
          key={option.value}
          type="button"
          onClick={() => onChange(option.value)}
          aria-pressed={active === option.value}
          className={`rounded-pill border px-3 py-1.5 text-[11px] font-bold uppercase tracking-[0.04em] transition-colors ${
            active === option.value
              ? 'border-accent bg-accent text-bg'
              : 'border-border-subtle text-text-secondary hover:border-border-strong hover:text-text-primary'
          }`}
        >
          {option.label}
        </button>
      ))}
    </div>
  )
}

/** Full season breakdown from `TeamStats` — every value is a real backend
 * field, no fabrication. The General/Local/Visitante filter switches between
 * season-wide blocks and the home/away breakdown: only the fields the model
 * splits by venue (matches, W/D/L, goals) are shown in Local/Visitante mode,
 * so the card never fabricates venue-specific averages that don't exist.
 * `Puntos`/`Diferencia` in venue mode are computed from that split
 * (`wins*3 + draws`, goals diff) — derivation, not fabrication. */
function SeasonPerformance({
  stats,
  seasons,
  selectedSeason,
  onSeasonChange,
  venueFilter,
  onVenueChange,
}: {
  stats: TeamStats
  seasons: number[]
  selectedSeason: number
  onSeasonChange: (season: number) => void
  venueFilter: VenueFilter
  onVenueChange: (venue: VenueFilter) => void
}) {
  const record = `${stats.wins}V / ${stats.draws}E / ${stats.losses}D`
  const venue = venueFilter === 'all' ? null : venueSlice(stats, venueFilter)

  return (
    <div className="rounded-card border border-border-subtle bg-panel p-5 sm:p-6">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
        <h2 className="font-display text-sm font-semibold uppercase tracking-[0.08em] text-text-secondary">
          Temporada {stats.season}
        </h2>
        <div className="flex flex-wrap items-center gap-3">
          <VenueFilterPills active={venueFilter} onChange={onVenueChange} />
          {seasons.length > 1 && (
            <select
              aria-label="Filtrar por temporada"
              value={selectedSeason}
              onChange={(event) => onSeasonChange(Number(event.target.value))}
              className="rounded-pill border border-border-subtle bg-panel px-3 py-1.5 text-[11px] font-bold uppercase tracking-[0.04em] text-text-secondary transition-colors hover:border-border-strong"
            >
              {seasons.map((season) => (
                <option key={season} value={season}>
                  Temporada {season}
                </option>
              ))}
            </select>
          )}
          <span className="text-[11px] text-text-muted">stats de equipo</span>
        </div>
      </div>

      {venue === null ? (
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
            <StatRow label="Córners a favor" value={stats.avg_corners_for.toFixed(1)} />
            <StatRow label="Córners en contra" value={stats.avg_corners_against.toFixed(1)} />
            <StatRow label="xG overperformance" value={stats.xg_overperformance.toFixed(2)} />
            <StatRow label="Puntos de forma" value={stats.form_points.toFixed(1)} />
          </StatBlock>

          <StatBlock title="Mercados">
            <StatRow label="Ambos marcan" value={`${stats.btts_count}/${stats.matches_played}`} />
            <StatRow label="Más de 2.5" value={`${stats.over_25_count}/${stats.matches_played}`} />
            <StatRow label="Valla invicta" value={String(stats.clean_sheets)} />
            <StatRow label="Sin marcar" value={String(stats.failed_to_score)} />
            <StatRow label="Córners totales" value={`${stats.total_corners_for}-${stats.total_corners_against}`} />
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
      ) : (
        <div className="grid gap-6 sm:grid-cols-2 xl:grid-cols-4">
          <StatBlock title={venueFilter === 'home' ? 'Balance local' : 'Balance visitante'}>
            <StatRow label="Partidos" value={String(venue.matches)} />
            <StatRow label="Récord" value={`${venue.wins}V / ${venue.draws}E / ${venue.losses}D`} />
            <StatRow label="Goles a favor" value={String(venue.goalsFor)} />
            <StatRow label="Goles en contra" value={String(venue.goalsAgainst)} />
            <StatRow label="Diferencia" value={String(venue.goalsFor - venue.goalsAgainst)} />
            <StatRow label="Puntos" value={String(venue.wins * 3 + venue.draws)} />
          </StatBlock>

          <StatBlock title="Promedios">
            <StatRow
              label="Goles / partido"
              value={venue.matches > 0 ? (venue.goalsFor / venue.matches).toFixed(2) : '0.00'}
            />
            <StatRow
              label="Recibidos / partido"
              value={venue.matches > 0 ? (venue.goalsAgainst / venue.matches).toFixed(2) : '0.00'}
            />
          </StatBlock>

          <StatBlock title="Local / Visitante">
            <div
              className={`mb-1 text-[11px] ${venueFilter === 'home' ? 'font-semibold text-text-primary' : 'text-text-muted'}`}
            >
              Local: {stats.home_wins}V-{stats.home_draws}E-{stats.home_losses}D
            </div>
            <StatRow label="Goles local" value={`${stats.home_goals_for}-${stats.home_goals_against}`} />
            <div
              className={`mt-2 mb-1 text-[11px] ${venueFilter === 'away' ? 'font-semibold text-text-primary' : 'text-text-muted'}`}
            >
              Visitante: {stats.away_wins}V-{stats.away_draws}E-{stats.away_losses}D
            </div>
            <StatRow label="Goles visita" value={`${stats.away_goals_for}-${stats.away_goals_against}`} />
          </StatBlock>
        </div>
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
  const seasonStatsQuery = useTeamSeasonStatsQuery(teamId)

  // Standings of the team's competition + season (resolved from the profile's
  // latest `TeamStats` row), so the Clasificación block can highlight this
  // team's row. Disabled until both are known; silently absent on failure.
  const standingsQuery = useStandingsQuery(
    teamQuery.data?.competition?.id ?? null,
    teamQuery.data?.team_stats?.season ?? null,
  )

  const [selectedSeason, setSelectedSeason] = useState<number | null>(null)
  const [venueFilter, setVenueFilter] = useState<VenueFilter>('all')

  // React Router reuses this component instance across :teamId changes, so
  // reset the season picker and the venue filter whenever the team changes
  // (avoids landing on another team with stale filters).
  useEffect(() => {
    setSelectedSeason(null)
    setVenueFilter('all')
  }, [teamId])

  // All hooks above the early returns so the loading/error paths stay
  // consistent between renders (Rules of Hooks).
  //
  // Season-stats rows (one per season+competition) collapsed to the row with
  // the most matches played per season (domestic league over cup, mirroring
  // `team_latest_team_stats`), so the season filter lists each season once.
  const statsBySeason = useMemo(() => {
    const map = new Map<number, TeamStats>()
    for (const row of seasonStatsQuery.data ?? []) {
      const existing = map.get(row.season)
      if (!existing || row.matches_played > existing.matches_played) {
        map.set(row.season, row)
      }
    }
    return map
  }, [seasonStatsQuery.data])
  const seasons = useMemo(() => [...statsBySeason.keys()].sort((a, b) => b - a), [statsBySeason])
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
      <div className="mx-auto w-full max-w-[90rem] px-6 py-8 sm:px-10">
        <p className="text-sm text-text-secondary">Cargando equipo…</p>
      </div>
    )
  }

  if (teamQuery.isError) {
    const notFound = teamQuery.error instanceof ApiError && teamQuery.error.status === 404
    return (
      <div className="mx-auto w-full max-w-[90rem] px-6 py-8 sm:px-10">
        <p className="text-sm text-loss">
          {notFound ? 'Equipo no encontrado.' : 'No se pudo cargar el equipo.'}
        </p>
      </div>
    )
  }

  const team = teamQuery.data
  if (!team) return null

  // Season resolution: the explicit picker, else the profile's team_stats
  // season, else the newest season with stats. Falls back to the profile
  // `team_stats` row while season-stats is loading or empty.
  const resolvedSeason = selectedSeason ?? team.team_stats?.season ?? seasons[0] ?? null
  const stats = resolvedSeason !== null ? (statsBySeason.get(resolvedSeason) ?? team.team_stats ?? null) : null
  const squares = formSquares(team.form)

  return (
    <div className="mx-auto w-full max-w-[90rem] px-6 py-5 sm:px-10 sm:py-8">
      <button
        type="button"
        onClick={() => navigate(-1)}
        className="mb-5 inline-block text-sm text-text-secondary transition-colors hover:text-text-primary"
      >
        &larr; Volver
      </button>

      <div className="animate-rise-in" style={{ animationDelay: '0ms' }}>
      {/* Hero: identity + form. No leagueId/position/points are returned by
          `/api/teams/:id/` (only id/name/short_name/tla/crest_url/team_stats/
          form/xg_trend/upcoming_fixtures — see TeamProfileSerializer), so the
          design's "League · Posición N · Pts pts" line can't be built honestly. */}
      <div className="overflow-hidden rounded-card border border-border-subtle bg-panel">
        <div className="flex flex-col gap-6 p-6 sm:flex-row sm:items-center sm:justify-between sm:p-8">
          <div className="flex items-center gap-5">
            <TeamCrest
              crestUrl={team.crest_url}
              name={team.name}
              className="h-[76px] w-[76px] "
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
      {/* Last/next match cards, each opening a modal with the full list. */}
      <TeamFixtures key={team.id} fixtures={fixtures} />
      {/* Real stats only. Season-level values come from the selected
          `TeamStats` row (corners included); plantel goals/assists from the
          player-stats query. A missing row renders N/D, never fabricated. */}
      <div className="animate-rise-in" style={{ animationDelay: '80ms' }}>
        <div className="mb-8 grid grid-cols-2 gap-3 sm:grid-cols-4 xl:grid-cols-5">
          <StatCard
            label="Goles a favor"
            value={stats ? String(stats.goals_for) : 'N/D'}
            hint={stats ? 'total temporada' : undefined}
          />
          <StatCard
            label="Goles en contra"
            value={stats ? String(stats.goals_against) : 'N/D'}
            hint={stats ? 'total temporada' : undefined}
          />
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
            label="Córners a favor"
            value={stats ? stats.avg_corners_for.toFixed(1) : 'N/D'}
            hint="media por partido"
          />
          <StatCard
            label="Córners en contra"
            value={stats ? stats.avg_corners_against.toFixed(1) : 'N/D'}
            hint="media por partido"
          />
          <StatCard
            label="Puntos"
            value={stats ? String(stats.points) : 'N/D'}
            hint={stats ? 'en temporada' : undefined}
          />
          <StatCard
            label="Diferencia de gol"
            value={stats ? String(stats.goal_difference) : 'N/D'}
            hint={stats ? 'goles' : undefined}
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

      {stats && (
        <div className="animate-rise-in" style={{ animationDelay: '160ms' }}>
          <SeasonPerformance
            stats={stats}
            seasons={seasons}
            selectedSeason={resolvedSeason ?? stats.season}
            onSeasonChange={setSelectedSeason}
            venueFilter={venueFilter}
            onVenueChange={setVenueFilter}
          />
        </div>
      )}

      {/* Clasificación: the team's league table with its own row highlighted
          (reusable StandingsTable). Hidden when the profile has no
          competition/stats row or the standings request fails/returns empty —
          never a fabricated table. */}
      {team.competition !== null &&
        standingsQuery.isSuccess &&
        standingsQuery.data.length > 0 && (
          <div className="animate-rise-in mt-10" style={{ animationDelay: '200ms' }}>
            <div className="mb-4 flex items-baseline justify-between">
              <SectionTitle>Clasificación · {team.competition.name}</SectionTitle>
              <Link
                to={`/tabla/${team.competition.id}`}
                className="text-[11px] font-bold text-accent transition-colors hover:text-text-primary"
              >
                Ver tabla completa &rarr;
              </Link>
            </div>
            <StandingsTable rows={standingsQuery.data} highlightTeamId={team.id} />
          </div>
        )}

      {/* Silent absence (design): no error/placeholder when the request
          fails or the team has no rows for the season — SeasonStatsTable
          itself returns null for an empty array. */}
      <SeasonStatsTable rows={playerStatsQuery.data ?? []} />

      <div className="animate-rise-in mt-10 grid gap-8 lg:grid-cols-[1fr_1fr]" style={{ animationDelay: '400ms' }}>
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
