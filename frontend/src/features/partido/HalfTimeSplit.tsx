import type { HalfTimeSplit as HalfTimeSplitData } from './types'

interface HalfTimeSplitProps {
  halfTime: HalfTimeSplitData
}

/**
 * Score-only split (1st half / 2nd half) — there is no per-half team stat
 * breakdown in the DB (only full-match totals), so this card deliberately
 * shows nothing beyond the two half scores.
 */
export function HalfTimeSplit({ halfTime }: HalfTimeSplitProps) {
  return (
    <div className="mb-6 rounded-card border border-border-subtle bg-panel px-6 py-5">
      <h2 className="mb-4 font-display text-sm font-semibold uppercase tracking-[0.08em] text-text-secondary">
        Mitades
      </h2>
      <div className="grid grid-cols-2 gap-6 text-center">
        <div>
          <div className="text-[11px] uppercase tracking-wide text-text-muted">1er tiempo</div>
          <div className="mt-1 font-display text-xl font-bold">
            {halfTime.home_score_ht} – {halfTime.away_score_ht}
          </div>
        </div>
        <div>
          <div className="text-[11px] uppercase tracking-wide text-text-muted">2do tiempo</div>
          <div className="mt-1 font-display text-xl font-bold">
            {halfTime.second_half
              ? `${halfTime.second_half.home} – ${halfTime.second_half.away}`
              : 'N/D'}
          </div>
        </div>
      </div>
    </div>
  )
}
