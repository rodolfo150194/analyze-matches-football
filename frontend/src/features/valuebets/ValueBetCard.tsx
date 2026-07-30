import { TeamCrest } from '../../components/TeamCrest'
import { formatEdge, gradeTone, riskFlagLabel, stakeAmount } from './selectors'
import type { ValueBet } from './types'

const MARKET_LABELS: Record<ValueBet['market'], string> = {
  '1x2': '1X2',
  over_under_25: 'Más/Menos 2.5',
  corners: 'Córners',
}

/** Presentational row for one value-bet — all risk flags render as chips, none hide the row (spec: flagged, not excluded). */
export function ValueBetCard({
  valueBet,
  bankroll,
}: {
  valueBet: ValueBet
  bankroll: number | null
}) {
  const amount = stakeAmount(valueBet.stake_pct, bankroll)
  const kickoff = new Date(valueBet.match.utc_date).toLocaleString('es-ES', {
    day: '2-digit',
    month: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  })

  return (
    <div className="flex flex-col gap-3 rounded-card border border-border-subtle bg-panel-alt p-4">
      <div className="flex items-center justify-between gap-2 text-xs text-text-muted">
        <span>{valueBet.match.competition.name}</span>
        <span>{kickoff}</span>
      </div>

      <div className="flex items-center gap-2">
        <TeamCrest
          crestUrl={valueBet.match.home_team.crest_url}
          name={valueBet.match.home_team.name}
          className="h-5 w-5 shrink-0 bg-white text-[9px]"
          textColor="text-bg"
          decorative
        />
        <span className="text-sm font-semibold">
          {valueBet.match.home_team.name} vs {valueBet.match.away_team.name}
        </span>
        <TeamCrest
          crestUrl={valueBet.match.away_team.crest_url}
          name={valueBet.match.away_team.name}
          className="h-5 w-5 shrink-0 bg-white text-[9px]"
          textColor="text-bg"
          decorative
        />
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <span className="rounded-pill border border-border-strong px-2.5 py-1 text-xs font-bold uppercase tracking-[0.03em] text-text-secondary">
            {MARKET_LABELS[valueBet.market]}
          </span>
          <span className="text-sm font-semibold">{valueBet.selection_label}</span>
        </div>
        <span
          title={`Grado ${valueBet.grade}`}
          className={`font-display text-lg font-bold ${gradeTone(valueBet.grade)}`}
        >
          {valueBet.grade}
        </span>
      </div>

      <div className="grid grid-cols-2 gap-3 text-sm sm:grid-cols-4">
        <div>
          <div className="text-[11px] uppercase tracking-[0.04em] text-text-muted">Edge</div>
          <div className="font-semibold">{formatEdge(valueBet.edge)}</div>
        </div>
        <div>
          <div className="text-[11px] uppercase tracking-[0.04em] text-text-muted">Cuota</div>
          <div className="font-semibold">
            {valueBet.odds.toFixed(2)}
            {valueBet.bookmaker ? ` (${valueBet.bookmaker})` : ''}
          </div>
        </div>
        <div>
          <div className="text-[11px] uppercase tracking-[0.04em] text-text-muted">Stake</div>
          <div className="font-semibold">
            {amount !== null ? `${amount.toFixed(2)} (${valueBet.stake_pct.toFixed(1)}%)` : `${valueBet.stake_pct.toFixed(1)}%`}
          </div>
        </div>
        <div>
          <div className="text-[11px] uppercase tracking-[0.04em] text-text-muted">EV</div>
          <div className="font-semibold">{valueBet.ev_per_unit.toFixed(3)}</div>
        </div>
      </div>

      {valueBet.risk_flags.length > 0 && (
        <div className="flex flex-wrap gap-1.5 border-t border-border-subtle pt-3">
          {valueBet.risk_flags.map((flag) => (
            <span
              key={flag}
              className="rounded-pill bg-border-strong px-2 py-0.5 text-[10px] font-bold uppercase tracking-[0.03em] text-text-secondary"
            >
              {riskFlagLabel(flag)}
            </span>
          ))}
        </div>
      )}
    </div>
  )
}
