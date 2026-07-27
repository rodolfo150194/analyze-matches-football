import { TeamCrest } from '../../components/TeamCrest'
import type { PlayerTrend, PlayerTrendMarket, PlayerTrendMarketKey } from './types'

/** Mirrors the backend's `PLAYER_TREND_MIN_APPEARANCES` (`services.py`) — a
 * market needs at least this many of the player's covered appearances
 * before its own rate/avg is shown as a real number. Below it the sample is
 * too small to be meaningful; for 4 of the 10 markets (`shots`,
 * `shots_on_target`, `key_passes`, `tackles`) this also happens to be a
 * known upstream sync gap rather than a real "never does this" signal (see
 * Phase 3's verify report) — either way, the UI must say so explicitly
 * instead of rendering a misleading 0%/0 avg. */
const MARKET_MIN_SAMPLE = 3

const MARKET_LINES: { key: PlayerTrendMarketKey; label: string }[] = [
  { key: 'goals', label: 'Goles' },
  { key: 'assists', label: 'Asistencias' },
  { key: 'shots', label: 'Tiros' },
  { key: 'shots_on_target', label: 'Tiros al arco' },
  { key: 'key_passes', label: 'Pases clave' },
  { key: 'tackles', label: 'Entradas' },
  { key: 'yellow_card', label: 'Amarilla' },
  { key: 'xg', label: 'xG' },
  { key: 'xa', label: 'xA' },
  { key: 'rating', label: 'Rating' },
]

/** Whether a market's own sample (its `appearances`, which can be lower
 * than the player's total covered appearances for the nullable fields) is
 * too small to show as a real number. */
export function hasInsufficientMarketSample(market: PlayerTrendMarket): boolean {
  return market.appearances < MARKET_MIN_SAMPLE
}

/** `"{avg} avg · {rate}% >={line}"` for a numeric-line market, or a plain
 * hit-rate percentage for a boolean-line market (`yellow_card`, where avg
 * and rate are the same value). `—` when the market has no coverage. */
export function formatPlayerMarketLine(market: PlayerTrendMarket): string {
  if (market.rate === null) return '—'
  if (market.line === true) return `${Math.round(market.rate * 100)}%`
  return `${market.avg} avg · ${Math.round(market.rate * 100)}% ≥${market.line}`
}

/**
 * One player's trend card: photo, name/position, total covered
 * appearances, and all 10 markets — each independently gated behind
 * `hasInsufficientMarketSample` rather than showing every market's raw
 * rate/avg. This is deliberate: 4 of the 10 markets have a real upstream
 * data gap (see Phase 3's verify report WARNING), so a bare "0%" would read
 * as "this player never shoots" instead of "this stat isn't tracked yet".
 */
export function PlayerTrendCard({ player }: { player: PlayerTrend }) {
  return (
    <div className="rounded-card border border-border-subtle p-4">
      <div className="mb-3 flex items-center gap-3">
        <TeamCrest crestUrl={player.photo} name={player.name} className="h-10 w-10 bg-panel text-sm" />
        <div>
          <p className="font-display text-sm font-semibold">{player.name}</p>
          <p className="text-[11px] text-text-muted">
            {player.position} · {player.appearances} apariciones
          </p>
        </div>
      </div>
      <div className="flex flex-col gap-1.5">
        {MARKET_LINES.map(({ key, label }) => {
          const market = player.markets[key]
          const insufficient = hasInsufficientMarketSample(market)
          return (
            <div key={key} className="flex items-center justify-between text-[12px]">
              <span className="text-text-secondary">{label}</span>
              {insufficient ? (
                <span className="text-text-muted">Datos insuficientes</span>
              ) : (
                <span className="font-semibold">
                  {formatPlayerMarketLine(market)} ({market.appearances})
                </span>
              )}
            </div>
          )
        })}
      </div>
    </div>
  )
}
