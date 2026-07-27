import { Link } from 'react-router-dom'
import { TeamCrest } from '../../components/TeamCrest'
import { formSquares } from '../equipo/selectors'
import { StandingBlock } from './StandingBlock'
import type { TeamMini } from '../home/types'
import type { TendenciasCoverageStat, TendenciasTeamBlock, TendenciasVenue, TendenciasWindow } from './types'

const VENUE_OPTIONS: { id: TendenciasVenue; label: string }[] = [
  { id: 'all', label: 'Total' },
  { id: 'home', label: 'Local' },
  { id: 'away', label: 'Visitante' },
]

type CoverageStatKey =
  | 'shots'
  | 'shots_on_target'
  | 'corners'
  | 'fouls'
  | 'offsides'
  | 'yellow_cards'
  | 'possession'
  | 'xg'

/** Which coverage stats to render, in order, and how to label each. Every
 * one of these fields is `null` when the pool has no coverage for it (see
 * `_covered_team_stat` on the backend) — `formatCoverageStatLine` renders
 * that as a dash rather than a fabricated `0`. */
const COVERAGE_STAT_LINES: { key: CoverageStatKey; label: string; suffix?: string }[] = [
  { key: 'shots', label: 'Tiros' },
  { key: 'shots_on_target', label: 'Tiros al arco' },
  { key: 'corners', label: 'Córners' },
  { key: 'fouls', label: 'Faltas' },
  { key: 'offsides', label: 'Offsides' },
  { key: 'yellow_cards', label: 'Amarillas' },
  { key: 'possession', label: 'Posesión', suffix: '%' },
  { key: 'xg', label: 'xG' },
]

function StatLine({ text, muted = false }: { text: string; muted?: boolean }) {
  return <p className={`text-[13px] ${muted ? 'text-text-muted' : 'text-text-secondary'}`}>{text}</p>
}

/** Formats one coverage stat's per-match average as `"label: value"`, or
 * `"label: —"` when the stat has no coverage in the pool. */
export function formatCoverageStatLine(stat: TendenciasCoverageStat, label: string, suffix = ''): string {
  if (stat === null) return `${label}: —`
  const rounded = Math.round(stat.avg * 10) / 10
  return `${label}: ${rounded}${suffix}`
}

/**
 * One side (home or away) of the Tendencias tab: crest/name, a Total/Local/
 * Visitante venue toggle (plain pill buttons — a data filter, not a real
 * tab/panel switch, so it doesn't reuse the `Tabs` primitive), recent form
 * squares, and a short stat list. Fields with no computable value (`rank`,
 * `yellow_cards`) render a muted dash instead of a fabricated number.
 */
export function TeamTrendColumn({
  team,
  data,
  last,
  venue,
  onVenueChange,
}: {
  team: TeamMini
  data: TendenciasTeamBlock
  last: TendenciasWindow
  venue: TendenciasVenue
  onVenueChange: (venue: TendenciasVenue) => void
}) {
  const squares = formSquares(data.form.join(''))

  return (
    <div className="flex flex-col gap-4">
      <Link to={`/equipo/${team.id}`} className="flex items-center gap-3">
        <TeamCrest crestUrl={team.crest_url} name={team.name} className="h-10 w-10 bg-panel text-sm" />
        <span className="font-display text-sm font-semibold">{team.name}</span>
      </Link>

      <div className="flex gap-1.5">
        {VENUE_OPTIONS.map((option) => (
          <button
            key={option.id}
            type="button"
            onClick={() => onVenueChange(option.id)}
            aria-pressed={venue === option.id}
            className={`rounded-pill border px-2.5 py-1 text-[10px] font-bold uppercase tracking-[0.04em] ${
              venue === option.id
                ? 'border-accent bg-accent text-bg'
                : 'border-border-subtle text-text-secondary'
            }`}
          >
            {option.label}
          </button>
        ))}
      </div>

      {data.matches < last && (
        <p className="text-[11px] text-text-muted">
          {data.matches} de {last} partidos
        </p>
      )}

      {squares.length === 0 ? (
        <p className="text-sm text-text-secondary">Sin partidos jugados todavía.</p>
      ) : (
        <div className="flex gap-1.5">
          {squares.map((square) => (
            <span
              key={square.key}
              className={`flex h-7 w-7 items-center justify-center rounded font-display text-xs font-bold ${square.barClass} ${square.textClass}`}
            >
              {square.letter}
            </span>
          ))}
        </div>
      )}

      <div className="flex flex-col gap-1.5">
        <StatLine text={data.rank !== null ? `${data.rank}°` : '—'} muted={data.rank === null} />
        <StatLine text={`${data.matches} partidos jugados`} />
        <StatLine text={`${data.wins} Ganados / ${data.draws} Empatados / ${data.losses} Perdidos`} />
        <StatLine text={`${data.goals_for.total} Goles anotados`} />
        <StatLine text={`${data.goals_against.total} Goles recibidos`} />
        <StatLine text={`${data.clean_sheets} Porterías en cero`} />
        {COVERAGE_STAT_LINES.map(({ key, label, suffix }) => (
          <StatLine
            key={key}
            text={formatCoverageStatLine(data[key], label, suffix)}
            muted={data[key] === null}
          />
        ))}
      </div>

      <StandingBlock standing={data.standing} />
    </div>
  )
}
