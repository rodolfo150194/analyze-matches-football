import { Link } from 'react-router-dom'
import { TeamCrest } from '../../components/TeamCrest'
import { formSquares } from '../equipo/selectors'
import type { TeamMini } from '../home/types'
import type { TendenciasTeamBlock, TendenciasVenue, TendenciasWindow } from './types'

const VENUE_OPTIONS: { id: TendenciasVenue; label: string }[] = [
  { id: 'all', label: 'Total' },
  { id: 'home', label: 'Local' },
  { id: 'away', label: 'Visitante' },
]

function StatLine({ text, muted = false }: { text: string; muted?: boolean }) {
  return <p className={`text-[13px] ${muted ? 'text-text-muted' : 'text-text-secondary'}`}>{text}</p>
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
        <StatLine
          text={data.yellow_cards !== null ? `${data.yellow_cards.total} Amarillas` : '—'}
          muted={data.yellow_cards === null}
        />
      </div>
    </div>
  )
}
