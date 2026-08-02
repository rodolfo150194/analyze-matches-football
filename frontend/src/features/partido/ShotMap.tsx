import { useState } from 'react'
import { outcomeStyle, PITCH, projectShot, type OutcomeStyle, type ProjectedShot } from './shotmap'
import type { Shot, ShotOutcome, ShotmapData } from './types'

interface ShotMapProps {
  shotmapData: ShotmapData
  homeTeamShort: string
  awayTeamShort: string
}

type TeamFilter = 'both' | 'home' | 'away'

const KNOWN_OUTCOMES: ShotOutcome[] = ['goal', 'save', 'miss', 'block', 'post']

const LEGEND_ITEMS: OutcomeStyle[] = [
  ...KNOWN_OUTCOMES.map((outcome) => outcomeStyle(outcome)),
  { shape: 'other', token: 'stroke-text-muted', label: 'Otro' },
]

/**
 * Full-pitch SVG shot map (design D3-D7): one marker per valid shot,
 * outcome-styled via `shotmap.ts`, with a client-side team filter and a
 * keyboard-reachable detail caption. Returns `null` on missing/empty data
 * so the page never renders an empty pitch (spec: Silent Absence Gating).
 */
export function ShotMap({ shotmapData, homeTeamShort, awayTeamShort }: ShotMapProps) {
  const [filter, setFilter] = useState<TeamFilter>('both')
  const [activeShot, setActiveShot] = useState<Shot | null>(null)

  const shots = shotmapData?.shotmap ?? []
  if (shots.length === 0) return null

  const visibleShots = shots.filter((shot) => {
    if (filter === 'home') return shot.isHome
    if (filter === 'away') return !shot.isHome
    return true
  })

  return (
    <div className="mb-6 rounded-card border border-border-subtle bg-panel px-6 py-5">
      <div className="mb-5 flex flex-wrap items-center justify-between gap-2">
        <h2 className="font-display text-sm font-semibold uppercase tracking-[0.08em] text-text-secondary">
          Mapa de tiros
        </h2>
        <div className="flex gap-1.5">
          {(
            [
              ['both', 'Ambos'],
              ['home', homeTeamShort],
              ['away', awayTeamShort],
            ] as const
          ).map(([value, label]) => (
            <button
              key={value}
              type="button"
              onClick={() => setFilter(value)}
              aria-pressed={filter === value}
              className={`rounded-pill border px-3 py-1.5 text-[11px] font-bold uppercase tracking-[0.04em] ${
                filter === value
                  ? 'border-accent bg-accent text-bg'
                  : 'border-border-subtle text-text-secondary'
              }`}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      <svg viewBox={PITCH.viewBox} className="w-full">
        <rect
          x={0.5}
          y={0.5}
          width={PITCH.width - 1}
          height={PITCH.height - 1}
          className="fill-none stroke-border-strong"
          strokeWidth={0.3}
        />
        <line
          x1={PITCH.width / 2}
          y1={0}
          x2={PITCH.width / 2}
          y2={PITCH.height}
          className="stroke-border-strong"
          strokeWidth={0.3}
        />
        <circle
          cx={PITCH.width / 2}
          cy={PITCH.height / 2}
          r={9.15 * PITCH.scaleY}
          className="fill-none stroke-border-strong"
          strokeWidth={0.3}
        />
        <rect
          x={0.5}
          y={PITCH.height / 2 - 20 * PITCH.scaleY}
          width={16.5}
          height={40 * PITCH.scaleY}
          className="fill-none stroke-border-strong"
          strokeWidth={0.3}
        />
        <rect
          x={PITCH.width - 17}
          y={PITCH.height / 2 - 20 * PITCH.scaleY}
          width={16.5}
          height={40 * PITCH.scaleY}
          className="fill-none stroke-border-strong"
          strokeWidth={0.3}
        />

        {visibleShots.map((shot) => {
          const projected = projectShot(shot)
          if (!projected) return null
          return (
            <ShotMarker
              key={shot.id}
              shot={shot}
              projected={projected}
              style={outcomeStyle(shot.shotType)}
              onActivate={() => setActiveShot(shot)}
              onDeactivate={() => setActiveShot(null)}
            />
          )
        })}
      </svg>

      <div className="mt-4 flex flex-wrap items-center justify-center gap-4 text-[11px] text-text-secondary">
        {LEGEND_ITEMS.map((item) => (
          <span key={item.shape} className="flex items-center gap-1.5">
            <svg viewBox="0 0 8 8" className="h-3 w-3" aria-hidden="true">
              <g transform="translate(4 4)">
                <OutcomeGlyph shape={item.shape} token={item.token} />
              </g>
            </svg>
            {item.label}
          </span>
        ))}
      </div>

      <div
        className="mt-3 flex h-5 items-center justify-center text-center text-[12px] text-text-secondary"
        aria-live="polite"
      >
        {activeShot && (
          <span>
            {activeShot.player.name} · {activeShot.time}' · {activeShot.bodyPart ?? '—'} ·{' '}
            {activeShot.situation ?? '—'}
          </span>
        )}
      </div>
    </div>
  )
}

function ShotMarker({
  shot,
  projected,
  style,
  onActivate,
  onDeactivate,
}: {
  shot: Shot
  projected: ProjectedShot
  style: OutcomeStyle
  onActivate: () => void
  onDeactivate: () => void
}) {
  const cx = projected.px
  const cy = projected.py * PITCH.scaleY
  const label = `${shot.player.name} · ${shot.time}'`

  return (
    <g
      role="img"
      tabIndex={0}
      aria-label={label}
      onFocus={onActivate}
      onBlur={onDeactivate}
      onMouseEnter={onActivate}
      onMouseLeave={onDeactivate}
    >
      <title>{`${style.label} · ${label}`}</title>
      <circle cx={cx} cy={cy} r={2.6} className="fill-transparent" />
      <g transform={`translate(${cx} ${cy})`}>
        <OutcomeGlyph shape={style.shape} token={style.token} />
      </g>
    </g>
  )
}

function OutcomeGlyph({ shape, token }: { shape: OutcomeStyle['shape']; token: string }) {
  const r = 1.4
  switch (shape) {
    case 'goal':
      return (
        <>
          <circle r={r} className={token} />
          <circle r={r * 1.7} className={`fill-none ${strokeVariant(token)}`} strokeWidth={0.3} />
        </>
      )
    case 'save':
      return <circle r={r} className={token} />
    case 'miss':
      return <circle r={r} className={`fill-none ${token}`} strokeWidth={0.4} />
    case 'block':
      return <rect x={-r} y={-r} width={r * 2} height={r * 2} transform="rotate(45)" className={token} />
    case 'post':
      return <polygon points={`0,${-r * 1.3} ${r * 1.2},${r} ${-r * 1.2},${r}`} className={token} />
    default:
      return (
        <>
          <line x1={-r} y1={-r} x2={r} y2={r} className={token} strokeWidth={0.4} />
          <line x1={-r} y1={r} x2={r} y2={-r} className={token} strokeWidth={0.4} />
        </>
      )
  }
}

function strokeVariant(token: string): string {
  return token.startsWith('fill-') ? token.replace('fill-', 'stroke-') : token
}
