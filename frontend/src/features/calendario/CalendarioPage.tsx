import { useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useLeaguesQuery } from '../../api/leagues'
import { useMatchesQuery } from '../home/api'
import { statusLabel } from '../home/selectors'
import { toDateKey, weekChips } from './selectors'

export function CalendarioPage() {
  const navigate = useNavigate()
  const [selectedDate, setSelectedDate] = useState(() => toDateKey(new Date()))

  // Anchored once, at mount, to "today" — matches the design handoff's own
  // fixed CAL_DAYS range, which doesn't move when a different date is picked
  // via chip or native input (that's what the native input is for: reaching
  // dates outside the visible week strip).
  const chips = useMemo(() => weekChips(new Date()), [])

  const matchesQuery = useMatchesQuery(undefined, selectedDate)
  const matches = matchesQuery.data?.results ?? []

  // Competition tag on each row (e.g. "LaLiga") mirrors Home's "Resultados
  // en vivo" strip, which resolves the same bare `competition_id` the same
  // way — matches list doesn't nest the league name.
  const leaguesQuery = useLeaguesQuery()
  const leagues = useMemo(() => leaguesQuery.data?.results ?? [], [leaguesQuery.data])
  const leagueNameById = useMemo(
    () => new Map(leagues.map((league) => [league.id, league.name])),
    [leagues],
  )

  return (
    <div className="mx-auto max-w-4xl px-6 py-10 sm:px-10 sm:py-14">
      <div className="mb-7 flex flex-wrap items-center justify-between gap-4">
        <h1 className="font-display text-[32px] font-bold tracking-tight">Calendario</h1>
        <input
          type="date"
          value={selectedDate}
          onChange={(e) => setSelectedDate(e.target.value)}
          aria-label="Seleccionar fecha"
          className="rounded-pill border border-border-strong bg-panel px-3.5 py-2.5 text-[13px] text-text-primary outline-none"
        />
      </div>

      <div className="mb-8 flex gap-2.5 overflow-x-auto pb-2">
        {chips.map((chip) => {
          const isSelected = chip.dateKey === selectedDate
          return (
            <button
              key={chip.dateKey}
              type="button"
              onClick={() => setSelectedDate(chip.dateKey)}
              aria-pressed={isSelected}
              className={`flex min-w-14 flex-col items-center gap-1 rounded-card border px-4 py-3 ${
                isSelected
                  ? 'border-accent bg-accent text-bg'
                  : 'border-border-subtle bg-panel text-text-primary'
              }`}
            >
              <span className="text-[11px] uppercase tracking-[0.04em] opacity-80">
                {chip.weekdayLabel}
              </span>
              <span className="font-display text-lg font-bold">{chip.dayNumber}</span>
            </button>
          )
        })}
      </div>

      {matchesQuery.isLoading && (
        <p className="text-sm text-text-secondary">Cargando partidos…</p>
      )}

      {matchesQuery.isError && (
        <p className="text-sm text-loss">No se pudieron cargar los partidos.</p>
      )}

      {matchesQuery.isSuccess && matches.length === 0 && (
        <p className="py-10 text-center text-sm text-text-muted">
          No hay partidos programados este día.
        </p>
      )}

      {matchesQuery.isSuccess && matches.length > 0 && (
        <div className="flex flex-col gap-px overflow-hidden rounded-card border border-border-subtle bg-border-subtle">
          {matches.map((match) => (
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
    </div>
  )
}
