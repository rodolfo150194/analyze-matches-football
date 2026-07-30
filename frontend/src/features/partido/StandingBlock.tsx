import type { TendenciasStanding } from './types'

/**
 * Headline text for the standing block: rank + points when points are known
 * (official `Standing` row), rank only for the `calculate_standings()`
 * fallback (no points to show), and a fixed message when there's no
 * standing data at all.
 */
export function formatStandingHeadline(standing: TendenciasStanding | null): string {
  if (standing === null) return 'Sin datos de tabla disponibles'
  if (standing.points === null) return `${standing.rank}°`
  return `${standing.rank}° · ${standing.points} pts`
}

function SplitColumn({ label, split }: { label: string; split: TendenciasStanding['home'] }) {
  if (split === null) return null
  return (
    <div>
      <span className="text-[10px] uppercase tracking-wide text-text-muted">{label}</span>
      <p className="text-[12px] text-text-secondary">
        {split.win}G {split.draw}E {split.lose}P · {split.goals_for}-{split.goals_against}
      </p>
    </div>
  )
}

/**
 * Season-level standing context for one team: official rank/points/zone
 * (or the fallback computed rank), plus the home/away split when an
 * official `Standing` row is available. Labelled "Temporada" to distinguish
 * it from the last-N/venue toggle above it in `TeamTrendColumn`.
 */
export function StandingBlock({ standing }: { standing: TendenciasStanding | null }) {
  return (
    <div className="flex flex-col gap-1.5 border-t border-border-subtle pt-3">
      <span className="text-[11px] font-semibold uppercase tracking-[0.05em] text-text-muted">
        Temporada
      </span>
      <p className="text-sm font-semibold text-text-secondary">{formatStandingHeadline(standing)}</p>
      {standing?.description && <p className="text-[11px] text-text-muted">{standing.description}</p>}
      {standing?.form && (
        <div data-testid="standing-form" className="flex gap-1">
          {standing.form.split('').map((letter, index) => (
            <span
              key={index}
              className="flex h-5 w-5 items-center justify-center rounded-full text-[10px] font-semibold text-text-secondary"
            >
              {letter}
            </span>
          ))}
        </div>
      )}
      {standing?.home && standing?.away && (
        <div className="grid grid-cols-2 gap-3">
          <SplitColumn label="Local" split={standing.home} />
          <SplitColumn label="Visitante" split={standing.away} />
        </div>
      )}
    </div>
  )
}
