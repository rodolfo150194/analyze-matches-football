import { TREND_MARKETS } from './selectors'
import type { TrendMarketKey } from './types'

/**
 * Trend chips (reference: buul.app "Tendencias" filter) — single-select,
 * clicking the active chip again clears the filter. The legend below only
 * shows once a trend is selected, matching the reference screenshot.
 */
export function TrendFilter({
  activeTrend,
  onSelectTrend,
}: {
  activeTrend: TrendMarketKey | null
  onSelectTrend: (trend: TrendMarketKey | null) => void
}) {
  return (
    <div className="mb-8 flex flex-col gap-3">
      <div className="flex flex-wrap gap-2.5">
        {TREND_MARKETS.map((market) => {
          const isSelected = market.key === activeTrend
          return (
            <button
              key={market.key}
              type="button"
              onClick={() => onSelectTrend(isSelected ? null : market.key)}
              aria-pressed={isSelected}
              className={`rounded-pill border px-3.5 py-2 text-[11px] font-bold uppercase tracking-[0.04em] ${
                isSelected
                  ? 'border-accent bg-accent text-bg'
                  : 'border-border-subtle bg-panel text-text-secondary'
              }`}
            >
              {market.label}
            </button>
          )
        })}
      </div>

      {activeTrend !== null && (
        <div className="flex flex-wrap items-center gap-4 text-xs text-text-muted">
          <span className="flex items-center gap-1.5">
            <span className="h-2 w-2 rounded-full bg-amber" />
            Ambos equipos con tendencia
          </span>
          <span className="flex items-center gap-1.5">
            <span className="h-2 w-2 rounded-full bg-text-muted" />
            Solo un equipo con tendencia
          </span>
        </div>
      )}
    </div>
  )
}
