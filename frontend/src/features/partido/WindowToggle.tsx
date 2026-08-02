import type { TendenciasWindow } from './types'

const WINDOW_OPTIONS: TendenciasWindow[] = [3, 5, 10, 20]

/** "Últimos 3/5/10/20" pill toggle shared by Tendencias and Insights tabs. */
export function WindowToggle({
  value,
  onChange,
}: {
  value: TendenciasWindow
  onChange: (value: TendenciasWindow) => void
}) {
  return (
    <div className="mb-6 flex flex-wrap items-center gap-3">
      <span className="text-[11px] font-semibold uppercase tracking-[0.05em] text-text-muted">Últimos</span>
      <div className="flex gap-1.5">
        {WINDOW_OPTIONS.map((option) => (
          <button
            key={option}
            type="button"
            onClick={() => onChange(option)}
            aria-pressed={value === option}
            className={`rounded-pill border px-3 py-1.5 text-[11px] font-bold uppercase tracking-[0.04em] ${
              value === option
                ? 'border-accent bg-accent text-bg'
                : 'border-border-subtle text-text-secondary'
            }`}
          >
            {option}
          </button>
        ))}
      </div>
    </div>
  )
}
