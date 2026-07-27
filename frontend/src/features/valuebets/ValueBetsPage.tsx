import { useMemo, useState } from 'react'
import { useLeaguesQuery } from '../../api/leagues'
import { BankrollInput } from './BankrollInput'
import { MinEdgeFilter } from './MinEdgeFilter'
import { UnvalidatedNotice } from './UnvalidatedNotice'
import { ValueBetCard } from './ValueBetCard'
import { useValueBetsQuery } from './api'

const BANKROLL_STORAGE_KEY = 'onside-stats:value-bets:bankroll'
const DEFAULT_DISCLAIMER = 'unvalidated — no historical backtest yet'

function readStoredBankroll(): number | null {
  const raw = window.localStorage.getItem(BANKROLL_STORAGE_KEY)
  if (raw === null) return null
  const parsed = Number(raw)
  return Number.isFinite(parsed) ? parsed : null
}

export function ValueBetsPage() {
  const [minEdge, setMinEdge] = useState(0.03)
  const [competitionId, setCompetitionId] = useState<number | null>(null)
  const [bankroll, setBankroll] = useState<number | null>(() => readStoredBankroll())

  const leaguesQuery = useLeaguesQuery()
  const leagues = useMemo(() => leaguesQuery.data?.results ?? [], [leaguesQuery.data])

  const valueBetsQuery = useValueBetsQuery({
    minEdge,
    competition: competitionId ?? undefined,
  })
  const rows = useMemo(() => valueBetsQuery.data?.results ?? [], [valueBetsQuery.data])
  const disclaimer = valueBetsQuery.data?.disclaimer ?? DEFAULT_DISCLAIMER

  function handleBankrollChange(value: number | null) {
    setBankroll(value)
    if (value === null) {
      window.localStorage.removeItem(BANKROLL_STORAGE_KEY)
    } else {
      window.localStorage.setItem(BANKROLL_STORAGE_KEY, String(value))
    }
  }

  return (
    <div className="mx-auto max-w-6xl px-6 py-10 sm:px-10 sm:py-14">
      <h1 className="mb-6 font-display text-[32px] font-bold tracking-tight">Value Bets</h1>

      <UnvalidatedNotice disclaimer={disclaimer} />

      <div className="mb-8 flex flex-wrap items-center gap-4">
        <MinEdgeFilter minEdge={minEdge} onChange={setMinEdge} />
        <BankrollInput bankroll={bankroll} onChange={handleBankrollChange} />
        <select
          aria-label="Competición"
          value={competitionId ?? ''}
          onChange={(e) => setCompetitionId(e.target.value === '' ? null : Number(e.target.value))}
          className="rounded-pill border border-border-strong bg-panel px-4 py-2.5 text-sm text-text-primary outline-none"
        >
          <option value="">Todas las competiciones</option>
          {leagues.map((league) => (
            <option key={league.id} value={league.id}>
              {league.name}
            </option>
          ))}
        </select>
      </div>

      {valueBetsQuery.isLoading && (
        <p className="text-sm text-text-secondary">Cargando value bets…</p>
      )}

      {valueBetsQuery.isError && (
        <p className="text-sm text-loss">No se pudieron cargar los value bets.</p>
      )}

      {valueBetsQuery.isSuccess && rows.length === 0 && (
        <p className="py-10 text-center text-sm text-text-muted">
          Sin resultados con este filtro — puede deberse a la cobertura de cuotas
          disponible, no necesariamente a la ausencia de valor.
        </p>
      )}

      {valueBetsQuery.isSuccess && rows.length > 0 && (
        <div className="flex flex-col gap-3">
          {rows.map((row) => (
            <ValueBetCard
              key={`${row.match.id}-${row.market}-${row.selection}`}
              valueBet={row}
              bankroll={bankroll}
            />
          ))}
        </div>
      )}
    </div>
  )
}
