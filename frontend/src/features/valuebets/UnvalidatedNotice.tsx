/**
 * Always-visible disclaimer banner — spec requires this surfaced prominently,
 * not buried, since v1's grade/Kelly thresholds have no historical backtest.
 */
export function UnvalidatedNotice({ disclaimer }: { disclaimer: string }) {
  return (
    <div
      role="status"
      className="mb-6 rounded-card border border-amber/40 bg-amber/10 px-4 py-3 text-sm font-semibold text-amber"
    >
      ⚠ {disclaimer}
    </div>
  )
}
