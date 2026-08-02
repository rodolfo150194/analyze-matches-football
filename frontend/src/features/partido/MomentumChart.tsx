import type { MomentumGraph } from './types'

interface MomentumChartProps {
  momentum: MomentumGraph
  homeTeamShort: string
  awayTeamShort: string
}

/**
 * Pure CSS/Tailwind diverging bar chart (no charting library installed,
 * none added here) — ports the legacy Chart.js momentum graph
 * (`matches_list.html`, `graphPoints`) to plain divs. Positive values grow
 * upward from a center baseline in accent, negative values grow downward
 * in draw. Each half is its own flex row so a bar's height% is relative to
 * its own half (the center-to-edge distance), meaning the largest-magnitude
 * point in each direction reaches all the way to its half's outer edge.
 */
export function MomentumChart({ momentum, homeTeamShort, awayTeamShort }: MomentumChartProps) {
  const points = momentum.graphPoints
  if (points.length === 0) return null

  const maxAbsValue = Math.max(1, ...points.map((p) => Math.abs(p.value)))

  return (
    <div className="mb-6 rounded-card border border-border-subtle bg-panel px-6 py-5">
      <h2 className="mb-4 font-display text-sm font-semibold uppercase tracking-[0.08em] text-text-secondary">
        Momentum
      </h2>

      <div className="relative flex h-40 flex-col">
        <div className="absolute left-0 right-0 top-1/2 border-t border-border-strong" />

        <div className="flex h-1/2 items-stretch gap-[1px]">
          {points.map((point, index) => (
            <div key={index} className="flex flex-1 flex-col justify-end">
              <div
                className="bg-accent"
                style={{ height: `${point.value > 0 ? (point.value / maxAbsValue) * 100 : 0}%` }}
              />
            </div>
          ))}
        </div>

        <div className="flex h-1/2 items-stretch gap-[1px]">
          {points.map((point, index) => (
            <div key={index} className="flex flex-1 flex-col justify-start">
              <div
                className="bg-draw"
                style={{ height: `${point.value < 0 ? (Math.abs(point.value) / maxAbsValue) * 100 : 0}%` }}
              />
            </div>
          ))}
        </div>
      </div>

      <div className="mt-4 flex items-center justify-center gap-4 text-[11px] text-text-secondary">
        <span className="flex items-center gap-1.5">
          <span className="inline-block h-2 w-2 rounded-full bg-accent" />
          {homeTeamShort}
        </span>
        <span className="flex items-center gap-1.5">
          <span className="inline-block h-2 w-2 rounded-full bg-draw" />
          {awayTeamShort}
        </span>
      </div>
    </div>
  )
}
